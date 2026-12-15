"""Frontier mode (NEXT_PHASE B+C): agent-declared assumptions, queued candidates, prune before start.

The fake provider only stands in for the LLM (it writes proposal JSON and finishes or waits);
workspaces, the trusted evaluator, verification and impact analysis are the real ones.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from engine.models import Usage
from engine.ports import AgentHandle, AgentRunResult, AgentStreamItem, StartRunRequest, StopResult
from engine.runtime.evaluator_adapter import InterimKVEvaluator
from engine.runtime.orchestrator import Orchestrator, load_proposals
from engine.runtime.workspace import GitWorktreeManager
from tests.runtime.conftest import RecordingEventStore, RecordingMemory

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "workloads" / "kvstore" / "example_proposals.json"
REGISTRY = {
    "kv.batch_write.atomic": {
        "description": "concurrent batch_write calls never lose an update",
        "component": "kvstore.batch_write",
    },
    "kv.increment.atomic": {
        "description": "concurrent increment calls never lose an update",
        "component": "kvstore.increment",
    },
}
TEAMS = ["team-infra", "team-performance", "team-security"]


class FrontierProvider:
    """Proposal agents return ``proposals[team]``; execution agents finish at once, except the
    strategies in ``hold``, which keep running until ``release_on`` starts (or they are stopped)."""

    name = "frontier-fake"

    def __init__(self, proposals: dict | None, *, hold=(), release_on: str | None = None) -> None:
        self.proposals = proposals
        self.hold = set(hold)
        self.release_on = release_on
        self.requests = {}
        self.started_strategies: list[str] = []
        self._stops: dict[str, asyncio.Event] = {}
        self._release = asyncio.Event()

    @staticmethod
    def strategy_of(request) -> str | None:
        match = re.search(r"YOUR STRATEGY \(([^)]+)\)", request.objective)
        return match.group(1) if match else None

    async def start(self, request) -> AgentHandle:
        self.requests[request.agent_id] = request
        self._stops[request.agent_id] = asyncio.Event()
        strategy = self.strategy_of(request)
        if strategy:
            self.started_strategies.append(strategy)
            if strategy == self.release_on:
                self._release.set()
        return AgentHandle(agent_id=request.agent_id, provider=self.name, started_at=datetime.now(UTC))

    async def stream(self, handle):
        yield AgentStreamItem(kind="text", preview=f"working:{handle.agent_id}", timestamp=datetime.now(UTC))

    async def request_stop(self, handle, reason: str) -> StopResult:
        self._stops[handle.agent_id].set()
        return StopResult(graceful=True, reason=reason)

    async def wait(self, handle) -> AgentRunResult:
        request = self.requests[handle.agent_id]
        if request.candidate_id.startswith("propose-"):
            output = None
            if self.proposals is not None and request.team_id in self.proposals:
                output = {"strategies": self.proposals[request.team_id]}
            usage = Usage(turns=1, input_tokens=1000, output_tokens=200, monetary_cost_usd=0.01)
            return AgentRunResult(exit_status="completed", structured_output=output, usage=usage)
        if self.strategy_of(request) in self.hold:
            stop = asyncio.create_task(self._stops[handle.agent_id].wait())
            release = asyncio.create_task(self._release.wait())
            done, pending = await asyncio.wait({stop, release}, timeout=5, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            if stop in done:
                return AgentRunResult(exit_status="stopped", usage=Usage(turns=1))
        return AgentRunResult(exit_status="completed", usage=Usage(turns=1))


def _orchestrator(tmp_path: Path, provider, memory=None, **kwargs):
    store = RecordingEventStore()
    controller = Orchestrator(
        event_store=store,
        workspace_manager=GitWorktreeManager(tmp_path / "workspaces", tmp_path / "workspace-artifacts"),
        memory=memory or RecordingMemory(),
        agent_provider=provider,
        evaluator=InterimKVEvaluator(timeout_seconds=10),
        artifacts_root=tmp_path / "artifacts",
        mode="frontier",
        max_concurrency=2,
        predicates=REGISTRY,
        **kwargs,
    )
    return controller, store


async def _run(controller, store, teams=TEAMS):
    run_id = await controller.start_run(StartRunRequest(objective="Improve the kvstore", team_ids=teams))
    await controller.wait_for_run(run_id, timeout=30)
    return await store.list(run_id)


def _created(events) -> dict[str, object]:
    return {e.payload.strategy: e.payload for e in events if e.type == "candidate.created" and e.payload.strategy}


def _example() -> dict:
    return load_proposals(EXAMPLE)


def test_example_proposals_file_matches_the_worked_example() -> None:
    proposals = _example()
    flat = {s["name"]: (team, s["relies_on"]) for team, items in proposals.items() for s in items}
    assert flat == {
        "I1": ("team-infra", ["kv.batch_write.atomic"]),
        "I2": ("team-infra", ["kv.increment.atomic"]),
        "P2": ("team-performance", ["kv.increment.atomic"]),
        "P1": ("team-performance", ["kv.batch_write.atomic"]),
        "S1": ("team-security", ["kv.batch_write.atomic"]),
    }


@pytest.mark.asyncio
async def test_proposals_become_queued_candidates_with_declared_assumptions(tmp_path: Path) -> None:
    proposals = {
        "team-infra": [
            {"name": "lock-it", "approach": "wrap transfer in a lock",
             "relies_on": ["kv.increment.atomic", "kv.get.fast"], "hypotheses": ["the lock is cheap"]},
        ],
        "team-performance": "not a list",  # invalid output -> one candidate, no assumptions
    }
    controller, store = _orchestrator(tmp_path, FrontierProvider(proposals))
    events = await _run(controller, store, teams=["team-infra", "team-performance"])
    types = [e.type for e in events]
    assert types[-1] == "run.completed" and all(e.synthetic is False for e in events)

    created = [e.payload for e in events if e.type == "candidate.created"]
    assert all(p.status.value == "proposed" for p in created)  # then status_changed -> queued
    lock = next(p for p in created if p.strategy == "lock-it")
    assert lock.assumption_keys == ["kv.increment.atomic"]  # registered keys only
    assert "the lock is cheap" in lock.hypotheses
    assert any("kv.get.fast" in h for h in lock.hypotheses)  # unregistered claim stays a hypothesis
    fallback = next(p for p in created if p.team_id == "team-performance")
    assert fallback.assumption_keys == [] and fallback.strategy is None
    reasons = [e.payload.reason for e in events if e.type == "candidate.status_changed"]
    assert any("no valid proposal" in r for r in reasons)

    # Every executed candidate was leased before it started.
    for started in (e for e in events if e.type == "agent.started" and not e.payload.candidate_id.startswith("propose-")):
        leased = [i for i, e in enumerate(events) if e.type == "agent.leased" and e.payload.candidate_id == started.payload.candidate_id]
        assert leased and leased[0] < events.index(started)

    # Execution prompts carry the strategy but no hardcoded assumption clause.
    execution = [r for r in controller.agent_provider.requests.values() if not r.candidate_id.startswith("propose-")]
    assert any("YOUR STRATEGY (lock-it)" in r.objective for r in execution)
    assert not any("may assume batch_write is atomic" in r.objective for r in execution)


@pytest.mark.asyncio
async def test_worked_example_prunes_queued_candidates_before_they_start(tmp_path: Path) -> None:
    provider = FrontierProvider(_example(), hold={"P2"}, release_on="I2")
    controller, store = _orchestrator(tmp_path, provider)
    events = await _run(controller, store)
    by_strategy = {name: p.candidate_id for name, p in _created(events).items()}
    assert set(by_strategy) == {"I1", "I2", "P1", "P2", "S1"}

    pruned = [e.payload for e in events if e.type == "frontier.pruned"]
    assert len(pruned) == 1
    assert set(pruned[0].candidate_ids) == {by_strategy["P1"], by_strategy["S1"]}
    started = {e.payload.candidate_id for e in events if e.type == "agent.started"}
    assert by_strategy["P1"] not in started and by_strategy["S1"] not in started
    assert {"I1", "P2", "I2"} <= set(provider.started_strategies)
    assert "P1" not in provider.started_strategies and "S1" not in provider.started_strategies

    # Precision: P2 relies only on kv.increment.atomic, which holds; never paused or pruned.
    assert not [e for e in events if e.type == "agent.paused"]
    p2_statuses = [e.payload.new_status.value for e in events
                   if e.type == "candidate.status_changed" and e.payload.candidate_id == by_strategy["P2"]]
    assert "pruned" not in p2_statuses and "paused" not in p2_statuses

    constraint = next(i for i, e in enumerate(events) if e.type == "constraint.verified")
    prune_index = next(i for i, e in enumerate(events) if e.type == "frontier.pruned")
    assert constraint < prune_index
    completed = events[-1].payload
    assert "2 of 5 candidates pruned before start" in completed.summary


@pytest.mark.asyncio
async def test_recalled_discovery_prunes_before_any_agent_starts(tmp_path: Path) -> None:
    from engine.ports import RecalledItem

    memory = RecordingMemory()
    memory.items.append(RecalledItem(
        text="record_type: discovery\ndiscovery_id: discovery-prior\nkind: negative\nassumption_key: kv.batch_write.atomic\n",
        discovery_id="discovery-prior",
        score=0.4,
    ))
    provider = FrontierProvider(_example())
    controller, store = _orchestrator(tmp_path, provider, memory=memory)
    events = await _run(controller, store)
    by_strategy = {name: p.candidate_id for name, p in _created(events).items()}

    pruned = [e for e in events if e.type == "frontier.pruned"]
    assert len(pruned) == 1
    assert set(pruned[0].payload.candidate_ids) == {by_strategy[s] for s in ("I1", "P1", "S1")}
    first_execution = next(i for i, e in enumerate(events)
                           if e.type == "agent.started" and not e.payload.candidate_id.startswith("propose-"))
    assert events.index(pruned[0]) < first_execution
    verifier = next(e for e in events if e.type == "constraint.verified").payload.verifier_id
    assert verifier == "deterministic-verifier:preflight"
    assert sorted(provider.started_strategies) == ["I2", "P2"]
    assert "3 of 5 candidates pruned before start" in events[-1].payload.summary
    assert not memory.persisted  # already in memory; not duplicated


@pytest.mark.asyncio
async def test_scripted_proposals_skip_the_propose_agents_and_say_so(tmp_path: Path) -> None:
    provider = FrontierProvider(None)
    controller, store = _orchestrator(tmp_path, provider, proposals=_example())
    events = await _run(controller, store)
    assert not any(r.candidate_id.startswith("propose-") for r in provider.requests.values())
    assert len(_created(events)) == 5
    reasons = [e.payload.reason for e in events if e.type == "candidate.status_changed"]
    assert any("scripted proposals, live execution" in r for r in reasons)
    assert "scripted proposals, live execution" in events[-1].payload.summary


def test_example_proposals_are_not_in_the_agent_seed(tmp_path: Path) -> None:
    controller, _ = _orchestrator(tmp_path, FrontierProvider(None))
    root, _ = controller._seed_repository("run-seedcheck")
    for name in ("example_proposals.json", "predicates.json", "probe.py", "README.md"):
        assert not (root / name).exists(), name
    json.loads((ROOT / "workloads" / "kvstore" / "example_proposals.json").read_text())


def test_demo_run_frontier_flags() -> None:
    from scripts import demo_run

    args = demo_run.parse_args(["--mode", "frontier", "--proposals", str(EXAMPLE)])
    assert (args.mode, args.max_concurrency, args.proposals) == ("frontier", 2, EXAMPLE)
    # Frontier is the launcher default since 13:30 (live smoke run-c01aaddcdae7 passed); reactive stays available.
    assert demo_run.parse_args([]).mode == "frontier" and demo_run.parse_args([]).max_concurrency == 2
    assert demo_run.parse_args(["--mode", "reactive"]).max_concurrency == 3
    with pytest.raises(SystemExit):
        demo_run.parse_args(["--mode", "reactive", "--proposals", str(EXAMPLE)])


@pytest.mark.asyncio
async def test_outcomes_follow_declared_predicates_with_the_shipped_registry(tmp_path: Path) -> None:
    from engine.runtime.orchestrator import load_predicates
    provider = FrontierProvider(_example(), hold={"P2"}, release_on="I2")
    store = RecordingEventStore()
    controller = Orchestrator(
        event_store=store,
        workspace_manager=GitWorktreeManager(tmp_path / "w", tmp_path / "wa"),
        memory=RecordingMemory(), agent_provider=provider,
        evaluator=InterimKVEvaluator(timeout_seconds=10), artifacts_root=tmp_path / "a",
        mode="frontier", max_concurrency=2,
    )
    assert set(controller.predicates) == set(REGISTRY)
    events = await _run(controller, store)
    by_id = {p.candidate_id: name for name, p in _created(events).items()}
    outcomes = {by_id[e.payload.candidate_id]: e.payload.outcome.value for e in events if e.type == "evaluation.completed"}
    assert outcomes == {"I1": "failed", "P2": "passed", "I2": "passed"}


@pytest.mark.asyncio
async def test_proposal_agents_get_the_source_inline_and_enough_turns(tmp_path: Path) -> None:
    # Live smoke run-7d5aa09d66db: both haiku proposal agents spent their 3 turns reading files
    # (exit budget_exhausted) and never wrote proposals.
    provider = FrontierProvider({"team-infra": _example()["team-infra"]})
    controller, store = _orchestrator(tmp_path, provider)
    await _run(controller, store, teams=["team-infra"])
    proposal = next(r for r in provider.requests.values() if r.candidate_id.startswith("propose-"))
    assert proposal.budget.turn_limit >= 6
    assert "class KVStore" in proposal.objective
    assert "probe" not in proposal.objective.lower()  # no answer key


@pytest.mark.asyncio
async def test_a_strategy_that_repairs_a_predicate_is_not_pruned_for_it(tmp_path: Path) -> None:
    # Live run-c01aaddcdae7: single-lock-batch-fix proposed to *repair* batch_write, declared it in
    # relies_on, and was pruned. A repaired key is a claim to check later, never a pruning assumption.
    from engine.ports import RecalledItem

    memory = RecordingMemory()
    memory.items.append(RecalledItem(
        text="record_type: discovery\ndiscovery_id: discovery-prior\nkind: negative\nassumption_key: kv.batch_write.atomic\n",
        discovery_id="discovery-prior",
        score=0.4,
    ))
    proposals = {"team-performance": [
        {"name": "fix-batch", "approach": "Hold the lock across batch_write's read-modify-write, then batch updates.",
         "relies_on": ["kv.batch_write.atomic", "kv.increment.atomic"], "repairs": ["kv.batch_write.atomic", "kv.other"],
         "hypotheses": []},
        {"name": "use-batch", "approach": "Flush buffered updates with batch_write.",
         "relies_on": ["kv.batch_write.atomic"], "hypotheses": []},
    ]}
    provider = FrontierProvider(proposals)
    controller, store = _orchestrator(tmp_path, provider, memory=memory)
    events = await _run(controller, store, teams=["team-performance"])
    created = _created(events)
    assert created["fix-batch"].assumption_keys == ["kv.increment.atomic"]
    assert any("repairs kv.batch_write.atomic" in h for h in created["fix-batch"].hypotheses)
    assert any("kv.other" in h for h in created["fix-batch"].hypotheses)
    pruned = [e.payload for e in events if e.type == "frontier.pruned"]
    assert [p.candidate_ids for p in pruned] == [[created["use-batch"].candidate_id]]
    assert "fix-batch" in provider.started_strategies

    # Live run-cc411e19421f: thread-local-buffer-with-atomic-batch claimed to repair batch_write, left it
    # non-atomic, and passed. A claimed repair is checked on the candidate's own snapshot (D-019). The
    # fake agent edits nothing, so batch_write is still broken and the candidate fails.
    fix_id = created["fix-batch"].candidate_id
    evaluation = next(e.payload for e in events if e.type == "evaluation.completed" and e.payload.candidate_id == fix_id)
    assert evaluation.outcome.value == "failed"
    assert evaluation.metrics["repair_claims_failed"] == 1.0
    final = [e.payload for e in events if e.type == "candidate.status_changed" and e.payload.candidate_id == fix_id][-1]
    assert final.new_status.value == "failed"
    assert "claimed repair of kv.batch_write.atomic" in final.reason


def test_parse_strategies_moves_repaired_keys_out_of_relies_on() -> None:
    from engine.runtime.orchestrator import parse_strategies

    strategies, problem = parse_strategies({"strategies": [
        {"name": "a", "approach": "x", "relies_on": ["k1", "k2"], "repairs": ["k1"], "hypotheses": ["h"]},
        {"name": "b", "approach": "y", "relies_on": ["k1"], "repairs": "not a list"},
    ]})
    assert problem is None
    assert strategies[0]["relies_on"] == ["k2"] and strategies[0]["repairs"] == ["k1"]
    assert strategies[1]["relies_on"] == ["k1"] and strategies[1]["repairs"] == []


def test_proposal_prompt_separates_relies_on_from_repairs() -> None:
    from engine.runtime.orchestrator import PROPOSAL_RESULT

    assert '"repairs"' in PROPOSAL_RESULT
    assert "without changing" in PROPOSAL_RESULT


@pytest.mark.asyncio
async def test_proposal_agent_usage_is_reported_in_the_run_summary(tmp_path: Path) -> None:
    proposals = {team: _example()[team] for team in ("team-infra", "team-performance")}
    controller, store = _orchestrator(tmp_path, FrontierProvider(proposals))
    events = await _run(controller, store, teams=["team-infra", "team-performance"])
    summary = events[-1].payload.summary
    assert "proposal agents: 2 of 2 reported usage" in summary
    assert "2000 input / 400 output tokens" in summary
    assert "$0.02 CLI-reported API-price estimate" in summary


@pytest.mark.asyncio
async def test_scripted_runs_report_no_proposal_usage(tmp_path: Path) -> None:
    controller, store = _orchestrator(tmp_path, FrontierProvider(None), proposals=_example())
    events = await _run(controller, store)
    assert "proposal agents: none (scripted proposals)" in events[-1].payload.summary
