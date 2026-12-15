import json
from pathlib import Path

import pytest

from engine.events import load_event_fixture
from engine.events.projection import project_graph
from engine.events.store import InMemoryEventStore

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "events.jsonl"


def test_projection_of_fixture_graph() -> None:
    snap = project_graph(load_event_fixture(FIXTURE))

    assert snap["synthetic"] is True
    assert snap["last_sequence"] == 20
    assert snap["run"]["status"] == "completed"
    assert snap["run"]["accepted_candidate_id"] == "candidate-fused"

    nodes = {n["id"]: n for n in snap["nodes"]}
    assert set(nodes) == {
        "candidate-infra",
        "candidate-performance",
        "candidate-security",
        "candidate-performance-v2",
        "candidate-fused",
    }
    assert nodes["candidate-performance-v2"]["parent_ids"] == ["candidate-performance"]
    assert nodes["candidate-fused"]["parent_ids"] == ["candidate-infra", "candidate-performance-v2"]
    assert nodes["candidate-infra"]["team_id"] == "team-infra"

    ancestry = {(e["source"], e["target"]) for e in snap["edges"] if e["kind"] == "ancestry"}
    assert ancestry == {
        ("candidate-performance", "candidate-performance-v2"),
        ("candidate-infra", "candidate-fused"),
        ("candidate-performance-v2", "candidate-fused"),
    }
    causal = {(e["source"], e["target"], e["relation"]) for e in snap["edges"] if e["kind"] == "causal"}
    assert causal == {
        ("discovery-non-atomic", "candidate-performance", "direct_impact"),
        ("discovery-non-atomic", "candidate-security", "downstream_impact"),
        ("discovery-non-atomic", "candidate-performance-v2", "replanned"),
        ("discovery-striped-locks", "candidate-performance-v2", "knowledge_transferred"),
    }

    discoveries = {d["id"]: d for d in snap["discoveries"]}
    assert discoveries["discovery-non-atomic"]["status"] == "verified"
    assert discoveries["discovery-non-atomic"]["kind"] == "negative"
    assert discoveries["discovery-striped-locks"]["summary"].startswith("Striped locks")

    agents = {a["id"]: a for a in snap["agents"]}
    assert agents["agent-performance"] == {
        "id": "agent-performance",
        "candidate_id": "candidate-performance-v2",
        "status": "replanned",
        "provider": "fixture-provider",
        "model": "fixture-model",
    }
    assert agents["agent-security"]["status"] == "paused"
    assert agents["agent-infra"]["status"] == "running"
    json.dumps(snap)  # JSON-serializable


@pytest.mark.asyncio
async def test_projection_rebuilds_identically_from_store_replay() -> None:
    from engine.ports import EventDraft

    fixture_events = load_event_fixture(FIXTURE)
    store = InMemoryEventStore()
    for i, event in enumerate(fixture_events):
        await store.append(
            EventDraft(
                tenant_id=event.tenant_id,
                project_id=event.project_id,
                run_id="live",
                actor=event.actor,
                type=event.type,
                payload=event.payload,
            ),
            f"k{i}",
        )
    live = project_graph(await store.list("live"))
    expected = project_graph(fixture_events)
    assert live["synthetic"] is False
    assert live["run"]["id"] == "live"
    for key in ("nodes", "edges", "discoveries", "agents", "last_sequence"):
        assert live[key] == expected[key]

    partial = project_graph(await store.list("live", after_sequence=0))
    assert partial == live


def test_empty_projection() -> None:
    snap = project_graph([])
    assert snap["nodes"] == [] and snap["last_sequence"] == 0 and snap["synthetic"] is False
