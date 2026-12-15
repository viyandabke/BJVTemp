import asyncio
from datetime import timedelta

import pydantic
import pytest

from engine.events.sqlite_store import SQLiteEventStore
from engine.events.store import InMemoryEventStore, SyntheticDraftError
from engine.models import ActorRef
from engine.models.events import CandidateCreatedPayload, RunStartedPayload
from engine.ports import DuplicateEventError, EventDraft, EventStore

ACTOR = ActorRef(kind="system", id="test")


def run_started(run_id: str = "run-1", goal: str = "goal-1") -> EventDraft:
    return EventDraft(
        tenant_id="t",
        project_id="p",
        run_id=run_id,
        actor=ACTOR,
        type="run.started",
        payload=RunStartedPayload(goal_id=goal, goal_version=1, team_ids=["team-a"]),
    )


def candidate(run_id: str, cid: str) -> EventDraft:
    return EventDraft(
        tenant_id="t",
        project_id="p",
        run_id=run_id,
        actor=ACTOR,
        type="candidate.created",
        payload=CandidateCreatedPayload(
            candidate_id=cid,
            team_id="team-a",
            parent_ids=[],
            snapshot_id="git:abc",
            status="queued",
        ),
    )


@pytest.fixture(params=["memory", "sqlite"])
def store(request, tmp_path):
    if request.param == "memory":
        return InMemoryEventStore()
    return SQLiteEventStore(tmp_path / "events.db")


def test_stores_satisfy_protocol(tmp_path) -> None:
    assert isinstance(InMemoryEventStore(), EventStore)
    assert isinstance(SQLiteEventStore(tmp_path / "x.db"), EventStore)


@pytest.mark.asyncio
async def test_append_assigns_envelope(store) -> None:
    event = await store.append(run_started(), "k1")
    assert event.sequence == 1
    assert event.schema_version == 1
    assert event.synthetic is False
    assert event.timestamp.utcoffset() == timedelta(0)
    assert len(event.event_id) == 36
    assert event.type == "run.started"
    assert await store.latest_sequence("run-1") == 1
    assert await store.latest_sequence("other") == 0


@pytest.mark.asyncio
async def test_sequences_are_per_run_and_atomic_under_concurrency(store) -> None:
    drafts = [candidate("run-a", f"c{i}") for i in range(25)] + [
        candidate("run-b", f"c{i}") for i in range(25)
    ]
    events = await asyncio.gather(*(store.append(d, f"key-{i}") for i, d in enumerate(drafts)))
    for run_id in ("run-a", "run-b"):
        seqs = sorted(e.sequence for e in events if e.run_id == run_id)
        assert seqs == list(range(1, 26))
        listed = await store.list(run_id)
        assert [e.sequence for e in listed] == list(range(1, 26))
    assert len({e.event_id for e in events}) == 50


@pytest.mark.asyncio
async def test_idempotent_append(store) -> None:
    first = await store.append(run_started(), "same")
    again = await store.append(run_started(), "same")
    assert again.event_id == first.event_id
    assert again.sequence == first.sequence
    assert await store.latest_sequence("run-1") == 1
    with pytest.raises(DuplicateEventError):
        await store.append(run_started(goal="different"), "same")


@pytest.mark.asyncio
async def test_invalid_draft_is_rejected(store) -> None:
    bad_type = run_started().model_copy(update={"type": "no.such.event"})
    with pytest.raises(pydantic.ValidationError):
        await store.append(bad_type, "bad-1")
    bad_payload = run_started().model_copy(update={"payload": {"goal_id": "x"}})
    with pytest.raises(pydantic.ValidationError):
        await store.append(bad_payload, "bad-2")
    # dict payloads now survive EventDraft (ports fix) and are validated by
    # the RuntimeEvent union: an incomplete dict payload is rejected.
    partial = EventDraft(**{**run_started().model_dump(), "payload": {"goal_id": "x"}})
    assert partial.payload == {"goal_id": "x"}
    with pytest.raises(pydantic.ValidationError):
        await store.append(partial, "bad-partial")
    assert await store.latest_sequence("run-1") == 0
    # model payloads of the wrong type are also rejected by the discriminator
    mismatched = run_started().model_copy(
        update={
            "payload": CandidateCreatedPayload(
                candidate_id="c", team_id="t", parent_ids=[], snapshot_id="s", status="queued"
            )
        }
    )
    with pytest.raises(pydantic.ValidationError):
        await store.append(mismatched, "bad-3")


@pytest.mark.asyncio
async def test_synthetic_drafts_rejected_by_live_store(store) -> None:
    with pytest.raises(SyntheticDraftError):
        await store.append(run_started().model_copy(update={"synthetic": True}), "syn")


@pytest.mark.asyncio
async def test_list_after_sequence(store) -> None:
    for i in range(5):
        await store.append(candidate("r", f"c{i}"), f"k{i}")
    assert [e.sequence for e in await store.list("r", after_sequence=3)] == [4, 5]


@pytest.mark.asyncio
async def test_sqlite_persists_across_reopen(tmp_path) -> None:
    path = tmp_path / "persist.db"
    s1 = SQLiteEventStore(path)
    original = await s1.append(run_started(), "k")
    await s1.append(candidate("run-1", "c1"), "k2")
    s1.close()

    s2 = SQLiteEventStore(path)
    events = await s2.list("run-1")
    assert [e.sequence for e in events] == [1, 2]
    assert events[0] == original
    assert (await s2.append(run_started(), "k")).event_id == original.event_id
    assert (await s2.append(candidate("run-1", "c2"), "k3")).sequence == 3


async def _collect(store, run_id: str, n: int, after: int = 0) -> list:
    out = []
    async for event in store.subscribe(run_id, after_sequence=after):
        out.append(event)
        if len(out) == n:
            break
    return out


@pytest.mark.asyncio
async def test_subscribe_replays_then_streams_without_gaps(store) -> None:
    for i in range(5):
        await store.append(candidate("r", f"pre{i}"), f"pre{i}")

    sub1 = asyncio.create_task(_collect(store, "r", 45, after=0))
    sub2 = asyncio.create_task(_collect(store, "r", 42, after=3))
    await asyncio.sleep(0)

    async def writer(prefix: str) -> None:
        for i in range(20):
            await store.append(candidate("r", f"{prefix}{i}"), f"{prefix}{i}")
            await store.append(candidate("noise", f"{prefix}{i}"), f"noise-{prefix}{i}")

    await asyncio.gather(writer("a"), writer("b"))
    got1, got2 = await asyncio.wait_for(asyncio.gather(sub1, sub2), timeout=5)

    assert [e.sequence for e in got1] == list(range(1, 46))
    assert [e.sequence for e in got2] == list(range(4, 46))
    assert [e.event_id for e in got1[3:]] == [e.event_id for e in got2]
    assert all(e.run_id == "r" for e in got1)
