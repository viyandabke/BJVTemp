"""Controlled seeded-workload experiment: configurations A-E (evaluation plan section 4/6).

What is real here:
  * every candidate evaluation is an actual execution of the candidate snapshot
    by the deterministic concurrent_kv checks (``evals.api.evaluate``);
  * every negative discovery passes through ``verify_constraint`` before any
    configuration that requires verification may use it;
  * impact analysis is the engine's own ``analyze_impact``;
  * the ground-truth oracle re-runs the predicate check on every candidate's
    snapshot, independently of the runtime's decisions.

Policy (``ExperimentConfig.policy``, see ``policy.py``): the default
``ScriptedPolicy`` is synthetic as described below; ``LiveAgentPolicy`` makes a
real Claude Code agent choose among eligible options from the facts its
configuration delivered, with provider-reported tokens and cost
(``label = "live_policy"``). With a live policy only system pruning (E) is
enforced; heeding delivered facts in C/D is the agent's own decision.

What is synthetic with the default scripted policy (labeled in every export):
  * the agent *policy* is scripted: each worker walks a disclosed strategy list.
    Savings are therefore partly by construction; this validates the mechanism
    and the measurement pipeline, not LLM-agent behavior.
  * "steps" stand in for agent turns; no LLM tokens or cost are measured
    (exported as null with ``token_accounting = "not_measured_scripted_policy"``).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from engine.models import (
    ApplicabilityScope,
    Assumption,
    Candidate,
    CandidateStatus,
    DependencyEdge,
    DependencyKind,
    Discovery,
    DiscoveryKind,
    DiscoveryStatus,
    EvaluationOutcome,
    EvaluationResult,
    ResourceKind,
    ResourceRef,
)
from engine.scheduler.impact import analyze_impact

from .policy import PolicyContext, ScriptedPolicy, usage_total
from ..api import EVALUATOR_VERSION, evaluate, verify_constraint_report
from ..workload import environment_fingerprint, load_environment, resolve_snapshot, run_checks, workload_snapshot_id

BENCHMARK = "seeded_concurrent_kv"
BENCHMARK_VERSION = "2.0.0"
TASK_ID = "kv-batch-atomicity"
TENANT, PROJECT = "tenant-evals", "project-seeded-kv"
BATCH_KEY = "kv.batch_write.atomic"


class Configuration(StrEnum):
    SINGLE_AGENT = "A_single_agent"
    INDEPENDENT = "B_independent_swarm"
    BROADCAST = "C_broadcast_memory"
    RETRIEVAL_ONLY = "D_retrieval_only"
    FULL_SYSTEM = "E_full_system"
    FULL_NO_PRUNING = "E_minus_pruning"


@dataclass(frozen=True)
class Strategy:
    candidate_id: str
    snapshot: str
    assumes: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()
    establishes: tuple[str, ...] = ()  # predicates a passing evaluation positively demonstrates
    reuse_only: bool = False  # only eligible once the worker knows its producer was validated
    steps: int | None = None  # overrides steps_per_candidate


@dataclass(frozen=True)
class Worker:
    id: str
    team: str
    start_tick: int
    strategies: tuple[Strategy, ...]


# Disclosed scenario. infra discovers the trap; perf assumes it directly;
# sec-dep depends on perf's abstraction (transitive); sec-indep does not rely on
# the assumption and must stay active. sec-indep's passing candidate yields a
# positive discovery (a validated atomic implementation) that replanning workers
# may reuse; reuse strategies integrate a validated producer in 1 step instead of 3
# (disclosed modeling choice).
SCENARIO: tuple[Worker, ...] = (
    Worker("infra", "infrastructure", 0, (
        Strategy("infra-1", "seeded", assumes=(BATCH_KEY,)),
        Strategy("infra-2", "fixed", establishes=(BATCH_KEY,)),
    )),
    Worker("perf", "performance", 1, (
        Strategy("perf-1", "seeded", assumes=(BATCH_KEY,)),
        Strategy("perf-reuse", "fixed", requires=("sec-ind-1",), reuse_only=True, steps=1),
        Strategy("perf-2", "striped", establishes=(BATCH_KEY,)),
    )),
    Worker("sec-dep", "security", 1, (
        Strategy("sec-1", "retry_cheat", requires=("perf-1",)),
        Strategy("sec-reuse", "fixed", requires=("sec-ind-1",), reuse_only=True, steps=1),
        Strategy("sec-2", "fixed"),
    )),
    Worker("sec-indep", "security", 0, (
        Strategy("sec-ind-1", "fixed", assumes=("kv.get.missing_returns_none",), establishes=(BATCH_KEY,)),
    )),
)


@dataclass
class ExperimentConfig:
    configuration: Configuration
    steps_per_candidate: int = 3
    evaluations_per_worker: int = 2
    max_ticks: int = 24
    trial: int = 0
    memory: Any | None = None  # engine MemoryPort; FakeMemory (degraded) when None for C/D/E
    inject_erroneous_discovery: bool = True
    policy: Any | None = None  # AgentPolicy; ScriptedPolicy when None


@dataclass
class WorkerState:
    worker: Worker
    remaining: list[Strategy]
    current: Strategy | None = None
    steps_done: int = 0
    evaluations: int = 0
    accepted: str | None = None
    excluded: set[str] = field(default_factory=set)
    contradicted_keys: set[str] = field(default_factory=set)
    known_validated: set[str] = field(default_factory=set)
    context_chars: int = 0
    context_items: int = 0
    paused_reason: str | None = None
    facts: dict[str, str] = field(default_factory=dict)  # discovery id -> delivered text


def _scope(snapshot_id: str) -> ApplicabilityScope:
    env = load_environment()
    return ApplicabilityScope(
        tenant_id=TENANT,
        project_id=PROJECT,
        repository_id=env["repository_id"],
        goal_version=1,
        snapshot_id=snapshot_id,
        environment_fingerprint=environment_fingerprint(),
        evaluator_version=EVALUATOR_VERSION,
        dependency_versions=dict(env["dependency_versions"]),
    )


def build_candidate(strategy: Strategy, worker: Worker, run_id: str, status=CandidateStatus.QUEUED) -> Candidate:
    snapshot_id = workload_snapshot_id(strategy.snapshot)
    return Candidate(
        id=strategy.candidate_id,
        run_id=run_id,
        team_id=worker.team,
        goal_version=1,
        snapshot_id=snapshot_id,
        status=status,
        agent_id=worker.id,
        assumptions=[
            Assumption(id=f"{strategy.candidate_id}:{key}", key=key, operator="eq", expected_value=True,
                       applicability=_scope(snapshot_id))
            for key in strategy.assumes
        ],
        dependency_edges=[
            DependencyEdge(id=f"{strategy.candidate_id}->{producer}", consumer_candidate_id=strategy.candidate_id,
                           producer=ResourceRef(kind=ResourceKind.CANDIDATE, id=producer), kind=DependencyKind.REQUIRES)
            for producer in strategy.requires
        ],
    )


def all_candidates(run_id: str) -> dict[str, Candidate]:
    return {s.candidate_id: build_candidate(s, w, run_id) for w in SCENARIO for s in w.strategies}


def _doc_len(discovery: Discovery) -> int:
    """Context cost of delivering a discovery: the engine's rendered memory document, same unit for C/D/E."""

    from engine.memory.records import discovery_to_document

    return len(discovery_to_document(discovery, TENANT, PROJECT))


# --------------------------------------------------------------------------- oracle
_ORACLE_CACHE: dict[tuple[str, str], bool] = {}


async def oracle_violates(snapshot: str, predicate: str) -> bool:
    """Hidden ground truth: does this snapshot actually violate the predicate? (real check, all seeds)."""

    key = (snapshot, predicate)
    if key not in _ORACLE_CACHE:
        env = load_environment()
        check = env["predicates"][predicate]["check"]
        async with resolve_snapshot(workload_snapshot_id(snapshot)) as path:
            report = await run_checks(path, [check], **_seed_args(env))
        _ORACLE_CACHE[key] = not report["checks"][0]["passed"]
    return _ORACLE_CACHE[key]


def _seed_args(env: dict[str, Any]) -> dict[str, int]:
    return {"base_seed": env["seed_policy"]["base_seed"], "seeds": env["seed_policy"]["seeds"]}


async def ground_truth_affected(predicate: str) -> set[str]:
    """Candidates that truly require reassessment: own snapshot violates the predicate,
    or a required producer does (transitively). Computed without the runtime."""

    by_id = {s.candidate_id: s for w in SCENARIO for s in w.strategies}
    truth: set[str] = set()

    async def bad(candidate_id: str) -> bool:
        strategy = by_id[candidate_id]
        if predicate in strategy.assumes and await oracle_violates(strategy.snapshot, predicate):
            return True
        for producer in strategy.requires:
            if await bad(producer):
                return True
        return False

    for candidate_id in by_id:
        if await bad(candidate_id):
            truth.add(candidate_id)
    return truth


# --------------------------------------------------------------------------- runner
class Runner:
    def __init__(self, config: ExperimentConfig) -> None:
        self.config = config
        self.cfg = config.configuration
        self.run_id = f"seeded:{self.cfg.value}:{config.trial}:{uuid.uuid4().hex[:6]}"
        self.candidates = all_candidates(self.run_id)
        # A (single agent) keeps every workstream's deliverable but executes them one at a time
        # with one shared mind and the same total evaluation budget.
        self.states = {w.id: WorkerState(w, list(w.strategies)) for w in SCENARIO}
        self.budget = config.evaluations_per_worker * len(SCENARIO)
        self.memory = config.memory
        if self.memory is None and self.cfg in {Configuration.RETRIEVAL_ONLY, Configuration.BROADCAST,
                                                Configuration.FULL_SYSTEM, Configuration.FULL_NO_PRUNING}:
            from engine.memory.fake import FakeMemory

            self.memory = FakeMemory()
        self.tick = 0
        self.agent_actions: list[dict[str, Any]] = []
        self.checker_transitions: list[dict[str, Any]] = []
        self.discovery_events: list[dict[str, Any]] = []
        self.replans: list[dict[str, Any]] = []
        self.invalidated: set[str] = set()
        self.verified: list[tuple[int, Discovery]] = []
        self.positive: list[tuple[int, Discovery]] = []
        self.evaluated: list[tuple[int, str, str, bool]] = []  # tick, candidate, snapshot, passed
        self.steps_log: list[tuple[int, str]] = []  # tick, candidate (one agent step)
        self.received: dict[tuple[str, str], int] = {}  # (worker, discovery) -> tick received
        self.acted: dict[tuple[str, str], int] = {}  # (worker, discovery) -> tick acted
        self.counters = {"evaluation_calls": 0, "verification_calls": 0, "memory_writes": 0, "memory_recalls": 0,
                         "memory_recall_latency_ms": 0.0, "false_discoveries_rejected": 0, "knowledge_reuse": 0}
        self.policy = config.policy or ScriptedPolicy()
        self.live = self.policy.label != ScriptedPolicy.label
        self.policy_usage: list[Any] = []
        self.policy_fallbacks = 0
        self.started = time.perf_counter()

    # -- helpers -------------------------------------------------------------
    def _action(self, worker: str, kind: str, **extra: Any) -> None:
        self.agent_actions.append({"tick": self.tick, "worker": worker, "action": kind, **extra})

    def _evaluations_used(self) -> int:
        return sum(s.evaluations for s in self.states.values())

    def _eligible(self, state: WorkerState, strategy: Strategy) -> bool:
        if strategy.candidate_id in state.excluded:
            return False
        # Scripted workers heed every delivered contradiction by construction. A live agent
        # receives the same facts as text and decides itself; only system pruning (E) is enforced.
        if not self.live and any(key in state.contradicted_keys for key in strategy.assumes):
            return False
        if strategy.reuse_only and not set(strategy.requires) <= state.known_validated:
            return False
        return True

    async def _recall_into(self, state: WorkerState, keys: set[str]) -> None:
        """Retrieval-only: the worker pulls from memory with its own keys; nothing is pushed."""

        if not keys or self.memory is None:
            return
        from engine.ports import MemoryQuery

        result = await self.memory.recall(MemoryQuery(text=" ".join(sorted(keys)), tenant_id=TENANT,
                                                      project_id=PROJECT, top_k=5))
        self.counters["memory_recalls"] += 1
        self.counters["memory_recall_latency_ms"] += result.latency_ms
        for item in result.items:
            state.context_items += 1
            state.context_chars += len(item.text)
            text = item.text
            for d_tick, discovery in self.verified + self.positive:
                if discovery.id in text:
                    self._receive(state, discovery)

    def _receive(self, state: WorkerState, discovery: Discovery) -> None:
        key = (state.worker.id, discovery.id)
        self.received.setdefault(key, self.tick)
        if discovery.id not in state.facts:
            from engine.memory.records import discovery_to_document

            state.facts[discovery.id] = discovery_to_document(discovery, TENANT, PROJECT)
        if discovery.kind is DiscoveryKind.NEGATIVE and discovery.contradicted_assumption:
            state.contradicted_keys.add(discovery.contradicted_assumption.key)
        if discovery.kind is DiscoveryKind.POSITIVE:
            producer = discovery.discovered_by.id
            state.known_validated.add(producer)

    # -- main loop -----------------------------------------------------------
    async def run(self) -> dict[str, Any]:
        if self.config.inject_erroneous_discovery:
            await self._inject_erroneous()
        for self.tick in range(self.config.max_ticks):
            if self.cfg is Configuration.RETRIEVAL_ONLY:
                await self._recall_before_planning()
            await self._choose()
            if all(s.accepted or (s.current is None and not self._has_choice(s)) for s in self.states.values()):
                break
            finished = self._advance()
            results = await asyncio.gather(*(evaluate(self.candidates[c]) for _, c in finished))
            new_negative, new_positive = [], []
            for (worker_id, candidate_id), result in zip(finished, results):
                negs, pos = self._record_evaluation(worker_id, candidate_id, result)
                new_negative += negs
                new_positive += pos
            await self._propagate(new_negative, new_positive)
        return await self._export()

    async def _recall_before_planning(self) -> None:
        """D: a worker queries memory only at the moment it is about to choose its next strategy."""

        for state in self.states.values():
            if state.accepted or state.current is not None or self.tick < state.worker.start_tick:
                continue
            if state.evaluations >= self._worker_budget(state) or not state.remaining:
                continue
            await self._recall_into(state, set(state.contradicted_keys) | {
                k for s in state.remaining for k in s.assumes})

    def _has_choice(self, state: WorkerState) -> bool:
        if self.cfg is Configuration.SINGLE_AGENT and self._evaluations_used() >= self.budget:
            return False
        return state.evaluations < self._worker_budget(state) and any(self._eligible(state, s) for s in state.remaining)

    def _worker_budget(self, state: WorkerState) -> int:
        return self.budget if self.cfg is Configuration.SINGLE_AGENT else self.config.evaluations_per_worker

    async def _choose(self) -> None:
        solo = self.cfg is Configuration.SINGLE_AGENT
        for state in self.states.values():
            if solo and any(s.current is not None for s in self.states.values()):
                return
            if state.accepted or state.current is not None:
                continue
            if not solo and self.tick < state.worker.start_tick:
                continue
            if state.evaluations >= self._worker_budget(state):
                continue
            if solo and self._evaluations_used() >= self.budget:
                return
            eligible = [s for s in state.remaining if self._eligible(state, s)]
            if not eligible:
                continue
            decision = await self.policy.choose(PolicyContext(
                worker_id=state.worker.id, team=state.worker.team,
                options=tuple(s.candidate_id for s in eligible),
                known_facts=tuple(state.facts.values()), run_id=self.run_id))
            if decision.usage.input_tokens or decision.usage.output_tokens or decision.usage.monetary_cost_usd:
                self.policy_usage.append(decision.usage)
            self.policy_fallbacks += int(decision.fallback)
            choice = next((s for s in eligible if s.candidate_id == decision.candidate_id), None)
            if choice is None:
                continue
            skipped = [s.candidate_id for s in state.remaining[: state.remaining.index(choice)]]
            for candidate_id in skipped:
                self._action(state.worker.id, "skip", candidate_id=candidate_id)
            state.remaining = state.remaining[state.remaining.index(choice) + 1:]
            if choice.reuse_only:
                self.counters["knowledge_reuse"] += 1
            for key, tick in list(self.received.items()):
                if key[0] == state.worker.id and key not in self.acted:
                    self.acted[key] = self.tick
            state.current, state.steps_done = choice, 0
            self.candidates[choice.candidate_id] = self.candidates[choice.candidate_id].model_copy(
                update={"status": CandidateStatus.EXPLORING})
            self._action(state.worker.id, "start", candidate_id=choice.candidate_id, snapshot=choice.snapshot)

    def _advance(self) -> list[tuple[str, str]]:
        finished = []
        for state in self.states.values():
            if state.current is None:
                continue
            state.steps_done += 1
            self.steps_log.append((self.tick, state.current.candidate_id))
            if state.steps_done >= (state.current.steps or self.config.steps_per_candidate):
                finished.append((state.worker.id, state.current.candidate_id))
        return finished

    def _record_evaluation(self, worker_id: str, candidate_id: str, result: EvaluationResult):
        state = self.states[worker_id]
        strategy = state.current
        state.current = None
        state.evaluations += 1
        self.counters["evaluation_calls"] += 1
        passed = result.outcome is EvaluationOutcome.PASSED
        self.evaluated.append((self.tick, candidate_id, strategy.snapshot, passed))
        self.candidates[candidate_id] = self.candidates[candidate_id].model_copy(
            update={"status": CandidateStatus.VALIDATED if passed else CandidateStatus.FAILED})
        self.checker_transitions.append({
            "tick": self.tick, "elapsed_seconds": round(time.perf_counter() - self.started, 3),
            "candidate_id": candidate_id, "worker": worker_id, "outcome": result.outcome.value,
            "checks_passed": result.metrics.get("checks_passed"), "checks_total": result.metrics.get("checks_total"),
            "evidence": [e.source_ref for e in result.evidence],
        })
        self._action(worker_id, "evaluated", candidate_id=candidate_id, outcome=result.outcome.value)
        positives = []
        if passed:
            state.accepted = candidate_id
            for key in strategy.establishes:
                positives.append(Discovery(
                    id=f"discovery:pos:{candidate_id}:{uuid.uuid4().hex[:6]}",
                    kind=DiscoveryKind.POSITIVE, status=DiscoveryStatus.VERIFIED,
                    summary=f"Candidate {candidate_id} ({strategy.snapshot}) satisfies {key} = true under the "
                            "deterministic acceptance battery; reusable as a producer.",
                    applicability=_scope(self.candidates[candidate_id].snapshot_id),
                    evidence=list(result.evidence),
                    discovered_by=ResourceRef(kind=ResourceKind.CANDIDATE, id=candidate_id),
                ))
        negatives = list(result.discoveries)
        for discovery in negatives:
            # every configuration learns from its *own* failure; the single agent is one mind
            learners = self.states.values() if self.cfg is Configuration.SINGLE_AGENT else [state]
            for learner in learners:
                learner.contradicted_keys.add(discovery.contradicted_assumption.key)
        return negatives, positives

    async def _inject_erroneous(self) -> None:
        """A careless agent claims the reference fix violates batch atomicity, citing seeded evidence."""

        seeded = await evaluate(self.candidates["infra-1"].model_copy(update={"id": "probe-erroneous"}))
        self.counters["evaluation_calls"] += 0  # probe is setup, not budgeted work
        base = next(d for d in seeded.discoveries if d.contradicted_assumption.key == BATCH_KEY)
        wrong_scope = base.applicability.model_copy(update={"snapshot_id": workload_snapshot_id("fixed")})
        erroneous = base.model_copy(update={
            "id": "discovery:erroneous-claim",
            "summary": "Claimed (incorrectly) that the reference fix violates kv.batch_write.atomic.",
            "applicability": wrong_scope,
            "contradicted_assumption": base.contradicted_assumption.model_copy(update={"applicability": wrong_scope}),
            "discovered_by": ResourceRef(kind=ResourceKind.AGENT, id="careless-agent"),
        })
        self.pending_erroneous = erroneous

    async def _propagate(self, negatives: list[Discovery], positives: list[Discovery]) -> None:
        cfg = self.cfg
        erroneous = getattr(self, "pending_erroneous", None)
        if erroneous is not None and self.tick == 0:
            negatives = [erroneous, *negatives]
            self.pending_erroneous = None
        for discovery in negatives:
            event = {"tick": self.tick, "discovery_id": discovery.id, "kind": "negative",
                     "predicate": discovery.contradicted_assumption.key,
                     "snapshot_id": discovery.applicability.snapshot_id,
                     "discovered_by": discovery.discovered_by.id}
            if cfg in {Configuration.SINGLE_AGENT, Configuration.INDEPENDENT}:
                event["shared"] = False
                self.discovery_events.append(event)
                continue
            report = await verify_constraint_report(discovery)
            self.counters["verification_calls"] += 1
            event.update(verified=report.verified, reasons=report.reasons[-1:])
            self.discovery_events.append(event)
            if not report.verified:
                if discovery.id == "discovery:erroneous-claim":
                    self.counters["false_discoveries_rejected"] += 1
                continue
            verified = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
            self.verified.append((self.tick, verified))
            await self._persist(verified)
            if cfg is Configuration.BROADCAST:
                for state in self.states.values():
                    state.context_items += 1
                    state.context_chars += _doc_len(verified)
                    self._receive(state, verified)
            elif cfg in {Configuration.FULL_SYSTEM, Configuration.FULL_NO_PRUNING}:
                self._targeted(verified)
        for discovery in positives:
            self.positive.append((self.tick, discovery))
            self.discovery_events.append({"tick": self.tick, "discovery_id": discovery.id, "kind": "positive",
                                          "discovered_by": discovery.discovered_by.id, "verified": True})
            if cfg in {Configuration.SINGLE_AGENT, Configuration.INDEPENDENT}:
                continue
            await self._persist(discovery)
            if cfg is Configuration.BROADCAST:
                for state in self.states.values():
                    state.context_items += 1
                    state.context_chars += _doc_len(discovery)
                    self._receive(state, discovery)
            elif cfg in {Configuration.FULL_SYSTEM, Configuration.FULL_NO_PRUNING}:
                # targeted: deliver to workers that are replanning around the same predicate
                for state in self.states.values():
                    if state.accepted:
                        continue
                    if any(k in state.contradicted_keys for k in ("kv.batch_write.atomic",)) or state.paused_reason:
                        state.context_items += 1
                        state.context_chars += _doc_len(discovery)
                        self._receive(state, discovery)

    async def _persist(self, discovery: Discovery) -> None:
        if self.memory is None:
            return
        receipt = await self.memory.persist_discovery(discovery, TENANT, PROJECT)
        self.counters["memory_writes"] += 1
        self.discovery_events.append({"tick": self.tick, "discovery_id": discovery.id, "memory": receipt.status,
                                      "memory_dataset": receipt.dataset})

    def _targeted(self, verified: Discovery) -> None:
        impact = analyze_impact(list(self.candidates.values()), verified)
        affected = set(impact.direct_candidate_ids) | set(impact.downstream_candidate_ids)
        self.discovery_events.append({"tick": self.tick, "discovery_id": verified.id, "impact": {
            "direct": impact.direct_candidate_ids, "downstream": impact.downstream_candidate_ids,
            "paths": impact.dependency_paths}})
        prune = self.cfg is Configuration.FULL_SYSTEM
        for candidate_id in sorted(affected):
            owner = self.states[self.candidates[candidate_id].agent_id]
            self._receive(owner, verified)
            owner.context_items += 1
            owner.context_chars += _doc_len(verified)
            in_flight = owner.current is not None and owner.current.candidate_id == candidate_id
            if not prune:
                continue  # E-minus-pruning: notify only
            owner.excluded.add(candidate_id)
            self.invalidated.add(candidate_id)
            self.candidates[candidate_id] = self.candidates[candidate_id].model_copy(
                update={"status": CandidateStatus.PAUSED})
            if in_flight:
                owner.current = None
                owner.paused_reason = verified.id
                self.acted[(owner.worker.id, verified.id)] = self.tick
                self._action(owner.worker.id, "pause", candidate_id=candidate_id, discovery_id=verified.id,
                             path=impact.dependency_paths.get(candidate_id))
                self.replans.append({"tick": self.tick, "worker": owner.worker.id, "from_candidate": candidate_id,
                                     "discovery_id": verified.id, "path": impact.dependency_paths.get(candidate_id)})

    # -- metrics -------------------------------------------------------------
    async def _export(self) -> dict[str, Any]:
        truth = await ground_truth_affected(BATCH_KEY)
        first_verified = min((t for t, d in self.verified if d.contradicted_assumption.key == BATCH_KEY), default=None)
        first_known = first_verified
        if first_known is None:  # B/A: earliest time any worker had the evidence locally
            first_known = min((t for t, c, s, p in self.evaluated if not p and c in truth | {"infra-1"}), default=None)

        invalid_snapshots_seen: dict[str, int] = {}
        redundant = 0
        for tick, candidate_id, snapshot, passed in self.evaluated:
            if snapshot in invalid_snapshots_seen and invalid_snapshots_seen[snapshot] < tick:
                redundant += 1
            if not passed:
                invalid_snapshots_seen.setdefault(snapshot, tick)
        stale_steps = sum(1 for tick, c in self.steps_log if first_known is not None and tick > first_known and c in truth)
        wasted_evals = sum(1 for tick, c, _, _ in self.evaluated if first_known is not None and tick > first_known and c in truth)

        hard_pruned = self.invalidated
        true_pruned = hard_pruned & truth
        precision = (len(true_pruned) / len(hard_pruned)) if hard_pruned else None
        known_affected_in_play = {c for c in truth if c != "infra-1"}
        recall = len(true_pruned) / len(known_affected_in_play) if self.cfg is Configuration.FULL_SYSTEM else None

        propagation = [self.received[k] - first_verified for k in self.received
                       if first_verified is not None and any(d.id == k[1] for _, d in self.verified)]
        action_latency = [self.acted[k] - self.received[k] for k in self.acted if k in self.received]
        accepted = {w: s.accepted for w, s in self.states.items()}
        all_accepted = all(accepted.values())
        sec_indep_ok = any(c == "sec-ind-1" and p for _, c, _, p in self.evaluated)
        return {
            "run_id": self.run_id,
            "benchmark": BENCHMARK,
            "benchmark_version": BENCHMARK_VERSION,
            "task_id": TASK_ID,
            "configuration": self.cfg.value,
            "model": getattr(self.policy, "model", "scripted-policy"),
            "label": self.policy.label,
            "measured_llm_result": self.live,
            "seed_or_trial": self.config.trial,
            "token_budget": None,
            "evaluation_budget": self.budget,
            "token_accounting": "provider_reported" if self.live else "not_measured_scripted_policy",
            "input_tokens": usage_total(self.policy_usage)["input_tokens"] if self.live else None,
            "output_tokens": usage_total(self.policy_usage)["output_tokens"] if self.live else None,
            "total_cost": usage_total(self.policy_usage)["monetary_cost_usd"] if self.live else None,
            "policy_calls": len(self.policy_usage),
            "policy_fallbacks": self.policy_fallbacks,
            "elapsed_seconds": round(time.perf_counter() - self.started, 3),
            "ticks": self.tick + 1,
            "outcome": "accepted" if all_accepted else "not_accepted",
            "accepted_by_worker": accepted,
            "environment_fingerprint": environment_fingerprint(),
            "evaluator_version": EVALUATOR_VERSION,
            "memory_backend": type(self.memory).__name__ if self.memory else None,
            "checker_transitions": self.checker_transitions,
            "discovery_events": self.discovery_events,
            "agent_actions": self.agent_actions,
            "invalidated_candidate_ids": sorted(self.invalidated),
            "replans": self.replans,
            "ground_truth_affected": sorted(truth),
            "metrics": {
                **{k: float(v) for k, v in self.counters.items()},
                "agent_steps": float(len(self.steps_log)),
                "redundant_exact_evaluations": float(redundant),
                "stale_steps_after_evidence": float(stale_steps),
                "wasted_evaluations_after_evidence": float(wasted_evals),
                "hard_pruned": float(len(hard_pruned)),
                "false_prunes": float(len(hard_pruned - truth)),
                "pruning_precision": precision,
                "pruning_recall": recall,
                "propagation_latency_ticks_max": float(max(propagation)) if propagation else None,
                "notification_to_action_ticks_max": float(max(action_latency)) if action_latency else None,
                "context_items_injected": float(sum(s.context_items for s in self.states.values())),
                "context_chars_injected": float(sum(s.context_chars for s in self.states.values())),
                "independent_branch_completed": 1.0 if sec_indep_ok else 0.0,
                "workers_accepted": float(sum(1 for v in accepted.values() if v)),
            },
        }


async def run_configuration(configuration: Configuration, **kwargs: Any) -> dict[str, Any]:
    return await Runner(ExperimentConfig(configuration=configuration, **kwargs)).run()


async def run_matrix(configurations: list[Configuration] | None = None, trials: int = 1, **kwargs: Any) -> list[dict[str, Any]]:
    out = []
    for configuration in configurations or list(Configuration):
        for trial in range(trials):
            out.append(await run_configuration(configuration, trial=trial, **kwargs))
    return out
