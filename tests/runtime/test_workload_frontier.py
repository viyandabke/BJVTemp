"""Workload-independent frontier orchestration with the unrelated slug workload."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from engine.models import Usage
from engine.ports import AgentHandle, AgentRunResult, AgentStreamItem, RecalledItem, StartRunRequest, StopResult
from engine.runtime.evaluator_adapter import InterimKVEvaluator
from engine.runtime.orchestrator import Orchestrator, load_proposals
from engine.runtime.workspace import GitWorktreeManager
from tests.runtime.conftest import RecordingEventStore, RecordingMemory

ROOT = Path(__file__).resolve().parents[2]
SLUG = ROOT / "workloads" / "slug"


class SlugProvider:
    name = "slug-fake"

    def __init__(self, proposals: dict | None = None) -> None:
        self.proposals = proposals
        self.requests = {}
        self.started_strategies: list[str] = []

    async def start(self, request) -> AgentHandle:
        self.requests[request.agent_id] = request
        match = re.search(r"YOUR STRATEGY \(([^)]+)\)", request.objective)
        if match:
            self.started_strategies.append(match.group(1))
        return AgentHandle(agent_id=request.agent_id, provider=self.name, started_at=datetime.now(UTC))

    async def stream(self, handle):
        yield AgentStreamItem(kind="text", preview="working", timestamp=datetime.now(UTC))

    async def wait(self, handle) -> AgentRunResult:
        request = self.requests[handle.agent_id]
        output = None
        if request.candidate_id.startswith("propose-") and self.proposals is not None:
            output = {"strategies": self.proposals[request.team_id]}
        return AgentRunResult(exit_status="completed", structured_output=output, usage=Usage(turns=1))

    async def request_stop(self, handle, reason: str) -> StopResult:
        return StopResult(graceful=True, reason=reason)


def _controller(tmp_path: Path, provider: SlugProvider, *, memory=None, proposals=None, mode="frontier"):
    store = RecordingEventStore()
    controller = Orchestrator(
        event_store=store,
        workspace_manager=GitWorktreeManager(tmp_path / "workspaces", tmp_path / "workspace-artifacts"),
        memory=memory or RecordingMemory(),
        agent_provider=provider,
        evaluator=InterimKVEvaluator(workload="slug", timeout_seconds=10),
        artifacts_root=tmp_path / "artifacts",
        mode=mode,
        max_concurrency=2,
        proposals=proposals,
    )
    return controller, store


@pytest.mark.asyncio
async def test_slug_recall_prunes_idempotent_candidates_before_start_and_runs_ascii_candidates(tmp_path: Path) -> None:
    memory = RecordingMemory()
    memory.items.append(RecalledItem(
        text="record_type: discovery\ndiscovery_id: old-slug\nkind: negative\nassumption_key: slug.idempotent\n",
        discovery_id="old-slug",
        score=0.8,
    ))
    proposals = load_proposals(SLUG / "example_proposals.json")
    provider = SlugProvider()
    controller, store = _controller(tmp_path, provider, memory=memory, proposals=proposals)

    run_id = await controller.start_run(StartRunRequest(
        objective="Improve the slug utility", team_ids=list(proposals), workload="slug"
    ))
    await controller.wait_for_run(run_id, timeout=30)
    events = await store.list(run_id)
    created = {e.payload.strategy: e.payload.candidate_id for e in events
               if e.type == "candidate.created" and e.payload.strategy}

    pruned = [e.payload.candidate_ids for e in events if e.type == "frontier.pruned"]
    assert pruned == [[created["api-normalization"], created["property-coverage"]]]
    started_ids = {e.payload.candidate_id for e in events if e.type == "agent.started"}
    assert not (set(pruned[0]) & started_ids)
    assert set(provider.started_strategies) == {"api-validation", "encoding-boundary"}
    outcomes = {e.payload.candidate_id: e.payload.outcome.value
                for e in events if e.type == "evaluation.completed"}
    assert outcomes == {created["api-validation"]: "passed", created["encoding-boundary"]: "passed"}
    verified = next(e.payload for e in events if e.type == "constraint.verified")
    assert verified.verifier_id == "deterministic-verifier:preflight"


def test_slug_seed_uses_manifest_hidden_files(tmp_path: Path) -> None:
    controller, _ = _controller(tmp_path, SlugProvider())
    seed, _ = controller._seed_repository("run-slug-seed")
    assert (seed / "slug.py").is_file()
    for name in json.loads((SLUG / "workload.json").read_text())["hidden"]:
        assert not (seed / name).exists(), name


@pytest.mark.asyncio
async def test_slug_frontier_prompts_use_manifest_objectives_and_context_without_kvstore_text(tmp_path: Path) -> None:
    proposals = load_proposals(SLUG / "example_proposals.json")
    provider = SlugProvider(proposals)
    memory = RecordingMemory()
    controller, store = _controller(tmp_path, provider, memory=memory)
    run_id = await controller.start_run(StartRunRequest(
        objective="Improve slug generation", team_ids=list(proposals), workload="slug"
    ))
    await controller.wait_for_run(run_id, timeout=30)
    await store.list(run_id)

    prompts = [request.objective for request in provider.requests.values()]
    assert prompts
    assert all("kvstore" not in prompt.lower() and "batch_write" not in prompt.lower() for prompt in prompts)
    proposal_prompts = [request.objective for request in provider.requests.values()
                        if request.candidate_id.startswith("propose-")]
    assert proposal_prompts and all("def slugify" in prompt for prompt in proposal_prompts)
    assert any("Improve predictable slug behavior for API consumers." in prompt for prompt in prompts)
    assert memory.sources == []  # legacy kvstore fixtures are not relevant to this workload


@pytest.mark.asyncio
async def test_slug_reactive_mode_fails_with_clear_workload_error(tmp_path: Path) -> None:
    controller, _ = _controller(tmp_path, SlugProvider(), mode="reactive")
    with pytest.raises(ValueError, match=r"reactive mode.*kvstore.*slug"):
        await controller.start_run(StartRunRequest(objective="Improve slugs", workload="slug"))
