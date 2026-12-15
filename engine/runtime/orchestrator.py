"""Event-driven run controller for the hackathon vertical slice."""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from engine.models import (
    ActorKind,
    ActorRef,
    AgentOutputPayload,
    AgentPausedPayload,
    AgentReplannedPayload,
    AgentStartedPayload,
    ApplicabilityDecision,
    ApplicabilityScope,
    Assumption,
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
    ImpactAnalyzedPayload,
    KnowledgeTransferredPayload,
    MemoryPersistedPayload,
    MemoryRecalledPayload,
    ResourceKind,
    ResourceRef,
    RunCompletedPayload,
    RunStatus,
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
    ) -> None:
        self.event_store = event_store
        self.workspace_manager = workspace_manager
        self.memory = memory
        self.agent_provider = agent_provider
        self.evaluator = evaluator
        self.artifacts_root = Path(artifacts_root)
        self.workload_source = workload_source or Path(__file__).parents[2] / "workloads" / "kvstore"
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._runs: dict[str, _RunState] = {}
        self._event_counter = 0
        self._sources_ingested = False
        self._source_lock = asyncio.Lock()
        self._discovery_lock = asyncio.Lock()
        self._verified_predicates: set[tuple[str, str, str]] = set()

    async def start_run(self, request: StartRunRequest) -> str:
        if request.workload != "kvstore":
            raise ValueError(f"unsupported workload: {request.workload}")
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
        state = self._runs[run_id]
        await self._ingest_sources_once(state.request)
        state.preflight = await self._preflight_from_memory(run_id, state)
        candidates = self._initial_candidates(run_id, state)
        for candidate in candidates:
            state.candidates[candidate.id] = candidate
            await self._emit_candidate_created(run_id, candidate)
        for candidate in candidates:
            self._schedule(run_id, self._run_candidate(run_id, candidate.id))

    async def _preflight_from_memory(self, run_id: str, state: _RunState) -> dict[str, tuple[str, str]]:
        """Recalled memory only PROPOSES. A recalled negative discovery whose assumption a team
        template declares is re-checked by the deterministic evaluator on this run's untouched
        base snapshot; only a reproduced contradiction changes the initial plan."""
        recall = await self.memory.recall(
            MemoryQuery(
                text=f"{state.request.objective} verified constraints",
                tenant_id=state.request.tenant_id,
                project_id=state.request.project_id,
                component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id="kvstore.batch_write")],
            )
        )
        proposed: dict[str, str] = {}
        for item in recall.items:
            match = re.search(r"^assumption_key: (\S+)$", item.text, re.MULTILINE)
            if item.discovery_id and match and match.group(1) == ATOMIC_KEY:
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
            query = MemoryQuery(
                text=f"{state.request.objective} {candidate.team_id}",
                tenant_id=state.request.tenant_id,
                project_id=state.request.project_id,
                component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id="kvstore.batch_write")],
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
            if prior_candidate_id:
                model, team_task = FAST_MODEL, REPLAN_TASK
            elif preflight and candidate.team_id in {"team-infra", "team-performance"}:
                team_task = PREFLIGHT_TASK + team_task
                revised_constraints = [
                    f"Do not assume {ATOMIC_KEY} = true (memory {preflight[0]}, re-verified as {preflight[1]})."
                ]
                discovery_ids = [preflight[1]]
            else:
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
            if not prior_candidate_id and discovery_ids:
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
                await self._emit_status(run_id, candidate.id, current.status, final_status, "evaluation completed")

    async def _process_discovery(self, run_id: str, discovery) -> None:
        predicate = discovery.contradicted_assumption
        if predicate is None:
            return
        key = (discovery.applicability.tenant_id, discovery.applicability.project_id, predicate.key)
        async with self._discovery_lock:
            if key in self._verified_predicates or not await self.evaluator.verify_constraint(discovery):
                return
            await self._emit(
                run_id,
                "discovery.learned",
                DiscoveryLearnedPayload(discovery=discovery),
                actor=ActorRef(kind=ActorKind.EVALUATOR, id="deterministic-verifier"),
            )
            state = self._runs[run_id]
            receipt = await self.memory.persist_discovery(
                discovery, state.request.tenant_id, state.request.project_id
            )
            # Cognee Cloud acknowledges writes as "queued" (accepted, indexing ~15s);
            # that is a real persisted write, so it is reported. "failed" is not.
            if receipt.status in {"persisted", "queued"} and receipt.record_ref:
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
            impact = analyze_impact(list(state.candidates.values()), verified)
            actions = {candidate_id: "pause_and_replan" for candidate_id in impact.direct_candidate_ids}
            actions.update({candidate_id: "reassess" for candidate_id in impact.downstream_candidate_ids})
            await self._emit(
                run_id,
                "impact.analyzed",
                ImpactAnalyzedPayload(
                    discovery_id=discovery.id,
                    direct_candidate_ids=impact.direct_candidate_ids,
                    downstream_candidate_ids=impact.downstream_candidate_ids,
                    dependency_paths=impact.dependency_paths,
                    proposed_actions=actions,
                ),
                actor=ActorRef(kind=ActorKind.SYSTEM, id="scheduler"),
            )
            self._verified_predicates.add(key)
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

    async def _ingest_sources_once(self, request: StartRunRequest) -> None:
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

    def _scope(self, request: StartRunRequest, snapshot_id: str) -> ApplicabilityScope:
        return ApplicabilityScope(
            tenant_id=request.tenant_id,
            project_id=request.project_id,
            repository_id=getattr(self.evaluator, "repository_id", "kvstore-seed"),
            goal_version=1,
            snapshot_id=snapshot_id,
            environment_fingerprint=getattr(self.evaluator, "environment_fingerprint", None),
            evaluator_version=str(getattr(self.evaluator, "evaluator_version", "1")),
            component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id="kvstore.batch_write")],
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
                summary="vertical slice completed" if not state.errors else "; ".join(state.errors),
            ),
            actor=ActorRef(kind=ActorKind.SYSTEM, id="orchestrator"),
        )
        state.done.set()

    async def _emit_candidate_created(self, run_id: str, candidate: Candidate) -> None:
        await self._emit(
            run_id,
            "candidate.created",
            CandidateCreatedPayload(
                candidate_id=candidate.id,
                team_id=candidate.team_id,
                parent_ids=candidate.parent_ids,
                snapshot_id=candidate.snapshot_id,
                status=candidate.status,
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
        shutil.copytree(self.workload_source, root, ignore=shutil.ignore_patterns(
            "__pycache__", ".pytest_cache", "README.md", "probe.py"  # no answer key for agents
        ))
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
