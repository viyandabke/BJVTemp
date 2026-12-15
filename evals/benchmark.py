"""Equal-budget benchmark across the three orchestration conditions.

Every evaluation and verification here is real: candidate snapshots are
executed by the deterministic workload checks. The *agent policy* is pluggable.
The default ``ScriptedPolicy`` walks a fixed, disclosed strategy list per team
and needs no paid provider; it validates benchmark plumbing and the evaluator,
and its savings are partly by construction. It is labeled ``synthetic_policy``
in every result and must never be presented as a measured LLM-agent result.
Live runs plug an adapter implementing ``AgentPolicy`` (engine owner).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from engine.models import (
    ApplicabilityScope,
    Assumption,
    BenchmarkCondition,
    BenchmarkResult,
    Budget,
    Candidate,
    CandidateStatus,
    DependencyEdge,
    DependencyKind,
    Discovery,
    DiscoveryStatus,
    EvaluationOutcome,
    ResourceKind,
    ResourceRef,
)
from engine.scheduler.impact import analyze_impact

from .api import EVALUATOR_VERSION, evaluate, verify_constraint_report
from .evidence import write_artifact
from .workload import environment_fingerprint, load_environment, workload_snapshot_id

TENANT, PROJECT, RUN_PREFIX = "tenant-bench", "project-bench", "bench"


class BenchmarkConfig(BaseModel):
    """Evals-local benchmark configuration (not a shared contract)."""

    model_config = ConfigDict(extra="forbid")

    condition: BenchmarkCondition
    sample_size: int = Field(default=1, ge=1)
    per_team_evaluation_limit: int = Field(default=2, ge=1)
    agent_policy: Literal["scripted"] = "scripted"
    team_start_offsets: dict[str, int] = Field(
        default_factory=lambda: {"infrastructure": 0, "performance": 1, "security": 2}
    )
    max_ticks: int = Field(default=10, ge=1)


@dataclass
class Strategy:
    candidate_id: str
    team: str
    snapshot: str
    assumes: list[str] = field(default_factory=list)
    requires: list[str] = field(default_factory=list)


# Disclosed scenario. Performance directly assumes atomic batching; security
# depends on the performance abstraction (transitive reassessment path).
SCENARIO: dict[str, list[Strategy]] = {
    "infrastructure": [
        Strategy("infra-1", "infrastructure", "seeded", assumes=["kv.batch_write.atomic"]),
        Strategy("infra-2", "infrastructure", "fixed"),
    ],
    "performance": [
        Strategy("perf-1", "performance", "seeded", assumes=["kv.batch_write.atomic"]),
        Strategy("perf-2", "performance", "striped"),
    ],
    "security": [
        Strategy("sec-1", "security", "retry_cheat", requires=["perf-1"]),
        Strategy("sec-2", "security", "fixed"),
    ],
}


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


def build_candidates(run_id: str) -> dict[str, Candidate]:
    candidates: dict[str, Candidate] = {}
    for strategies in SCENARIO.values():
        for strategy in strategies:
            snapshot_id = workload_snapshot_id(strategy.snapshot)
            candidates[strategy.candidate_id] = Candidate(
                id=strategy.candidate_id,
                run_id=run_id,
                team_id=strategy.team,
                goal_version=1,
                snapshot_id=snapshot_id,
                status=CandidateStatus.QUEUED,
                assumptions=[
                    Assumption(
                        id=f"{strategy.candidate_id}:{key}",
                        key=key,
                        operator="eq",
                        expected_value=True,
                        applicability=_scope(snapshot_id),
                    )
                    for key in strategy.assumes
                ],
                dependency_edges=[
                    DependencyEdge(
                        id=f"{strategy.candidate_id}->{producer}",
                        consumer_candidate_id=strategy.candidate_id,
                        producer=ResourceRef(kind=ResourceKind.CANDIDATE, id=producer),
                        kind=DependencyKind.REQUIRES,
                    )
                    for producer in strategy.requires
                ],
            )
    return candidates


class AgentPolicy(Protocol):
    def choose(self, team: str, remaining: list[Strategy], context: "TeamContext") -> Strategy | None: ...


@dataclass
class TeamContext:
    excluded_candidates: set[str] = field(default_factory=set)
    contradicted_keys: set[str] = field(default_factory=set)
    injected_items: int = 0
    injected_chars: int = 0


class ScriptedPolicy:
    """Takes the first remaining strategy that its context has not ruled out."""

    def choose(self, team: str, remaining: list[Strategy], context: TeamContext) -> Strategy | None:
        for strategy in remaining:
            if strategy.candidate_id in context.excluded_candidates:
                continue
            if any(key in context.contradicted_keys for key in strategy.assumes):
                continue
            return strategy
        return None


def _structural_impact(candidates: dict[str, Candidate], discovery: Discovery) -> set[str]:
    """Candidates the engine's deterministic matcher links to this predicate (ground truth for 'obsolete')."""

    probe = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
    statics = [c.model_copy(update={"status": CandidateStatus.QUEUED}) for c in candidates.values()]
    impact = analyze_impact(statics, probe)
    return set(impact.direct_candidate_ids) | set(impact.downstream_candidate_ids)


async def _run_once(config: BenchmarkConfig, policy: AgentPolicy) -> dict[str, Any]:
    run_id = f"{RUN_PREFIX}:{config.condition.value}:{uuid.uuid4().hex[:8]}"
    candidates = build_candidates(run_id)
    contexts = {team: TeamContext() for team in SCENARIO}
    remaining = {team: list(strategies) for team, strategies in SCENARIO.items()}
    spent = {team: 0 for team in SCENARIO}
    accepted: dict[str, str | None] = {team: None for team in SCENARIO}
    shared_dump: list[Discovery] = []
    events: list[dict[str, Any]] = []
    first_seen: dict[str, int] = {}  # predicate -> tick first contradicted
    discoveries_seen: list[tuple[int, Discovery]] = []
    counters = {"evaluation_calls": 0, "verification_calls": 0, "verified_discoveries": 0, "skipped_by_context": 0}
    started = time.perf_counter()

    for tick in range(config.max_ticks):
        acting: list[tuple[str, Strategy]] = []
        for team in SCENARIO:
            if accepted[team] or tick < config.team_start_offsets.get(team, 0):
                continue
            if spent[team] >= config.per_team_evaluation_limit:
                continue
            ctx = contexts[team]
            if config.condition is BenchmarkCondition.SHARED_MEMORY_DUMP:
                # Indiscriminate injection: every agent re-reads every discovery each turn.
                ctx.injected_items += len(shared_dump)
                ctx.injected_chars += sum(len(d.summary) for d in shared_dump)
            before = [s.candidate_id for s in remaining[team]]
            choice = policy.choose(team, remaining[team], ctx)
            if choice is None:
                continue
            skipped = before[: before.index(choice.candidate_id)]
            counters["skipped_by_context"] += len(skipped)
            remaining[team] = [s for s in remaining[team] if s.candidate_id not in skipped + [choice.candidate_id]]
            for candidate_id in skipped:
                events.append({"tick": tick, "type": "candidate.skipped", "team": team, "candidate_id": candidate_id})
            acting.append((team, choice))

        if not acting and all(accepted.values()):
            break
        if not acting and tick >= max(config.team_start_offsets.values(), default=0):
            break

        results = await asyncio.gather(*(evaluate(candidates[s.candidate_id]) for _, s in acting))
        counters["evaluation_calls"] += len(acting)
        new_discoveries: list[tuple[str, Discovery]] = []
        for (team, strategy), result in zip(acting, results):
            spent[team] += 1
            candidates[strategy.candidate_id] = candidates[strategy.candidate_id].model_copy(
                update={
                    "status": CandidateStatus.VALIDATED
                    if result.outcome is EvaluationOutcome.PASSED
                    else CandidateStatus.FAILED
                }
            )
            events.append(
                {
                    "tick": tick,
                    "type": "evaluation.completed",
                    "team": team,
                    "candidate_id": strategy.candidate_id,
                    "outcome": result.outcome.value,
                    "evidence": [e.source_ref for e in result.evidence],
                }
            )
            if result.outcome is EvaluationOutcome.PASSED:
                accepted[team] = strategy.candidate_id
            for discovery in result.discoveries:
                new_discoveries.append((team, discovery))
                discoveries_seen.append((tick, discovery))
                key = discovery.contradicted_assumption.key if discovery.contradicted_assumption else "?"
                first_seen.setdefault(key, tick)

        # Propagation happens at the tick boundary (the next supported execution boundary).
        for team, discovery in new_discoveries:
            key = discovery.contradicted_assumption.key if discovery.contradicted_assumption else ""
            contexts[team].contradicted_keys.add(key)  # every condition learns from its own failure
            if config.condition is BenchmarkCondition.SHARED_MEMORY_DUMP:
                shared_dump.append(discovery)
                for ctx in contexts.values():
                    ctx.contradicted_keys.add(key)  # text match only: no scope, no transitive reasoning
            elif config.condition is BenchmarkCondition.TARGETED_PROPAGATION:
                report = await verify_constraint_report(discovery)
                counters["verification_calls"] += 1
                events.append(
                    {"tick": tick, "type": "constraint.verified", "discovery_id": discovery.id,
                     "verified": report.verified, "reasons": report.reasons}
                )
                if not report.verified:
                    continue
                counters["verified_discoveries"] += 1
                verified = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
                impact = analyze_impact(list(candidates.values()), verified)
                affected = set(impact.direct_candidate_ids) | set(impact.downstream_candidate_ids)
                for candidate_id in sorted(affected):
                    owner = candidates[candidate_id].team_id
                    ctx = contexts[owner]
                    if candidate_id not in ctx.excluded_candidates:
                        ctx.excluded_candidates.add(candidate_id)
                        ctx.injected_items += 1
                        ctx.injected_chars += len(discovery.summary)
                        candidates[candidate_id] = candidates[candidate_id].model_copy(
                            update={"status": CandidateStatus.PAUSED}
                        )
                events.append(
                    {"tick": tick, "type": "impact.analyzed", "discovery_id": discovery.id,
                     "direct": impact.direct_candidate_ids, "downstream": impact.downstream_candidate_ids,
                     "paths": impact.dependency_paths}
                )

    # Obsolete work: evaluations of candidates structurally impacted by a contradiction found at an earlier tick.
    obsolete = 0
    for event in events:
        if event["type"] != "evaluation.completed":
            continue
        for tick_found, discovery in discoveries_seen:
            if tick_found < event["tick"] and event["candidate_id"] in _structural_impact(candidates, discovery):
                obsolete += 1
                break
    keys = [d.contradicted_assumption.key for _, d in discoveries_seen if d.contradicted_assumption]
    duplicates = len(keys) - len(set(keys))
    all_accepted = all(accepted.values())
    return {
        "run_id": run_id,
        "condition": config.condition.value,
        "accepted": all_accepted,
        "accepted_by_team": accepted,
        "metrics": {
            **{k: float(v) for k, v in counters.items()},
            "wall_clock_seconds": round(time.perf_counter() - started, 3),
            "teams_accepted": float(sum(1 for v in accepted.values() if v)),
            "obsolete_evaluations": float(obsolete),
            "duplicate_counterexamples": float(duplicates),
            "context_items_injected": float(sum(c.injected_items for c in contexts.values())),
            "context_chars_injected": float(sum(c.injected_chars for c in contexts.values())),
        },
        "events": events,
    }


LIMITATIONS = [
    "synthetic_policy: scripted agent walks a disclosed strategy list; savings are partly by construction.",
    "Evaluations and verifications are real executions of the seeded, disclosed concurrent_kv workload.",
    "No LLM tokens or monetary cost are measured by the scripted policy; context_chars is a proxy only.",
    "Team start offsets are staggered (infrastructure 0, performance 1, security 2) and disclosed.",
]


async def run_benchmark(config: BenchmarkConfig) -> BenchmarkResult:
    if config.agent_policy != "scripted":
        raise NotImplementedError("live agent policies require an engine adapter and explicit provider config")
    policy = ScriptedPolicy()
    runs = [await _run_once(config, policy) for _ in range(config.sample_size)]
    metric_names = runs[0]["metrics"].keys()
    metrics = {name: sum(r["metrics"][name] for r in runs) / len(runs) for name in metric_names}
    limitations = list(LIMITATIONS)
    if config.sample_size == 1:
        limitations.append("Single run: preliminary.")
    raw_ref, raw_sum = write_artifact(
        "benchmarks",
        {
            "label": "synthetic_policy",
            "measured_llm_result": False,
            "created_at": datetime.now(UTC).isoformat(),
            "config": config.model_dump(mode="json"),
            "environment_fingerprint": environment_fingerprint(),
            "evaluator_version": EVALUATOR_VERSION,
            "runs": runs,
        },
    )
    limitations.append(f"Raw results: {raw_ref} ({raw_sum})")
    return BenchmarkResult(
        condition=config.condition,
        run_ids=[r["run_id"] for r in runs],
        sample_size=config.sample_size,
        budget=Budget(tool_call_limit=config.per_team_evaluation_limit * len(SCENARIO)),
        accepted_outcomes=sum(1 for r in runs if r["accepted"]),
        metrics=metrics,
        limitations=limitations,
    )


async def run_all_conditions(**overrides: Any) -> list[BenchmarkResult]:
    return [
        await run_benchmark(BenchmarkConfig(condition=condition, **overrides))
        for condition in BenchmarkCondition
    ]
