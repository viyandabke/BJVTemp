import asyncio
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from starlette.testclient import TestClient

from apps.server.main import create_app
from engine.events.store import InMemoryEventStore
from engine.models import ActorRef
from engine.models.events import CandidateCreatedPayload, RunStartedPayload
from engine.ports import EventDraft, RunController, StartRunRequest

ACTOR = ActorRef(kind="system", id="test")


def run_started(run_id: str) -> EventDraft:
    return EventDraft(
        tenant_id="t",
        project_id="p",
        run_id=run_id,
        actor=ACTOR,
        type="run.started",
        payload=RunStartedPayload(goal_id="g", goal_version=1, team_ids=["team-a"]),
    )


def candidate(run_id: str, cid: str, parents: list[str] | None = None) -> EventDraft:
    return EventDraft(
        tenant_id="t",
        project_id="p",
        run_id=run_id,
        actor=ACTOR,
        type="candidate.created",
        payload=CandidateCreatedPayload(
            candidate_id=cid,
            team_id="team-a",
            parent_ids=parents or [],
            snapshot_id="git:abc",
            status="queued",
        ),
    )


class FakeController:
    def __init__(self, store: InMemoryEventStore) -> None:
        self.store = store
        self.started: list[StartRunRequest] = []
        self.paused: list[tuple[str, str, str]] = []

    async def start_run(self, request: StartRunRequest) -> str:
        self.started.append(request)
        run_id = f"run-{len(self.started)}"
        await self.store.append(run_started(run_id), f"{run_id}:started")
        return run_id

    async def pause_agent(self, agent_id: str, reason: str) -> bool:
        self.paused.append(("agent", agent_id, reason))
        return True

    async def pause_run(self, run_id: str, reason: str) -> bool:
        self.paused.append(("run", run_id, reason))
        return True


def parse_frames(text: str) -> list[dict]:
    frames = []
    for block in text.split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if line and not line.startswith(":")
        )
        if "data" in fields:
            frames.append({"id": int(fields["id"]), "event": json.loads(fields["data"])})
    return frames


@pytest.fixture
def live():
    store = InMemoryEventStore()
    controller = FakeController(store)
    assert isinstance(controller, RunController)
    client = TestClient(create_app(store=store, controller=controller))
    return store, controller, client


def test_health_reports_live_mode(live) -> None:
    _, _, client = live
    body = client.get("/health").json()
    assert body["mode"] == "live"
    assert body["synthetic"] is False
    assert body["controller_attached"] is True


def test_start_run_and_read_graph_and_summary(live) -> None:
    store, controller, client = live
    resp = client.post("/runs", json={"objective": "make it fast"}, headers={"Idempotency-Key": "a"})
    assert resp.status_code == 200
    run_id = resp.json()["run_id"]
    again = client.post("/runs", json={"objective": "make it fast"}, headers={"Idempotency-Key": "a"})
    assert again.json()["run_id"] == run_id
    assert len(controller.started) == 1

    asyncio.run(store.append(candidate(run_id, "c1"), "c1"))
    asyncio.run(store.append(candidate(run_id, "c2", ["c1"]), "c2"))

    graph = client.get(f"/runs/{run_id}/graph").json()
    assert graph["synthetic"] is False
    snap = graph["snapshot"]
    assert snap["synthetic"] is False
    assert [n["id"] for n in snap["nodes"]] == ["c1", "c2"]
    assert snap["edges"][0]["kind"] == "ancestry"
    assert snap["last_sequence"] == 3

    summary = client.get(f"/runs/{run_id}").json()
    assert summary["status"] == "running"
    assert summary["candidate_count"] == 2
    assert summary["synthetic"] is False


def test_pause_endpoints_call_controller(live) -> None:
    _, controller, client = live
    r = client.post("/agents/agent-1/pause", json={"reason": "why"}, headers={"Idempotency-Key": "x"})
    assert r.json() == {"agent_id": "agent-1", "paused": True}
    r = client.post("/runs/run-9/pause")
    assert r.json() == {"run_id": "run-9", "paused": True}
    assert controller.paused == [("agent", "agent-1", "why"), ("run", "run-9", "paused by operator")]


def test_mutations_503_without_controller() -> None:
    client = TestClient(create_app(store=InMemoryEventStore()))
    assert client.post("/runs", json={"objective": "x"}).status_code == 503
    assert client.post("/runs/r/pause").status_code == 503
    assert client.post("/agents/a/pause").status_code == 503
    assert client.get("/health").json()["controller_attached"] is False


def test_unknown_live_run_404(live) -> None:
    _, _, client = live
    assert client.get("/runs/nope").status_code == 404
    assert client.get("/runs/nope/graph").status_code == 404
    assert client.get("/runs/nope/events").status_code == 404


def test_sse_replay_with_after_sequence_and_last_event_id(live) -> None:
    store, _, client = live
    asyncio.run(store.append(run_started("r"), "s"))
    for i in range(4):
        asyncio.run(store.append(candidate("r", f"c{i}"), f"c{i}"))

    frames = parse_frames(client.get("/runs/r/events?follow=false").text)
    assert [f["id"] for f in frames] == [1, 2, 3, 4, 5]
    assert all(f["event"]["sequence"] == f["id"] for f in frames)
    assert all(f["event"]["synthetic"] is False for f in frames)

    frames = parse_frames(client.get("/runs/r/events?follow=false&after_sequence=3").text)
    assert [f["id"] for f in frames] == [4, 5]

    resp = client.get("/runs/r/events?follow=false", headers={"Last-Event-ID": "2"})
    assert [f["id"] for f in parse_frames(resp.text)] == [3, 4, 5]


def test_cors_allows_frontend_origins(live) -> None:
    _, _, client = live
    for origin in ("http://localhost:3000", "http://localhost:5173"):
        r = client.options(
            "/health",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )
        assert r.headers["access-control-allow-origin"] == origin


# ---- live streaming over a real socket (TestClient buffers whole responses) ----


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def served():
    store = InMemoryEventStore()
    app = create_app(store=store, keepalive_seconds=0.2)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="off")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.02)
    yield store, f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.mark.asyncio
async def test_sse_streams_live_appends_with_keepalive(served) -> None:
    store, base = served
    await store.append(run_started("r"), "s")
    await store.append(candidate("r", "c0"), "c0")

    async def read_stream(after: int, want: int) -> tuple[list[dict], bool]:
        frames: list[dict] = []
        saw_keepalive = False
        buffer = ""
        async with httpx.AsyncClient(timeout=5) as client:
            async with client.stream(
                "GET", f"{base}/runs/r/events", params={"after_sequence": after}
            ) as resp:
                assert resp.status_code == 200
                assert resp.headers["content-type"].startswith("text/event-stream")
                async for chunk in resp.aiter_text():
                    buffer += chunk
                    saw_keepalive = saw_keepalive or ": keepalive" in buffer
                    frames = parse_frames(buffer.rsplit("\n\n", 1)[0] + "\n\n")
                    if len(frames) >= want and saw_keepalive:
                        break
        return frames, saw_keepalive

    reader_a = asyncio.create_task(read_stream(0, 12))
    reader_b = asyncio.create_task(read_stream(1, 11))
    await asyncio.sleep(0.4)  # let both connect, replay, and idle (keepalive)
    for i in range(1, 11):
        await store.append(candidate("r", f"c{i}"), f"c{i}")

    (frames_a, ka_a), (frames_b, ka_b) = await asyncio.wait_for(
        asyncio.gather(reader_a, reader_b), timeout=10
    )
    assert [f["id"] for f in frames_a] == list(range(1, 13))
    assert [f["id"] for f in frames_b] == list(range(2, 13))
    assert [f["event"]["event_id"] for f in frames_a[1:]] == [
        f["event"]["event_id"] for f in frames_b
    ]
    assert ka_a and ka_b


def test_module_app_uses_sqlite_at_swarm_db(tmp_path, monkeypatch) -> None:
    from apps.server import main
    from engine.events.sqlite_store import SQLiteEventStore

    monkeypatch.setenv("SWARM_DB", str(tmp_path / "nested" / "rt.db"))
    store = main._default_store()
    assert isinstance(store, SQLiteEventStore)
    assert (tmp_path / "nested" / "rt.db").exists()
    assert TestClient(main.app).get("/health").json()["mode"] == "live"


def test_list_runs_newest_first() -> None:
    store = InMemoryEventStore()
    asyncio.run(store.append(run_started("run-old"), "k-old"))
    asyncio.run(store.append(run_started("run-new"), "k-new"))
    body = TestClient(create_app(store=store)).get("/runs").json()
    assert [r["run_id"] for r in body["runs"]] == ["run-new", "run-old"]
    assert body["runs"][0]["status"] == "running" and body["runs"][0]["synthetic"] is False


def test_sqlite_run_ids_newest_first(tmp_path) -> None:
    from engine.events.sqlite_store import SQLiteEventStore

    store = SQLiteEventStore(tmp_path / "e.sqlite")
    asyncio.run(store.append(run_started("run-a"), "ka"))
    asyncio.run(store.append(run_started("run-b"), "kb"))
    asyncio.run(store.append(candidate("run-a", "c1"), "kc"))
    assert asyncio.run(store.run_ids()) == ["run-a", "run-b"]
