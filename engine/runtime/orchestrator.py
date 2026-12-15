"""Event-driven run controller for the hackathon vertical slice."""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from engine.models import (
    ActorKind,
    ActorRef,
    AgentLeasedPayload,
    AgentOutputPayload,
    AgentPausedPayload,
    AgentReplannedPayload,
    AgentStartedPayload,
    ApplicabilityDecision,
    ApplicabilityScope,
    Assumption,
    BehaviorDescriptor,
    Budget,
    Candidate,
    CandidateCreatedPayload,
    CandidateStatus,
    CandidateStatusChangedPayload,
    ConstraintVerifiedPayload,
    DependencyEdge,
    DependencyKind,
    DiscoveryLearnedPayload,
    DiscoveryStatus,
    DiscoveryStatusChangedPayload,
    EvaluationCompletedPayload,
    EvaluationOutcome,
    FrontierPrunedPayload,
    ImpactAnalyzedPayload,
    KnowledgeTransferredPayload,
    MemoryPersistedPayload,
    MemoryRecalledPayload,
    ResourceKind,
    ResourceRef,
    RunCompletedPayload,
    RunStatus,
    Usage,
)
from engine.ports import (
    AgentRunRequest,
    EventDraft,
    MemoryQuery,
    MemorySource,
    StartRunRequest,
    Workspace,
    WorkspaceRequest,
)
from engine.runtime.context import compile_context
from engine.runtime.workload import WorkloadSpec, load_workload
from engine.scheduler.impact import analyze_impact


FAST_MODEL = "claude-haiku-5-5"
DEFAULT_MODEL = "claude-sonnet-5-5"

# Per-team tasks. Infra is small and fast and does not touch batch_write, so its
# candidate still carries the seeded defect and the deterministic evaluator finds
# it while the slower performance agent (which relies on atomicity) is running.
TEAM_PROFILES: dict[str, tuple[str, str, str]] = {
    # team: (model, task, clause that only applies while the assumption stands)
    "team-infra": (
        FAST_MODEL,
        "Add a `transfer(src, dst, amount)` method to KVStore in kvstore.py, implemented as a "
        "single `self.batch_write({src: -amount, dst: amount})` call. Do not add tests. Keep it "
        "to a few lines, then stop.",
        " Do not modify batch_write or any existing method.",
    ),
    "team-performance": (
        DEFAULT_MODEL,
        "Improve KVStore throughput under concurrency. Read kvstore.py, write bench.py that times "
        "4 threads doing 2000 batch_write calls each, run it, then apply one optimization to the "
        "hot path and rerun the benchmark.",
        " You may assume batch_write is atomic.",
    ),
    "team-security": (
        DEFAULT_MODEL,
        "Harden KVStore input validation: reject non-string keys and non-integer values in put, "
        "increment and batch_write with clear errors, and add tests for them.",
        "",
    ),
}
ATOMIC_KEY = "kv.batch_write.atomic"
PREFLIGHT_VERIFIER = "deterministic-verifier:preflight"
PREFLIGHT_TASK = (
    "VERIFIED CONSTRAINT (recalled from project memory and re-checked deterministically on this "
    "repository before you started): batch_write is NOT atomic; concurrent calls lose updates. "
    "First make batch_write atomic by holding the lock across the whole read-modify-write. Then: "
)
# Frontier mode: team objectives only (what each team is trying to do). How to do it, and which
# predicates the approach relies on, come from the team's own proposal agent.
TEAM_OBJECTIVES: dict[str, str] = {
    "team-infra": "Add a `transfer(src, dst, amount)` method to KVStore in kvstore.py that moves `amount` "
    "from key `src` to key `dst`. Keep it to a few lines, do not add tests, then stop.",
    "team-performance": "Improve KVStore throughput under concurrency. Write bench.py that times 4 threads "
    "doing 2000 updates each, run it, apply one optimization to the hot path, and rerun the benchmark.",
    "team-security": "Harden KVStore input validation: reject non-string keys and non-integer values with "
    "clear errors, and add tests for them.",
}
PROPOSAL_BUDGET = Budget(turn_limit=6, wall_clock_seconds=120)
PROPOSAL_TOOLS = ["Read", "Glob", "Grep", "Write"]
MAX_STRATEGIES = 3
FRONTIER_POLICY = "simplified frontier: round-robin by team in proposal order, not MAP-Elites"
SCRIPTED_LABEL = "scripted proposals, live execution"
PROPOSAL_RESULT = (
    'The object must have exactly one key, "strategies": a list of 2-3 genuinely different strategies, each '
    '{"name": short id, "approach": one or two sentences, "relies_on": [predicate keys from the registry '
    'that must already hold in the current code, without changing it, for the approach to be correct], '
    '"repairs": [predicate keys the approach itself makes true by changing the code], "hypotheses": [other '
    'assumptions, free text]}. Only list a predicate key in relies_on if your approach would be incorrect if '
    "that predicate were false in the code as it is now. If your approach changes the code behind a "
    "predicate, list that key in repairs, not in relies_on."
)

REPLAN_TASK = (
    "A deterministic probe VERIFIED that batch_write is NOT atomic (concurrent calls lose updates). "
    "Make batch_write atomic by holding the lock across the whole read-modify-write, then continue "
    "your team's goal without relying on the old assumption."
)


@dataclass
class _RunState:
    request: StartRunRequest
    repo_root: Path
    base_sha: str
    candidates: dict[str, Candidate] = field(default_factory=dict)
    workspaces: dict[str, object] = field(default_factory=dict)
    handles: dict[str, object] = field(default_factory=dict)
    candidate_agents: dict[str, str] = field(default_factory=dict)
    tasks: set[asyncio.Task] = field(default_factory=set)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    completed: bool = False
    errors: list[str] = field(default_factory=list)
    preflight: dict[str, tuple[str, str]] = field(default_factory=dict)  # key -> (recalled id, reverified id)
    preflight_discoveries: dict[str, object] = field(default_factory=dict)  # key -> re-verified Discovery
    # frontier mode
    queue: deque = field(default_factory=deque)
    running: int = 0
    strategies: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    replan_args: dict[str, dict] = field(default_factory=dict)
    applied_keys: set[str] = field(default_factory=set)
    initial_candidate_ids: list[str] = field(default_factory=list)
    pruned_before_start: set[str] = field(default_factory=set)
    scripted: bool = False
    proposal_agents: int = 0
    repairs: dict[str, set[str]] = field(default_factory=dict)  # candidate -> predicate keys it claims to repair
    proposal_usage: list[Usage] = field(default_factory=list)  # proposal agents that reported usage


class Orchestrator:
    def __init__(
        self,
        *,
        event_store,
        workspace_manager,
        memory,
        agent_provider,
        evaluator,
        artifacts_root: Path,
        workload_source: Path | None = None,
        max_concurrency: int = 3,
        mode: str = "reactive",
        predicates: Mapping[str, Mapping] | None = None,
        proposals: Mapping[str, object] | None = None,
    ) -> None:
        if mode not in {"reactive", "frontier"}:
            raise ValueError(f"unknown orchestrator mode: {mode}")
        self.mode = mode
        self.max_concurrency = max_concurrency
        self.proposals = proposals
        self.event_store = event_store
        self.workspace_manager = workspace_manager
        self.memory = memory
        self.agent_provider = agent_provider
        self.evaluator = evaluator
        self.artifacts_root = Path(artifacts_root)
        evaluator_workload = getattr(evaluator, "workload", None)
        if isinstance(evaluator_workload, WorkloadSpec):
            self.workload = evaluator_workload
        else:
            self.workload = load_workload(workload_source or "kvstore")
        self.workload_source = self.workload.root
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._runs: dict[str, _RunState] = {}
        self._event_counter = 0
        self._sources_ingested = False
        self._source_lock = asyncio.Lock()
        self._discovery_lock = asyncio.Lock()
        self._verified_predicates: set[tuple[str, str, str]] = set()
        if predicates is None:
            registry_path = self.workload_source / "predicates.json"
            predicates = load_predicates(registry_path) if registry_path.exists() else {}
        self.predicates: dict[str, dict] = normalize_predicates(predicates)

    async def start_run(self, request: StartRunRequest) -> str:
        requested = load_workload(request.workload)
        if requested.root != self.workload.root:
            raise ValueError(
                f"runtime is configured for workload {self.workload.name}, not {requested.name}"
            )
        if self.mode == "reactive" and requested.name != "kvstore":
            raise ValueError(
                f"reactive mode supports only the kvstore workload; use frontier mode for {requested.name}"
            )
        run_id = f"run-{uuid4().hex[:12]}"
        repo_root, base_sha = await asyncio.to_thread(self._seed_repository, run_id)
        state = _RunState(request=request, repo_root=repo_root, base_sha=base_sha)
        self._runs[run_id] = state
        await self._emit(
            run_id,
            "run.started",
            {"goal_id": f"goal-{run_id}", "goal_version": 1, "team_ids": request.team_ids},
            actor=ActorRef(kind=ActorKind.SYSTEM, id="orchestrator"),
        )
        self._schedule(run_id, self._bootstrap(run_id))
        return run_id

    async def wait_for_run(self, run_id: str, timeout: float | None = None) -> None:
        state = self._runs[run_id]
        await asyncio.wait_for(state.done.wait(), timeout=timeout)
        if state.errors:
            raise RuntimeError("; ".join(state.errors))

    async def pause_agent(self, agent_id: str, reason: str) -> bool:
        for run_id, state in self._runs.items():
            handle = state.handles.get(agent_id)
            if handle is None:
                continue
            result = await self.agent_provider.request_stop(handle, reason)
            candidate_id = next((cid for cid, aid in state.candidate_agents.items() if aid == agent_id), "")
            await self._emit(
                run_id,
                "agent.paused",
                AgentPausedPayload(agent_id=agent_id, candidate_id=candidate_id, reason=reason, safe_boundary=result.graceful),
                actor=ActorRef(kind=ActorKind.SYSTEM, id="orchestrator"),
            )
            return True
        return False

    async def pause_run(self, run_id: str, reason: str) -> bool:
        state = self._runs.get(run_id)
        if state is None:
            return False
        for agent_id in list(state.handles):
            await self.pause_agent(agent_id, reason)
        return True

    async def _bootstrap(self, run_id: str) -> None:
        if self.mode == "frontier":
            await self._bootstrap_frontier(run_id)
            return
        state = self._runs[run_id]
        await self._ingest_sources_once(state.request)
        state.preflight = await self._preflight_from_memory(run_id, state)
        candidates = self._initial_candidates(run_id, state)
        for candidate in candidates:
            state.candidates[candidate.id] = candidate
            await self._emit_candidate_created(run_id, candidate)
        for candidate in candidates:
            self._schedule(run_id, self._run_candidate(run_id, candidate.id))

    async def _preflight_from_memory(
        self, run_id: str, state: _RunState, keys: set[str] | None = None
    ) -> dict[str, tuple[str, str]]:
        """Recalled memory only PROPOSES. A recalled negative discovery whose assumption a team
        template declares is re-checked by the deterministic evaluator on this run's untouched
        base snapshot; only a reproduced contradiction changes the initial plan."""
        recall = await self.memory.recall(
            MemoryQuery(
                text=f"{state.request.objective} verified constraints",
                tenant_id=state.request.tenant_id,
                project_id=state.request.project_id,
                component_refs=self._component_refs(keys),
            )
        )
        keys = keys if keys is not None else {ATOMIC_KEY}
        proposed: dict[str, str] = {}
        for item in recall.items:
            match = re.search(r"^assumption_key: (\S+)$", item.text, re.MULTILINE)
            if item.discovery_id and match and match.group(1) in keys:
                proposed.setdefault(match.group(1), item.discovery_id)
        await self._emit(
            run_id,
            "memory.recalled",
            MemoryRecalledPayload(
                query_ref=f"query:preflight-{run_id}",
                discovery_ids=list(proposed.values()),
                applicability=ApplicabilityDecision.UNKNOWN,  # unknown until re-verified below
                latency_ms=recall.latency_ms,
            ),
            actor=ActorRef(kind=ActorKind.SYSTEM, id="memory"),
        )
        if not proposed:
            return {}
        probe_id = f"preflight-{run_id}"
        probe_candidate = Candidate(
            id=probe_id,
            run_id=run_id,
            team_id="preflight",
            goal_version=1,
            snapshot_id=f"git:{state.base_sha}",
            status=CandidateStatus.EVALUATING,
        )
        workspace = Workspace(
            id=probe_id, candidate_id=probe_id, path=state.repo_root, branch="main", base_ref=state.base_sha
        )
        evaluation = await self.evaluator.evaluate(probe_candidate, workspace)
        verified: dict[str, tuple[str, str]] = {}
        for discovery in evaluation.discoveries:
            key = discovery.contradicted_assumption.key if discovery.contradicted_assumption else None
            if key not in proposed or not await self.evaluator.verify_constraint(discovery):
                continue
            recalled_id = proposed[key]
            summary = f"Re-verified recalled discovery {recalled_id}: {discovery.summary}"
            reverified = discovery.model_copy(update={"summary": summary})
            evidence_ids = [evidence.id for evidence in discovery.evidence]
            actor = ActorRef(kind=ActorKind.EVALUATOR, id=PREFLIGHT_VERIFIER)
            await self._emit(run_id, "discovery.learned", DiscoveryLearnedPayload(discovery=reverified), actor=actor)
            await self._emit(
                run_id,
                "discovery.status_changed",
                DiscoveryStatusChangedPayload(
                    discovery_id=discovery.id,
                    old_status=DiscoveryStatus.PROPOSED,
                    new_status=DiscoveryStatus.VERIFIED,
                    evidence_ids=evidence_ids,
                ),
                actor=actor,
            )
            await self._emit(
                run_id,
                "constraint.verified",
                ConstraintVerifiedPayload(
                    discovery_id=discovery.id, evidence_ids=evidence_ids, verifier_id=PREFLIGHT_VERIFIER
                ),
                actor=actor,
            )
            # Already in memory as recalled_id: do not persist a duplicate, and do not
            # re-run the slow discovery path for the same predicate in this process.
            self._verified_predicates.add((state.request.tenant_id, state.request.project_id, key))
            verified[key] = (recalled_id, discovery.id)
            state.preflight_discoveries[key] = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
        return verified

    def _initial_candidates(self, run_id: str, state: _RunState) -> list[Candidate]:
        suffix = run_id.removeprefix("run-")
        ids = {team: f"candidate-{team}-{suffix}" for team in state.request.team_ids}
        base_scope = self._scope(state.request, f"git:{state.base_sha}")
        result = []
        for team_id in state.request.team_ids:
            assumptions = []
            if team_id in {"team-infra", "team-performance"} and ATOMIC_KEY not in state.preflight:
                assumptions = [
                    Assumption(
                        id=f"assumption-{team_id}-{suffix}",
                        key="kv.batch_write.atomic",
                        operator="eq",
                        expected_value=True,
                        applicability=base_scope,
                    )
                ]
            edges = []
            if team_id == "team-security" and "team-infra" in ids:
                edges = [
                    DependencyEdge(
                        id=f"edge-security-infra-{suffix}",
                        consumer_candidate_id=ids[team_id],
                        producer=ResourceRef(kind=ResourceKind.CANDIDATE, id=ids["team-infra"]),
                        kind=DependencyKind.REQUIRES,
                    )
                ]
            result.append(
                Candidate(
                    id=ids[team_id],
                    run_id=run_id,
                    team_id=team_id,
                    goal_version=1,
                    snapshot_id=f"git:{state.base_sha}",
                    status=CandidateStatus.EXPLORING,
                    assumptions=assumptions,
                    dependency_edges=edges,
                )
            )
        return result

    async def _run_candidate(
        self,
        run_id: str,
        candidate_id: str,
        *,
        revised_constraints: list[str] | None = None,
        prior_candidate_id: str | None = None,
        discovery_ids: list[str] | None = None,
    ) -> None:
        async with self._semaphore:
            state = self._runs[run_id]
            candidate = state.candidates[candidate_id]
            predicate_keys = {assumption.key for assumption in candidate.assumptions} or set(self.predicates)
            query = MemoryQuery(
                text=f"{state.request.objective} {candidate.team_id}",
                tenant_id=state.request.tenant_id,
                project_id=state.request.project_id,
                component_refs=self._component_refs(predicate_keys),
            )
            recall = await self.memory.recall(query)
            await self._emit(
                run_id,
                "memory.recalled",
                MemoryRecalledPayload(
                    query_ref=f"query:{candidate.id}",
                    discovery_ids=[item.discovery_id for item in recall.items if item.discovery_id],
                    applicability=ApplicabilityDecision.APPLICABLE if recall.items else ApplicabilityDecision.UNKNOWN,
                    latency_ms=recall.latency_ms,
                ),
                actor=ActorRef(kind=ActorKind.SYSTEM, id="memory"),
            )
            workspace = await self.workspace_manager.create(
                WorkspaceRequest(
                    candidate_id=candidate.id,
                    repo_root=state.repo_root,
                    base_ref=candidate.snapshot_id.removeprefix("git:"),
                )
            )
            state.workspaces[candidate.id] = workspace
            agent_id = f"agent-{candidate.id}"
            model, team_task, assumption_clause = TEAM_PROFILES.get(candidate.team_id, (DEFAULT_MODEL, "", ""))
            preflight = state.preflight.get(ATOMIC_KEY) if candidate.team_id in TEAM_PROFILES else None
            if self.mode == "frontier":
                preflight = None
                if prior_candidate_id:
                    model, team_task = FAST_MODEL, self._replan_task(discovery_ids or [], state)
                else:
                    team_task = self.workload.objectives.get(candidate.team_id, "")
                    name, approach = state.strategies.get(candidate.id, (None, None))
                    if name:
                        team_task = f"{team_task}\n\nYOUR STRATEGY ({name}): {approach}"
            elif prior_candidate_id:
                model, team_task = FAST_MODEL, REPLAN_TASK
            elif preflight and candidate.team_id in {"team-infra", "team-performance"}:
                team_task = PREFLIGHT_TASK + team_task
                revised_constraints = [
                    f"Do not assume {ATOMIC_KEY} = true (memory {preflight[0]}, re-verified as {preflight[1]})."
                ]
                discovery_ids = [preflight[1]]
            elif self.mode != "frontier":
                team_task = team_task + assumption_clause
            objective = state.request.objective
            if team_task:
                objective = f"{objective}\n\nYOUR TEAM TASK ({candidate.team_id}): {team_task}"
            constraints = revised_constraints or []
            context = compile_context(
                objective=objective,
                revised_constraints=constraints,
                memory_bundle=recall.items,
            )
            request = AgentRunRequest(
                agent_id=agent_id,
                run_id=run_id,
                team_id=candidate.team_id,
                candidate_id=candidate.id,
                objective=context,
                workspace_path=workspace.path,
                memory_bundle=recall.items,
                revised_constraints=constraints,
                budget=state.request.budget,
                model=model,
            )
            handle = await self.agent_provider.start(request)
            state.handles[agent_id] = handle
            state.candidate_agents[candidate.id] = agent_id
            state.candidates[candidate.id] = candidate.model_copy(update={"agent_id": agent_id})
            await self._emit(
                run_id,
                "agent.started",
                AgentStartedPayload(
                    agent_id=agent_id,
                    candidate_id=candidate.id,
                    provider=self.agent_provider.name,
                    model=request.model,
                ),
                actor=ActorRef(kind=ActorKind.AGENT, id=agent_id),
            )
            if self.mode == "frontier":
                current = state.candidates[candidate.id]
                state.candidates[candidate.id] = current.model_copy(update={"status": CandidateStatus.EXPLORING})
                await self._emit_status(run_id, candidate.id, current.status, CandidateStatus.EXPLORING, "agent started")
            if not prior_candidate_id and discovery_ids and self.mode != "frontier":
                await self._emit(
                    run_id,
                    "knowledge.transferred",
                    KnowledgeTransferredPayload(
                        discovery_id=discovery_ids[0],
                        source_candidate_id=f"preflight-{run_id}",
                        source_team_id="memory",
                        destination_agent_id=agent_id,
                        destination_candidate_id=candidate.id,
                        delivery_mode="live_context",
                        applicability=ApplicabilityDecision.APPLICABLE,
                    ),
                    actor=ActorRef(kind=ActorKind.SYSTEM, id="scheduler"),
                )
            if prior_candidate_id:
                await self._emit(
                    run_id,
                    "agent.replanned",
                    AgentReplannedPayload(
                        agent_id=agent_id,
                        prior_candidate_id=prior_candidate_id,
                        new_candidate_id=candidate.id,
                        triggering_discovery_ids=discovery_ids or [],
                        revised_constraints=constraints,
                    ),
                    actor=ActorRef(kind=ActorKind.AGENT, id=agent_id),
                )
            output_index = 0
            async for item in self.agent_provider.stream(handle):
                output_index += 1
                await self._emit(
                    run_id,
                    "agent.output",
                    AgentOutputPayload(
                        agent_id=agent_id,
                        candidate_id=candidate.id,
                        output_ref=f"stream:{agent_id}:{output_index}",
                        redacted_preview=item.preview[:240],
                    ),
                    actor=ActorRef(kind=ActorKind.AGENT, id=agent_id),
                )
            result = await self.agent_provider.wait(handle)
            state.handles.pop(agent_id, None)
            candidate = state.candidates[candidate.id]
            if result.exit_status == "stopped" or candidate.status == CandidateStatus.PAUSED:
                return
            snapshot = await self.workspace_manager.snapshot(workspace.id)
            old_status = candidate.status
            candidate = candidate.model_copy(
                update={"snapshot_id": snapshot.id, "status": CandidateStatus.EVALUATING, "usage": result.usage}
            )
            state.candidates[candidate.id] = candidate
            await self._emit_status(run_id, candidate.id, old_status, CandidateStatus.EVALUATING, "agent completed")
            evaluation = await self.evaluator.evaluate(candidate, workspace)
            # D-019: a predicate the candidate claimed to repair must hold on its own snapshot.
            contradicted = {d.contradicted_assumption.key for d in evaluation.discoveries if d.contradicted_assumption}
            broken_repairs = sorted(state.repairs.get(candidate.id, set()) & contradicted)
            if broken_repairs:
                evaluation = evaluation.model_copy(update={
                    "outcome": EvaluationOutcome.FAILED,
                    "metrics": {**evaluation.metrics, "repair_claims_failed": float(len(broken_repairs))},
                })
            await self._emit(
                run_id,
                "evaluation.completed",
                EvaluationCompletedPayload(
                    result_id=evaluation.id,
                    candidate_id=candidate.id,
                    outcome=evaluation.outcome,
                    metrics=evaluation.metrics,
                    evidence_ids=[evidence.id for evidence in evaluation.evidence],
                ),
                actor=ActorRef(kind=ActorKind.EVALUATOR, id=evaluation.evaluator_id),
            )
            for discovery in evaluation.discoveries:
                await self._process_discovery(run_id, discovery)
            current = state.candidates[candidate.id]
            if current.status not in {CandidateStatus.PAUSED, CandidateStatus.UNCERTAIN}:
                final_status = CandidateStatus.VALIDATED if evaluation.outcome == EvaluationOutcome.PASSED else CandidateStatus.FAILED
                state.candidates[candidate.id] = current.model_copy(update={"status": final_status})
                reason = "evaluation completed"
                if broken_repairs:
                    reason += f"; claimed repair of {', '.join(broken_repairs)} contradicted on this snapshot (D-019)"
                await self._emit_status(run_id, candidate.id, current.status, final_status, reason)

    async def _process_discovery(self, run_id: str, discovery) -> None:
        predicate = discovery.contradicted_assumption
        if predicate is None:
            return
        key = (discovery.applicability.tenant_id, discovery.applicability.project_id, predicate.key)
        frontier = self.mode == "frontier"
        async with self._discovery_lock:
            state = self._runs[run_id]
            # Reactive: one verification per predicate per process. Frontier: once per run (so a
            # second run in the same server still prunes), persisted to memory once per process.
            seen = predicate.key in state.applied_keys if frontier else key in self._verified_predicates
            if seen or not await self.evaluator.verify_constraint(discovery):
                return
            already_persisted = key in self._verified_predicates
            await self._emit(
                run_id,
                "discovery.learned",
                DiscoveryLearnedPayload(discovery=discovery),
                actor=ActorRef(kind=ActorKind.EVALUATOR, id="deterministic-verifier"),
            )
            receipt = None
            if not already_persisted:
                receipt = await self.memory.persist_discovery(
                    discovery, state.request.tenant_id, state.request.project_id
                )
            # Cognee Cloud acknowledges writes as "queued" (accepted, indexing ~15s);
            # that is a real persisted write, so it is reported. "failed" is not.
            if receipt is not None and receipt.status in {"persisted", "queued"} and receipt.record_ref:
                await self._emit(
                    run_id,
                    "memory.persisted",
                    MemoryPersistedPayload(
                        discovery_id=discovery.id,
                        memory_record_ref=receipt.record_ref,
                        source_ids=receipt.source_ids,
                    ),
                    actor=ActorRef(kind=ActorKind.SYSTEM, id="memory"),
                )
            verified = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
            await self._emit(
                run_id,
                "discovery.status_changed",
                DiscoveryStatusChangedPayload(
                    discovery_id=discovery.id,
                    old_status=DiscoveryStatus.PROPOSED,
                    new_status=DiscoveryStatus.VERIFIED,
                    evidence_ids=[evidence.id for evidence in discovery.evidence],
                ),
                actor=ActorRef(kind=ActorKind.EVALUATOR, id="deterministic-verifier"),
            )
            await self._emit(
                run_id,
                "constraint.verified",
                ConstraintVerifiedPayload(
                    discovery_id=discovery.id,
                    evidence_ids=[evidence.id for evidence in discovery.evidence],
                    verifier_id="deterministic-verifier",
                ),
                actor=ActorRef(kind=ActorKind.EVALUATOR, id="deterministic-verifier"),
            )
            impact = await self._analyze_and_prune(run_id, verified)
            self._verified_predicates.add(key)
            state.applied_keys.add(predicate.key)
            for candidate_id in impact.direct_candidate_ids:
                agent_id = state.candidate_agents.get(candidate_id)
                handle = state.handles.get(agent_id or "")
                if handle is not None:
                    await self._pause_and_replan(run_id, candidate_id, agent_id, handle, verified)
            for candidate_id in impact.downstream_candidate_ids:
                candidate = state.candidates[candidate_id]
                if candidate.status in {CandidateStatus.EXPLORING, CandidateStatus.EVALUATING}:
                    state.candidates[candidate_id] = candidate.model_copy(update={"status": CandidateStatus.UNCERTAIN})
                    await self._emit_status(
                        run_id, candidate_id, candidate.status, CandidateStatus.UNCERTAIN, "downstream reassessment required"
                    )

    async def _pause_and_replan(self, run_id: str, candidate_id: str, agent_id: str, handle, discovery) -> None:
        state = self._runs[run_id]
        candidate = state.candidates[candidate_id]
        stopped = await self.agent_provider.request_stop(handle, "verified scoped contradiction")
        await self._emit(
            run_id,
            "agent.paused",
            AgentPausedPayload(
                agent_id=agent_id,
                candidate_id=candidate_id,
                reason="verified scoped contradiction",
                safe_boundary=stopped.graceful,
            ),
            actor=ActorRef(kind=ActorKind.SYSTEM, id="scheduler"),
        )
        state.candidates[candidate_id] = candidate.model_copy(update={"status": CandidateStatus.PAUSED})
        await self._emit_status(run_id, candidate_id, candidate.status, CandidateStatus.PAUSED, "verified scoped contradiction")
        snapshot = await self.workspace_manager.snapshot(state.workspaces[candidate_id].id)
        child_id = f"{candidate_id}-replan-{uuid4().hex[:6]}"
        if self.mode == "frontier":
            await self._enqueue_replan(run_id, candidate, child_id, snapshot.id, discovery)
            return
        child = Candidate(
            id=child_id,
            run_id=run_id,
            team_id=candidate.team_id,
            goal_version=candidate.goal_version,
            parent_ids=[candidate.id],
            snapshot_id=snapshot.id,
            status=CandidateStatus.EXPLORING,
        )
        state.candidates[child.id] = child
        await self._emit_candidate_created(run_id, child)
        constraints = ["Do not assume kv.batch_write.atomic = true; repair or avoid it."]
        self._schedule(
            run_id,
            self._run_candidate(
                run_id,
                child.id,
                revised_constraints=constraints,
                prior_candidate_id=candidate.id,
                discovery_ids=[discovery.id],
            ),
        )

    # ---------------------------------------------------------------- frontier mode

    async def _bootstrap_frontier(self, run_id: str) -> None:
        """Propose -> queue -> pre-flight prune -> lease a bounded number. See NEXT_PHASE.md B+C."""
        state = self._runs[run_id]
        await self._ingest_sources_once(state.request)
        state.scripted = self.proposals is not None
        teams = list(state.request.team_ids)
        if state.scripted:
            outputs = {team: ({"strategies": self.proposals.get(team)}, f"{SCRIPTED_LABEL}") for team in teams}
        else:
            results = await asyncio.gather(*(self._propose_team(run_id, state, team) for team in teams))
            outputs = dict(zip(teams, results))

        suffix = run_id.removeprefix("run-")
        per_team: dict[str, list[tuple[Candidate, str | None, list[str], str]]] = {}
        for team in teams:
            output, source = outputs[team]
            strategies, problem = parse_strategies(output)
            entries = []
            if not strategies:
                candidate = Candidate(
                    id=f"candidate-{team}-{suffix}", run_id=run_id, team_id=team, goal_version=1,
                    snapshot_id=f"git:{state.base_sha}", status=CandidateStatus.PROPOSED,
                )
                reason = f"queued: no valid proposal from {team} ({problem}; {source}); one candidate with no declared assumptions"
                entries.append((candidate, None, [], reason))
            for index, strategy in enumerate(strategies, start=1):
                cid = f"candidate-{team}-{suffix}-s{index}"
                assumptions, hypotheses = [], list(strategy["hypotheses"])
                for key in strategy["relies_on"]:
                    if key in self.predicates:
                        assumptions.append(Assumption(
                            id=f"assumption-{cid}-{key}", key=key, operator="eq", expected_value=True,
                            applicability=self._scope(
                                state.request, f"git:{state.base_sha}", self.predicates[key]["component"]
                            ),
                        ))
                    else:
                        hypotheses.append(f"unregistered claim (hypothesis only, never prunes): {key}")
                for key in strategy["repairs"]:
                    # A repaired predicate is the strategy's own claim, not something it relies on:
                    # it never prunes or pauses the candidate (run-c01aaddcdae7, single-lock-batch-fix).
                    if key in self.predicates:
                        state.repairs.setdefault(cid, set()).add(key)
                        hypotheses.append(f"repairs {key} (claimed; checked on this candidate's snapshot; never prunes)")
                    else:
                        hypotheses.append(f"repairs {key} (unregistered key, hypothesis only, never prunes)")
                candidate = Candidate(
                    id=cid, run_id=run_id, team_id=team, goal_version=1, snapshot_id=f"git:{state.base_sha}",
                    status=CandidateStatus.PROPOSED, assumptions=assumptions,
                    behavior_descriptors=[BehaviorDescriptor(name="strategy", schema_version=1, value=strategy["name"])],
                )
                state.strategies[cid] = (strategy["name"], strategy["approach"])
                declared = [a.key for a in assumptions] or ["none"]
                reason = (
                    f"queued: strategy {strategy['name']} ({source}); relies_on {', '.join(declared)}; "
                    f"{len(hypotheses)} hypotheses; {FRONTIER_POLICY}"
                )
                entries.append((candidate, strategy["name"], hypotheses, reason))
            per_team[team] = entries

        # Round-robin by team, in each team's proposal order (disclosed, deliberately simple).
        ordered = []
        for index in range(max((len(v) for v in per_team.values()), default=0)):
            ordered.extend(per_team[team][index] for team in teams if index < len(per_team[team]))
        for candidate, strategy, hypotheses, reason in ordered:
            state.candidates[candidate.id] = candidate
            await self._emit_candidate_created(run_id, candidate, strategy=strategy, hypotheses=hypotheses)
            state.candidates[candidate.id] = candidate.model_copy(update={"status": CandidateStatus.QUEUED})
            await self._emit_status(run_id, candidate.id, CandidateStatus.PROPOSED, CandidateStatus.QUEUED, reason)
            state.queue.append(candidate.id)
            state.initial_candidate_ids.append(candidate.id)

        # Pre-flight: recalled discoveries for registered predicates are re-verified on the base
        # snapshot; a reproduced contradiction prunes queued candidates that rely on it.
        await self._preflight_from_memory(run_id, state, keys=set(self.predicates))
        for key, discovery in state.preflight_discoveries.items():
            state.applied_keys.add(key)
            await self._analyze_and_prune(run_id, discovery)
        self._dispatch(run_id)

    async def _propose_team(self, run_id: str, state: _RunState, team: str) -> tuple[object, str]:
        """One cheap, read-only proposal agent per team at the base snapshot. Never edits code."""
        proposal_id = f"propose-{team}-{run_id.removeprefix('run-')}"
        registry = "\n".join(f"- `{key}`: {spec['description']}" for key, spec in self.predicates.items())
        context_sections = []
        for filename in self.workload.proposal_context_files:
            source_path = state.repo_root / filename
            source = source_path.read_text()[:6000] if source_path.is_file() else "(not found)"
            context_sections.append(f"```\n# {filename}\n{source}\n```")
        source_context = "\n\n".join(context_sections) or "(no proposal context files)"
        objective = (
            f"{state.request.objective}\n\nYOUR TEAM OBJECTIVE ({team}): {self.workload.objectives.get(team, '')}\n\n"
            "Do not edit code. Propose 2-3 genuinely different strategies for this objective. For each, "
            "declare which of these checkable predicates the strategy relies on unchanged, and which it repairs "
            "(the runtime may check them):\n"
            f"{registry or '(no registered predicates)'}\n\n"
            "The workload context is below, so you do not need to explore the repository. Write the result file "
            f"as your first or second action.\n\n{source_context}"
        )
        agent_id = f"agent-{proposal_id}"
        state.proposal_agents += 1
        workspace = None
        try:
            workspace = await self.workspace_manager.create(
                WorkspaceRequest(candidate_id=proposal_id, repo_root=state.repo_root, base_ref=state.base_sha)
            )
            request = AgentRunRequest(
                agent_id=agent_id, run_id=run_id, team_id=team, candidate_id=proposal_id, objective=objective,
                workspace_path=workspace.path, budget=PROPOSAL_BUDGET, model=FAST_MODEL,
                allowed_tools=PROPOSAL_TOOLS, result_instructions=PROPOSAL_RESULT,
            )
            handle = await self.agent_provider.start(request)
            async for _ in self.agent_provider.stream(handle):
                pass
            result = await self.agent_provider.wait(handle)
            state.proposal_usage.append(result.usage)
            return result.structured_output, f"proposed by {agent_id} ({FAST_MODEL}, exit {result.exit_status})"
        except Exception as exc:  # a failed proposal degrades to one assumption-free candidate
            return None, f"proposal agent {agent_id} failed: {type(exc).__name__}"
        finally:
            if workspace is not None:
                try:
                    await self.workspace_manager.dispose(workspace.id)
                except Exception:
                    pass

    def _dispatch(self, run_id: str) -> None:
        state = self._runs[run_id]
        while state.running < self.max_concurrency and state.queue:
            candidate_id = state.queue.popleft()
            if state.candidates[candidate_id].status != CandidateStatus.QUEUED:
                continue  # pruned while queued
            state.running += 1
            self._schedule(run_id, self._lease_and_run(run_id, candidate_id))

    async def _lease_and_run(self, run_id: str, candidate_id: str) -> None:
        state = self._runs[run_id]
        try:
            candidate = state.candidates[candidate_id]
            if candidate.status != CandidateStatus.QUEUED:
                return
            agent_id = f"agent-{candidate_id}"
            ttl = state.request.budget.wall_clock_seconds or 900
            await self._emit(
                run_id,
                "agent.leased",
                AgentLeasedPayload(
                    agent_id=agent_id, candidate_id=candidate_id, lease_id=f"lease-{candidate_id}",
                    expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
                ),
                actor=ActorRef(kind=ActorKind.SYSTEM, id="scheduler"),
            )
            state.candidates[candidate_id] = candidate.model_copy(update={"status": CandidateStatus.LEASED})
            await self._emit_status(run_id, candidate_id, CandidateStatus.QUEUED, CandidateStatus.LEASED, FRONTIER_POLICY)
            await self._run_candidate(run_id, candidate_id, **state.replan_args.pop(candidate_id, {}))
        finally:
            state.running -= 1
            self._dispatch(run_id)

    async def _analyze_and_prune(self, run_id: str, verified):
        state = self._runs[run_id]
        impact = analyze_impact(list(state.candidates.values()), verified)
        queued = [cid for cid in impact.direct_candidate_ids if state.candidates[cid].status == CandidateStatus.QUEUED]
        actions = {
            cid: "prune_before_start" if cid in queued and self.mode == "frontier" else "pause_and_replan"
            for cid in impact.direct_candidate_ids
        }
        actions.update({cid: "reassess" for cid in impact.downstream_candidate_ids})
        await self._emit(
            run_id,
            "impact.analyzed",
            ImpactAnalyzedPayload(
                discovery_id=verified.id,
                direct_candidate_ids=impact.direct_candidate_ids,
                downstream_candidate_ids=impact.downstream_candidate_ids,
                dependency_paths=impact.dependency_paths,
                proposed_actions=actions,
            ),
            actor=ActorRef(kind=ActorKind.SYSTEM, id="scheduler"),
        )
        if self.mode == "frontier" and queued:
            key = verified.contradicted_assumption.key
            reason = f"declared assumption {key} contradicted by verified discovery {verified.id}; pruned before start"
            await self._emit(
                run_id,
                "frontier.pruned",
                FrontierPrunedPayload(candidate_ids=queued, discovery_id=verified.id, reason=reason),
                actor=ActorRef(kind=ActorKind.SYSTEM, id="scheduler"),
            )
            for cid in queued:
                state.candidates[cid] = state.candidates[cid].model_copy(update={"status": CandidateStatus.PRUNED})
                await self._emit_status(run_id, cid, CandidateStatus.QUEUED, CandidateStatus.PRUNED, reason)
                state.pruned_before_start.add(cid)
        return impact

    async def _enqueue_replan(self, run_id: str, parent: Candidate, child_id: str, snapshot_id: str, discovery) -> None:
        """Backjump: the child keeps the parent's other declared assumptions and enters the frontier head."""
        state = self._runs[run_id]
        key = discovery.contradicted_assumption.key
        child = Candidate(
            id=child_id, run_id=run_id, team_id=parent.team_id, goal_version=parent.goal_version,
            parent_ids=[parent.id], snapshot_id=snapshot_id, status=CandidateStatus.QUEUED,
            assumptions=[a for a in parent.assumptions if a.key != key],
            behavior_descriptors=parent.behavior_descriptors,
        )
        state.candidates[child.id] = child
        name, approach = state.strategies.get(parent.id, (None, None))
        state.strategies[child.id] = (name, approach)
        if parent.id in state.repairs:
            state.repairs[child.id] = set(state.repairs[parent.id])
        await self._emit_candidate_created(run_id, child, strategy=name)
        state.replan_args[child.id] = {
            "revised_constraints": [f"Do not assume {key} = true; repair or avoid it."],
            "prior_candidate_id": parent.id,
            "discovery_ids": [discovery.id],
        }
        state.queue.appendleft(child.id)
        self._dispatch(run_id)

    def _replan_task(self, discovery_ids: list[str], state: _RunState) -> str:
        keys = sorted(state.applied_keys) or ["a declared predicate"]
        described = "; ".join(f"{k} ({self.predicates.get(k, {}).get('description', 'see constraint')})" for k in keys)
        return (
            f"A deterministic probe VERIFIED that this predicate does NOT hold: {described}. Do not rely on it: "
            "repair it or choose an approach that does not depend on it, then continue your team's goal."
        )

    def _component_refs(self, keys: set[str] | None) -> list[ResourceRef]:
        components = sorted({self.predicates[k]["component"] for k in (keys or ()) if k in self.predicates})
        if not components and self.mode != "frontier":
            components = ["kvstore.batch_write"]
        return [ResourceRef(kind=ResourceKind.COMPONENT, id=c) for c in components]

    def _summary(self, state: _RunState) -> str:
        if self.mode != "frontier":
            return "vertical slice completed"
        source = SCRIPTED_LABEL if state.scripted else "agent proposals, live execution"
        total = len(state.initial_candidate_ids)
        pruned = len(state.pruned_before_start & set(state.initial_candidate_ids))
        return (
            f"frontier run ({source}): {pruned} of {total} candidates pruned before start; {FRONTIER_POLICY}; "
            f"{self._proposal_usage_summary(state)}"
        )

    @staticmethod
    def _proposal_usage_summary(state: _RunState) -> str:
        """Proposal agents have no candidate node, so their usage is reported here (not in agent events)."""
        if state.scripted:
            return "proposal agents: none (scripted proposals)"
        used = state.proposal_usage
        tokens_in = sum(u.input_tokens for u in used)
        tokens_out = sum(u.output_tokens for u in used)
        cost = sum(u.monetary_cost_usd for u in used)
        return (
            f"proposal agents: {len(used)} of {state.proposal_agents} reported usage, "
            f"{tokens_in} input / {tokens_out} output tokens, ${cost:.2f} CLI-reported API-price estimate"
        )

    async def _ingest_sources_once(self, request: StartRunRequest) -> None:
        # These historical fixtures describe the original kvstore demo. Other workloads must not
        # receive that domain-specific context through recall.
        if self.workload.name != "kvstore":
            return
        async with self._source_lock:
            if self._sources_ingested:
                return
            fixtures = Path(__file__).parents[2] / "fixtures"
            for source_id, filename, kind in (
                ("architecture-contract", "architecture_contract.md", "architecture_contract"),
                ("historical-failure", "historical_failure.md", "incident"),
            ):
                path = fixtures / filename
                await self.memory.ingest_source(
                    MemorySource(
                        id=source_id,
                        kind=kind,
                        title=filename.removesuffix(".md").replace("_", " ").title(),
                        content=path.read_text(),
                        tenant_id=request.tenant_id,
                        project_id=request.project_id,
                    )
                )
            self._sources_ingested = True

    def _scope(
        self, request: StartRunRequest, snapshot_id: str, component: str | None = None
    ) -> ApplicabilityScope:
        if component is None:
            component = next(
                (spec["component"] for spec in self.predicates.values()),
                self.workload.name,
            )
        return ApplicabilityScope(
            tenant_id=request.tenant_id,
            project_id=request.project_id,
            repository_id=getattr(self.evaluator, "repository_id", "kvstore-seed"),
            goal_version=1,
            snapshot_id=snapshot_id,
            environment_fingerprint=getattr(self.evaluator, "environment_fingerprint", None),
            evaluator_version=str(getattr(self.evaluator, "evaluator_version", "1")),
            component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id=component)],
        )

    def _schedule(self, run_id: str, coroutine) -> None:
        state = self._runs[run_id]

        async def runner() -> None:
            try:
                await coroutine
            except Exception as exc:
                state.errors.append(f"{type(exc).__name__}: {exc}")
            finally:
                state.tasks.discard(asyncio.current_task())
                await asyncio.sleep(0)
                if not state.tasks:
                    await self._complete_run(run_id)

        task = asyncio.create_task(runner(), name=f"orchestrator:{run_id}")
        state.tasks.add(task)

    async def _complete_run(self, run_id: str) -> None:
        state = self._runs[run_id]
        if state.completed:
            return
        state.completed = True
        status = RunStatus.FAILED if state.errors else RunStatus.COMPLETED
        accepted = next(
            (candidate.id for candidate in state.candidates.values() if candidate.status == CandidateStatus.VALIDATED),
            None,
        )
        await self._emit(
            run_id,
            "run.completed",
            RunCompletedPayload(
                status=status,
                accepted_candidate_id=accepted,
                summary="; ".join(state.errors) if state.errors else self._summary(state),
            ),
            actor=ActorRef(kind=ActorKind.SYSTEM, id="orchestrator"),
        )
        state.done.set()

    async def _emit_candidate_created(
        self,
        run_id: str,
        candidate: Candidate,
        *,
        status: CandidateStatus | None = None,
        strategy: str | None = None,
        hypotheses: list[str] | None = None,
    ) -> None:
        await self._emit(
            run_id,
            "candidate.created",
            CandidateCreatedPayload(
                candidate_id=candidate.id,
                team_id=candidate.team_id,
                parent_ids=candidate.parent_ids,
                snapshot_id=candidate.snapshot_id,
                status=status or candidate.status,
                strategy=strategy,
                assumption_keys=[assumption.key for assumption in candidate.assumptions],
                hypotheses=hypotheses or [],
            ),
            actor=ActorRef(kind=ActorKind.SYSTEM, id="scheduler"),
        )

    async def _emit_status(self, run_id, candidate_id, old_status, new_status, reason) -> None:
        await self._emit(
            run_id,
            "candidate.status_changed",
            CandidateStatusChangedPayload(
                candidate_id=candidate_id,
                old_status=old_status,
                new_status=new_status,
                reason=reason,
            ),
            actor=ActorRef(kind=ActorKind.SYSTEM, id="scheduler"),
        )

    async def _emit(self, run_id: str, event_type: str, payload, *, actor: ActorRef) -> None:
        state = self._runs[run_id]
        self._event_counter += 1
        await self.event_store.append(
            EventDraft(
                tenant_id=state.request.tenant_id,
                project_id=state.request.project_id,
                run_id=run_id,
                actor=actor,
                type=event_type,
                payload=payload,
                synthetic=False,
            ),
            idempotency_key=f"{run_id}:{self._event_counter}:{event_type}",
        )

    def _seed_repository(self, run_id: str) -> tuple[Path, str]:
        root = self.artifacts_root / run_id / "seed"
        self.workload.seed(root)
        commands = (
            ["git", "init", "-q", "-b", "main"],
            ["git", "add", "-A"],
            ["git", "-c", "user.name=swarm", "-c", "user.email=swarm@local", "commit", "-q", "-m", "seed workload"],
        )
        for command in commands:
            subprocess.run(command, cwd=root, check=True, capture_output=True, text=True)
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
        ).stdout.strip()
        return root, sha


def normalize_predicates(raw: Mapping) -> dict[str, dict]:
    """Accept ``{"predicates": [{key, description, component}]}`` or ``{key: {description, component}}``."""
    items = raw.get("predicates") if isinstance(raw.get("predicates"), list) else None
    if items is not None:
        return {
            item["key"]: {"description": item["description"], "component": item["component"]}
            for item in items
        }
    return {key: {"description": spec["description"], "component": spec["component"]} for key, spec in raw.items()}


def load_predicates(path: Path) -> dict[str, dict]:
    return normalize_predicates(json.loads(Path(path).read_text()))


def load_proposals(path: Path) -> dict[str, object]:
    """Scripted proposals file: ``{team: [strategy, ...]}``; keys starting with ``_`` are notes."""
    data = json.loads(Path(path).read_text())
    return {team: items for team, items in data.items() if not team.startswith("_")}


def parse_strategies(output: object) -> tuple[list[dict], str | None]:
    """Validate a proposal agent's JSON. Returns (strategies, problem)."""
    if not isinstance(output, dict) or not isinstance(output.get("strategies"), list):
        return [], "missing or invalid strategies JSON"
    strategies, names = [], set()
    for item in output["strategies"]:
        if not isinstance(item, dict):
            continue
        name = re.sub(r"[^A-Za-z0-9 _.:-]", "", str(item.get("name") or "")).strip()[:60]
        approach = str(item.get("approach") or "").strip()[:1000]
        if not name or not approach or name in names:
            continue
        relies_on = item.get("relies_on") if isinstance(item.get("relies_on"), list) else []
        hypotheses = item.get("hypotheses") if isinstance(item.get("hypotheses"), list) else []
        repairs_raw = item.get("repairs") if isinstance(item.get("repairs"), list) else []
        repairs = list(dict.fromkeys(str(k) for k in repairs_raw if isinstance(k, str)))
        names.add(name)
        strategies.append({
            "name": name,
            "approach": approach,
            # A key the strategy repairs is not one it relies on unchanged; repair wins (never prune on doubt).
            "relies_on": [k for k in dict.fromkeys(str(k) for k in relies_on if isinstance(k, str)) if k not in repairs],
            "repairs": repairs,
            "hypotheses": [str(h)[:300] for h in hypotheses if isinstance(h, str)],
        })
        if len(strategies) == MAX_STRATEGIES:
            break
    return strategies, None if strategies else "no usable strategies"
