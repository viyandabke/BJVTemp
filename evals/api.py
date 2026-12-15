"""Public evaluation interfaces consumed by the engine.

LLMs propose; this module decides. Outcomes come only from executing candidate
code against the trusted workload backend. A failing check is a *scoped*
counterexample for one snapshot, environment and evaluator version, never a
universal proof about an architecture.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from engine.models import (
    ApplicabilityScope,
    Assumption,
    Candidate,
    Discovery,
    DiscoveryKind,
    DiscoveryStatus,
    EvaluationOutcome,
    EvaluationResult,
    Evidence,
    EvidenceKind,
    Goal,
    ResourceKind,
    ResourceRef,
)

from .evidence import load_verified_artifact, write_artifact
from .workload import (
    SnapshotError,
    environment_fingerprint,
    load_environment,
    resolve_snapshot,
    run_checks,
    workload_snapshot_id,
)

EVALUATOR_ID = "evals.concurrent_kv"
EVALUATOR_VERSION = "1.0.0"

__all__ = [
    "EVALUATOR_ID",
    "EVALUATOR_VERSION",
    "VerificationReport",
    "evaluate",
    "verify_constraint",
    "verify_constraint_report",
    "run_benchmark",
]


# --------------------------------------------------------------------------- evaluate
def _required_checks(goal: Goal | dict[str, Any] | None, env: dict[str, Any]) -> list[str]:
    checks = list(env["acceptance_checks"])
    constraints = (
        goal.hard_constraints if isinstance(goal, Goal) else (goal or {}).get("hard_constraints", [])
    )
    for key in constraints:
        check = env["predicates"].get(key, {}).get("check")
        if check and check not in checks:
            checks.append(check)
    return checks


def _scope_for(candidate: Candidate, key: str, env: dict[str, Any]) -> ApplicabilityScope:
    declared = next((a.applicability for a in candidate.assumptions if a.key == key), None)
    if declared is None and candidate.assumptions:
        declared = candidate.assumptions[0].applicability
    return ApplicabilityScope(
        tenant_id=declared.tenant_id if declared else "unknown",
        project_id=declared.project_id if declared else "unknown",
        repository_id=env["repository_id"],
        goal_version=candidate.goal_version,
        snapshot_id=candidate.snapshot_id,
        snapshot_ancestor_ids=list(declared.snapshot_ancestor_ids) if declared else [],
        environment_fingerprint=environment_fingerprint(),
        evaluator_version=EVALUATOR_VERSION,
        dependency_versions=dict(env["dependency_versions"]),
        component_refs=list(declared.component_refs) if declared else [],
    )


def _contradicted(candidate: Candidate, key: str, env: dict[str, Any], scope: ApplicabilityScope) -> Assumption:
    spec = env["predicates"][key]
    return Assumption(
        id=f"assumption:{key}:{candidate.id}",
        key=key,
        operator=spec["operator"],
        expected_value=spec["expected_value"],
        applicability=scope,
    )


async def evaluate(candidate: Candidate, goal: Goal | dict[str, Any] | None = None) -> EvaluationResult:
    """Run the deterministic acceptance battery against the candidate's real snapshot."""

    env = load_environment()
    fingerprint = environment_fingerprint()
    checks = _required_checks(goal, env) + ["throughput"]
    seed_policy = env["seed_policy"]
    started = time.perf_counter()
    result_id = f"eval:{uuid.uuid4().hex[:12]}"

    try:
        async with resolve_snapshot(candidate.snapshot_id) as snapshot_dir:
            report = await run_checks(
                snapshot_dir, checks, base_seed=seed_policy["base_seed"], seeds=seed_policy["seeds"]
            )
    except SnapshotError as exc:
        report = {"error": f"snapshot: {exc}", "checks": []}
    duration = time.perf_counter() - started

    report_payload = {
        "evaluator_id": EVALUATOR_ID,
        "evaluator_version": EVALUATOR_VERSION,
        "environment_fingerprint": fingerprint,
        "candidate_id": candidate.id,
        "snapshot_id": candidate.snapshot_id,
        "synthetic_workload": env["synthetic"],
        "seed_policy": seed_policy,
        "report": report,
    }
    source_ref, checksum = write_artifact("evaluations", report_payload)
    now = datetime.now(UTC)
    by_name = {check["name"]: check for check in report.get("checks", [])}
    graded = [name for name in checks if name != "throughput"]

    if report.get("error") or report.get("load_error"):
        outcome = EvaluationOutcome.ERROR
    elif all(by_name.get(name, {}).get("passed") for name in graded):
        outcome = EvaluationOutcome.PASSED
    else:
        outcome = EvaluationOutcome.FAILED

    passed = sum(1 for name in graded if by_name.get(name, {}).get("passed"))
    summary = (
        f"{outcome.value}: {passed}/{len(graded)} checks passed"
        + (f" ({report.get('error') or report.get('load_error')})" if outcome is EvaluationOutcome.ERROR else "")
    )
    report_evidence = Evidence(
        id=f"evidence:{uuid.uuid4().hex[:12]}",
        kind=EvidenceKind.TEST_RESULT,
        source_ref=source_ref,
        snapshot_id=candidate.snapshot_id,
        environment_fingerprint=fingerprint,
        captured_at=now,
        summary=summary,
        checksum=checksum,
    )

    discoveries: list[Discovery] = []
    for key, spec in env["predicates"].items():
        check = by_name.get(spec["check"])
        if not check or check.get("passed") or "counterexample" not in check:
            continue
        scope = _scope_for(candidate, key, env)
        repro_ref, repro_sum = write_artifact(
            "counterexamples",
            {
                "predicate": key,
                "check": spec["check"],
                "seed": check["seed"],
                "snapshot_id": candidate.snapshot_id,
                "environment_fingerprint": fingerprint,
                "evaluator_version": EVALUATOR_VERSION,
                "counterexample": check["counterexample"],
                "trace": check.get("trace", []),
                "synthetic_workload": env["synthetic"],
            },
        )
        discoveries.append(
            Discovery(
                id=f"discovery:{uuid.uuid4().hex[:12]}",
                kind=DiscoveryKind.NEGATIVE,
                status=DiscoveryStatus.PROPOSED,
                summary=(
                    f"Counterexample to {key} = true for snapshot {candidate.snapshot_id} "
                    f"(seed {check['seed']}): {check['counterexample']}. Scoped to this snapshot, "
                    "environment and evaluator version."
                ),
                applicability=scope,
                evidence=[
                    Evidence(
                        id=f"evidence:{uuid.uuid4().hex[:12]}",
                        kind=EvidenceKind.TEST_RESULT,
                        source_ref=repro_ref,
                        snapshot_id=candidate.snapshot_id,
                        environment_fingerprint=fingerprint,
                        captured_at=now,
                        summary=f"Deterministic reproducer for {key} (check {spec['check']}, seed {check['seed']})",
                        checksum=repro_sum,
                    )
                ],
                discovered_by=ResourceRef(kind=ResourceKind.CANDIDATE, id=candidate.id),
                contradicted_assumption=_contradicted(candidate, key, env, scope),
            )
        )

    metrics: dict[str, float] = {
        "checks_passed": float(passed),
        "checks_total": float(len(graded)),
        "duration_seconds": round(duration, 4),
    }
    throughput = by_name.get("throughput", {}).get("metrics", {})
    for name, value in throughput.items():
        metrics[name] = float(value)

    return EvaluationResult(
        id=result_id,
        candidate_id=candidate.id,
        evaluator_id=EVALUATOR_ID,
        evaluator_version=EVALUATOR_VERSION,
        environment_fingerprint=fingerprint,
        outcome=outcome,
        metrics=metrics,
        evidence=[report_evidence],
        discoveries=discoveries,
    )


# --------------------------------------------------------------------------- verify
@dataclass
class VerificationReport:
    verified: bool
    reasons: list[str] = field(default_factory=list)
    reproduction_ref: str | None = None


async def verify_constraint_report(discovery: Discovery) -> VerificationReport:
    """Deterministically decide whether a negative discovery holds in its declared scope."""

    reasons: list[str] = []
    env = load_environment()
    fingerprint = environment_fingerprint()
    scope = discovery.applicability
    predicate = discovery.contradicted_assumption

    def reject(reason: str) -> VerificationReport:
        reasons.append(reason)
        return VerificationReport(False, reasons)

    if discovery.kind is not DiscoveryKind.NEGATIVE:
        return reject("only negative discoveries can be verified as constraints")
    if discovery.status in {DiscoveryStatus.RETRACTED, DiscoveryStatus.SUPERSEDED}:
        return reject(f"discovery is {discovery.status.value}")
    if predicate is None:
        return reject("no contradicted assumption declared")
    spec = env["predicates"].get(predicate.key)
    if spec is None:
        return reject(f"no deterministic reproducer registered for {predicate.key}")
    if predicate.operator != spec["operator"] or predicate.expected_value != spec["expected_value"]:
        return reject("contradicted predicate does not match the registered predicate form")
    if not discovery.evidence:
        return reject("no evidence references")

    # Scope must match the target this evaluator can actually reproduce.
    if scope.repository_id != env["repository_id"]:
        return reject(f"repository {scope.repository_id!r} is not {env['repository_id']!r}")
    if scope.snapshot_id is None:
        return reject("scope has no snapshot_id")
    if scope.environment_fingerprint != fingerprint:
        return reject(f"environment {scope.environment_fingerprint!r} does not match {fingerprint!r}")
    if scope.evaluator_version not in (None, EVALUATOR_VERSION):
        return reject(f"evaluator version {scope.evaluator_version!r} is not {EVALUATOR_VERSION!r}")
    for dependency, version in scope.dependency_versions.items():
        if env["dependency_versions"].get(dependency) != version:
            return reject(f"dependency {dependency}={version} does not match workload")

    # Evidence must be intact, captured on the same snapshot and environment, and about this predicate.
    reproducer: dict[str, Any] | None = None
    for item in discovery.evidence:
        if item.snapshot_id != scope.snapshot_id or item.environment_fingerprint != fingerprint:
            continue
        payload = load_verified_artifact(item.source_ref, item.checksum)
        if payload and payload.get("predicate") == predicate.key and "seed" in payload:
            reproducer = payload
            break
    if reproducer is None:
        return reject("no intact, in-scope reproducer artifact (missing, tampered, or mismatched evidence)")
    if reproducer.get("snapshot_id") != scope.snapshot_id:
        return reject("reproducer artifact was captured on a different snapshot")

    seed = int(reproducer["seed"])
    check = spec["check"]

    # 1) The reproducer must fail again on the declared snapshot with the same seed.
    try:
        async with resolve_snapshot(scope.snapshot_id) as target_dir:
            target = await run_checks(target_dir, [check], base_seed=seed, seeds=1)
        async with resolve_snapshot(workload_snapshot_id(env["reference_fix_snapshot"])) as fix_dir:
            control = await run_checks(fix_dir, [check], base_seed=seed, seeds=1)
    except SnapshotError as exc:
        return reject(f"snapshot unavailable: {exc}")

    target_check = next(iter(target.get("checks", [])), {})
    control_check = next(iter(control.get("checks", [])), {})
    if target.get("error") or target.get("load_error"):
        return reject(f"reproducer errored: {target.get('error') or target.get('load_error')}")
    if target_check.get("passed", True) or "counterexample" not in target_check:
        return reject("reproducer did not fail on the declared snapshot")
    if target_check.get("counterexample") != reproducer.get("counterexample"):
        return reject("reproduced counterexample differs from recorded evidence")

    # 2) Discriminating condition: the same check and seed pass on the reference fix.
    if not control_check.get("passed"):
        return reject("discriminating control (reference fix) also fails; the check itself is suspect")

    reproduction_ref, _ = write_artifact(
        "verifications",
        {
            "discovery_id": discovery.id,
            "predicate": predicate.key,
            "seed": seed,
            "snapshot_id": scope.snapshot_id,
            "environment_fingerprint": fingerprint,
            "evaluator_version": EVALUATOR_VERSION,
            "target": target,
            "control": control,
            "verified": True,
        },
    )
    reasons.append(
        f"{predicate.key} contradicted on {scope.snapshot_id} (seed {seed}); reference fix passes the same schedule"
    )
    return VerificationReport(True, reasons, reproduction_ref)


async def verify_constraint(discovery: Discovery) -> bool:
    return (await verify_constraint_report(discovery)).verified


# --------------------------------------------------------------------------- benchmark
async def run_benchmark(config: Any) -> Any:
    from .benchmark import run_benchmark as _run

    return await _run(config)
