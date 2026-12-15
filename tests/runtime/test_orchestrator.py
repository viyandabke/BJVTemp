from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from engine.ports import RunController, StartRunRequest
from engine.runtime.evaluator_adapter import InterimKVEvaluator
from engine.runtime.orchestrator import Orchestrator
from engine.runtime.workspace import GitWorktreeManager
from tests.runtime.conftest import CoordinatedAgentProvider, RecordingEventStore, RecordingMemory


@pytest.mark.asyncio
async def test_verified_contradiction_pauses_direct_agent_and_starts_replan(tmp_path: Path) -> None:
    store = RecordingEventStore()
    memory = RecordingMemory()
    provider = CoordinatedAgentProvider()
    controller = Orchestrator(
        event_store=store,
        workspace_manager=GitWorktreeManager(tmp_path / "workspaces", tmp_path / "workspace-artifacts"),
        memory=memory,
        agent_provider=provider,
        evaluator=InterimKVEvaluator(timeout_seconds=10),
        artifacts_root=tmp_path / "artifacts",
    )
    assert isinstance(controller, RunController)

    run_id = await asyncio.wait_for(
        controller.start_run(StartRunRequest(objective="Make concurrent batch writes correct")),
        timeout=1,
    )
    await controller.wait_for_run(run_id, timeout=10)

    events = await store.list(run_id)
    types = [event.type for event in events]
    assert all(event.synthetic is False for event in events)
    assert types[0] == "run.started"
    assert types[-1] == "run.completed"
    assert len(memory.sources) == 2
    projected_status = {
        event.payload.candidate_id: event.payload.status
        for event in events
        if event.type == "candidate.created"
    }
    for event in events:
        if event.type != "candidate.status_changed":
            continue
        assert event.payload.old_status == projected_status[event.payload.candidate_id]
        projected_status[event.payload.candidate_id] = event.payload.new_status
    outcomes = [event.payload.outcome for event in events if event.type == "evaluation.completed"]
    assert "discovery.learned" in types, f"types={types!r} outcomes={outcomes!r}"
    assert len(memory.persisted) == 1

    learned = types.index("discovery.learned")
    persisted = types.index("memory.persisted")
    verified = types.index("discovery.status_changed")
    constraint = types.index("constraint.verified")
    impact = types.index("impact.analyzed")
    assert learned < persisted < verified < constraint < impact

    impact_event = next(event for event in events if event.type == "impact.analyzed")
    assert any(candidate_id.startswith("candidate-team-performance") for candidate_id in impact_event.payload.direct_candidate_ids)
    assert any(candidate_id.startswith("candidate-team-security") for candidate_id in impact_event.payload.downstream_candidate_ids)

    paused = [event for event in events if event.type == "agent.paused"]
    assert len(paused) == 1
    assert "team-performance" in paused[0].payload.candidate_id
    assert all("team-security" not in event.payload.candidate_id for event in paused)

    replanned = next(event for event in events if event.type == "agent.replanned")
    replan_started_index = next(
        index
        for index, event in enumerate(events)
        if event.type == "agent.started" and event.payload.candidate_id == replanned.payload.new_candidate_id
    )
    assert replan_started_index < events.index(replanned)
    replan_request = provider.requests[replanned.payload.agent_id]
    assert replan_request.revised_constraints == ["Do not assume kv.batch_write.atomic = true; repair or avoid it."]
    assert any(item.discovery_id for item in replan_request.memory_bundle)


@pytest.mark.asyncio
async def test_pause_methods_are_scoped_and_idempotent(tmp_path: Path) -> None:
    store = RecordingEventStore()
    controller = Orchestrator(
        event_store=store,
        workspace_manager=GitWorktreeManager(tmp_path / "workspaces", tmp_path / "workspace-artifacts"),
        memory=RecordingMemory(),
        agent_provider=CoordinatedAgentProvider(),
        evaluator=InterimKVEvaluator(timeout_seconds=10),
        artifacts_root=tmp_path / "artifacts",
    )

    assert await controller.pause_agent("missing", "manual") is False
    assert await controller.pause_run("missing", "manual") is False


class QueuedMemory(RecordingMemory):
    """Cognee Cloud answers 'queued' (accepted, still indexing) for every write."""

    async def persist_discovery(self, discovery, tenant_id: str, project_id: str):
        receipt = await super().persist_discovery(discovery, tenant_id, project_id)
        return receipt.model_copy(update={"status": "queued"})


@pytest.mark.asyncio
async def test_queued_cognee_write_still_emits_memory_persisted_and_team_tasks(tmp_path: Path) -> None:
    store = RecordingEventStore()
    provider = CoordinatedAgentProvider()
    controller = Orchestrator(
        event_store=store,
        workspace_manager=GitWorktreeManager(tmp_path / "workspaces", tmp_path / "workspace-artifacts"),
        memory=QueuedMemory(),
        agent_provider=provider,
        evaluator=InterimKVEvaluator(timeout_seconds=10),
        artifacts_root=tmp_path / "artifacts",
    )
    run_id = await controller.start_run(StartRunRequest(objective="Make concurrent batch writes correct"))
    await controller.wait_for_run(run_id, timeout=10)
    types = [event.type for event in await store.list(run_id)]

    assert "memory.persisted" in types
    seed = tmp_path / "artifacts" / run_id / "seed"
    assert ".swarm/" in (seed / ".gitignore").read_text()
    assert not (seed / "probe.py").exists() and not (seed / "README.md").exists()
    assert "trap" not in (seed / "kvstore.py").read_text().lower()
    infra = next(r for r in provider.requests.values() if r.team_id == "team-infra")
    perf = next(r for r in provider.requests.values() if r.team_id == "team-performance" and not r.revised_constraints)
    replan = next(r for r in provider.requests.values() if r.revised_constraints)
    assert "TEAM TASK" in infra.objective and "batch_write" in infra.objective
    assert infra.objective != perf.objective
    assert "NOT atomic" in replan.objective


def _prior_discovery_memory(assumption_key: str = "kv.batch_write.atomic") -> RecordingMemory:
    from engine.ports import RecalledItem

    memory = RecordingMemory()
    memory.items.append(
        RecalledItem(
            text=f"record_type: discovery\ndiscovery_id: discovery-prior\nkind: negative\nassumption_key: {assumption_key}\n",
            discovery_id="discovery-prior",
            score=0.4,
        )
    )
    return memory


def _controller(tmp_path: Path, memory, provider) -> tuple[Orchestrator, RecordingEventStore]:
    store = RecordingEventStore()
    return (
        Orchestrator(
            event_store=store,
            workspace_manager=GitWorktreeManager(tmp_path / "workspaces", tmp_path / "workspace-artifacts"),
            memory=memory,
            agent_provider=provider,
            evaluator=InterimKVEvaluator(timeout_seconds=10),
            artifacts_root=tmp_path / "artifacts",
        ),
        store,
    )


@pytest.mark.asyncio
async def test_recalled_discovery_is_reverified_and_changes_the_initial_plan(tmp_path: Path) -> None:
    provider = CoordinatedAgentProvider()
    controller, store = _controller(tmp_path, _prior_discovery_memory(), provider)
    run_id = await controller.start_run(
        StartRunRequest(objective="Improve the kvstore", team_ids=["team-infra", "team-performance"])
    )
    await controller.wait_for_run(run_id, timeout=15)
    events = await store.list(run_id)
    types = [event.type for event in events]

    verified = types.index("constraint.verified")
    assert verified < types.index("agent.started"), types
    assert events[verified].payload.verifier_id == "deterministic-verifier:preflight"
    assert "agent.paused" not in types and "agent.replanned" not in types
    created = [event.payload for event in events if event.type == "candidate.created"]
    assert len(created) == 2
    transferred = [event.payload for event in events if event.type == "knowledge.transferred"]
    assert {p.destination_candidate_id for p in transferred} == {p.candidate_id for p in created}
    for request in provider.requests.values():
        assert request.revised_constraints, request.agent_id
        assert "VERIFIED CONSTRAINT" in request.objective
        assert "You may assume batch_write is atomic" not in request.objective
    outcomes = [event.payload.outcome.value for event in events if event.type == "evaluation.completed"]
    assert outcomes == ["passed", "passed"]


@pytest.mark.asyncio
async def test_recalled_discovery_that_does_not_reproduce_is_ignored(tmp_path: Path) -> None:
    provider = CoordinatedAgentProvider(expected_initial_agents=2)
    controller, store = _controller(tmp_path, _prior_discovery_memory("kv.get.fast"), provider)
    run_id = await controller.start_run(
        StartRunRequest(objective="Improve the kvstore", team_ids=["team-infra", "team-performance"])
    )
    await controller.wait_for_run(run_id, timeout=15)
    types = [event.type for event in await store.list(run_id)]
    assert "deterministic-verifier:preflight" not in str(await store.list(run_id))
    assert "agent.paused" in types  # unchanged plan: the real contradiction is found the slow way
