"""Generic deterministic evaluator for manifest-defined workloads.

The evals-owned ``EvalsKVEvaluator`` remains the hardened evaluator used by
the live kvstore path. This adapter provides the workload-independent contract
for other manifest-defined workloads and remains import-compatible with older
runtime callers.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from engine.models import (
    ApplicabilityScope,
    Assumption,
    Discovery,
    DiscoveryKind,
    DiscoveryStatus,
    EvaluationOutcome,
    EvaluationResult,
    Evidence,
    EvidenceKind,
    ResourceKind,
    ResourceRef,
)
from engine.ports import Workspace
from engine.runtime.workload import WorkloadSpec, load_workload

EVALUATOR_ID = "interim-kv-atomicity"
EVALUATOR_VERSION = "3"


@dataclass(frozen=True)
class _Predicate:
    key: str
    description: str
    component: str


@dataclass(frozen=True)
class _RecordedSnapshot:
    workspace_path: Path
    commit_sha: str


class WorkloadEvaluator:
    def __init__(
        self,
        *,
        tenant_id: str = "local-tenant",
        project_id: str = "local-project",
        repository_id: str | None = None,
        timeout_seconds: float = 30,
        workload: WorkloadSpec | str | Path = "kvstore",
    ) -> None:
        self.workload = workload if isinstance(workload, WorkloadSpec) else load_workload(workload)
        self.tenant_id = tenant_id
        self.project_id = project_id
        self.repository_id = repository_id or f"{self.workload.name}-seed"
        self.timeout_seconds = timeout_seconds
        self.evaluator_version = EVALUATOR_VERSION
        self.environment_fingerprint = (
            f"{platform.system().lower()}-{platform.machine().lower()}-py"
            f"{sys.version_info.major}.{sys.version_info.minor}"
        )
        registry = json.loads(self.workload.predicates_path.read_text())
        self._predicates = tuple(_Predicate(**item) for item in registry["predicates"])
        self._predicate_by_key = {predicate.key: predicate for predicate in self._predicates}
        self._snapshots: dict[str, _RecordedSnapshot] = {}

    async def evaluate(self, candidate, workspace: Workspace) -> EvaluationResult:
        unit, probes = await self._run_trusted(
            workspace.path,
            unit_tests=True,
            predicate_keys=tuple(self._predicate_by_key),
        )
        if unit.returncode != 0:
            return self._result(
                candidate.id,
                EvaluationOutcome.FAILED,
                [],
                [],
                unit_tests_passed=False,
            )

        counterexamples: list[tuple[_Predicate, str]] = []
        for predicate in self._predicates:
            probe = probes[predicate.key]
            summary = (probe.stdout + probe.stderr).strip()[-2000:]
            if probe.returncode == 0:
                continue
            if not self._is_reproduced_counterexample(predicate.key, probe.returncode, probe.stdout.strip()[-2000:]):
                return self._result(
                    candidate.id,
                    EvaluationOutcome.ERROR,
                    [],
                    [],
                    unit_tests_passed=True,
                )
            counterexamples.append((predicate, summary))

        evidence: list[Evidence] = []
        discoveries: list[Discovery] = []
        for predicate, summary in counterexamples:
            discovery_evidence, discovery = self._build_discovery(
                candidate=candidate,
                workspace=workspace,
                predicate=predicate,
                summary=summary,
            )
            evidence.append(discovery_evidence)
            discoveries.append(discovery)

        declared_keys = {assumption.key for assumption in candidate.assumptions}
        contradicted_keys = {
            discovery.contradicted_assumption.key
            for discovery in discoveries
            if discovery.contradicted_assumption is not None
        }
        outcome = (
            EvaluationOutcome.FAILED
            if declared_keys & contradicted_keys
            else EvaluationOutcome.PASSED
        )
        return self._result(
            candidate.id,
            outcome,
            evidence,
            discoveries,
            unit_tests_passed=True,
        )

    async def verify_constraint(self, discovery: Discovery) -> bool:
        if (
            discovery.kind != DiscoveryKind.NEGATIVE
            or discovery.status != DiscoveryStatus.PROPOSED
            or discovery.contradicted_assumption is None
            or not discovery.evidence
        ):
            return False
        predicate_key = discovery.contradicted_assumption.key
        if predicate_key not in self._predicate_by_key:
            return False
        recorded = self._snapshots.get(discovery.id)
        if recorded is None or not await self._matches_snapshot(recorded):
            return False
        _, probes = await self._run_trusted(
            recorded.workspace_path,
            unit_tests=False,
            predicate_keys=(predicate_key,),
        )
        probe = probes[predicate_key]
        stdout = probe.stdout.strip()[-2000:]
        return self._is_reproduced_counterexample(predicate_key, probe.returncode, stdout)

    def _build_discovery(
        self,
        *,
        candidate,
        workspace: Workspace,
        predicate: _Predicate,
        summary: str,
    ) -> tuple[Evidence, Discovery]:
        scope = ApplicabilityScope(
            tenant_id=self.tenant_id,
            project_id=self.project_id,
            repository_id=self.repository_id,
            goal_version=candidate.goal_version,
            # The probe observes the candidate snapshot, while applicability
            # begins at the common branch base so sibling candidates that
            # still contain the same seeded component can be checked.
            snapshot_id=f"git:{workspace.base_ref.removeprefix('git:')}",
            environment_fingerprint=self.environment_fingerprint,
            evaluator_version=EVALUATOR_VERSION,
            component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id=predicate.component)],
        )
        evidence = Evidence(
            id=f"evidence-{uuid4().hex}",
            kind=EvidenceKind.TEST_RESULT,
            source_ref=f"command:{' '.join(self._display_probe_command(predicate.key))}",
            snapshot_id=candidate.snapshot_id,
            environment_fingerprint=self.environment_fingerprint,
            captured_at=datetime.now(UTC),
            summary=summary,
            checksum=hashlib.sha256(summary.encode("utf-8")).hexdigest(),
        )
        assumption = Assumption(
            id=f"assumption-{uuid4().hex}",
            key=predicate.key,
            operator="eq",
            expected_value=True,
            applicability=scope,
        )
        discovery = Discovery(
            id=f"discovery-{uuid4().hex}",
            kind=DiscoveryKind.NEGATIVE,
            status=DiscoveryStatus.PROPOSED,
            summary=f"Deterministic counterexample contradicts {predicate.key}",
            applicability=scope,
            evidence=[evidence],
            discovered_by=ResourceRef(
                kind=ResourceKind.AGENT,
                id=candidate.agent_id or f"evaluator-for-{candidate.id}",
            ),
            contradicted_assumption=assumption,
            confidence=1.0,
        )
        self._snapshots[discovery.id] = _RecordedSnapshot(
            workspace_path=workspace.path,
            commit_sha=candidate.snapshot_id.removeprefix("git:"),
        )
        return evidence, discovery

    def _result(
        self,
        candidate_id,
        outcome,
        evidence,
        discoveries,
        *,
        unit_tests_passed: bool,
    ) -> EvaluationResult:
        return EvaluationResult(
            id=f"evaluation-{uuid4().hex}",
            candidate_id=candidate_id,
            evaluator_id=EVALUATOR_ID,
            evaluator_version=EVALUATOR_VERSION,
            environment_fingerprint=self.environment_fingerprint,
            outcome=outcome,
            metrics={"unit_tests_passed": 1.0 if unit_tests_passed else 0.0},
            evidence=evidence,
            discoveries=discoveries,
        )

    async def _matches_snapshot(self, recorded: _RecordedSnapshot) -> bool:
        head = await self._run(["git", "rev-parse", "HEAD"], recorded.workspace_path)
        diff = await self._run(["git", "diff", "--quiet", "--"], recorded.workspace_path)
        return head.returncode == 0 and head.stdout.strip() == recorded.commit_sha and diff.returncode == 0

    async def _run_trusted(
        self,
        workspace_path: Path,
        *,
        unit_tests: bool,
        predicate_keys: tuple[str, ...],
    ) -> tuple[
        subprocess.CompletedProcess[str],
        dict[str, subprocess.CompletedProcess[str]],
    ]:
        """Run the seeded harness against a scratch copy of the candidate's code."""
        with tempfile.TemporaryDirectory(prefix=f"{self.workload.name}-eval-") as tmp:
            scratch = Path(tmp) / "candidate"
            await asyncio.to_thread(
                shutil.copytree,
                workspace_path,
                scratch,
                ignore=shutil.ignore_patterns(".git", ".swarm", "__pycache__", ".pytest_cache"),
            )
            for name in self.workload.trusted_files:
                shutil.copyfile(self.workload.root / name, scratch / name)
            unit_command = self.workload.unit_command
            skipped = subprocess.CompletedProcess(unit_command, 0, "", "")
            unit = await self._run(unit_command, scratch) if unit_tests else skipped
            if unit.returncode != 0:
                return unit, {}
            probes = {
                key: await self._run(self._probe_command(key), scratch)
                for key in predicate_keys
            }
            return unit, probes

    def _probe_command(self, predicate_key: str) -> list[str]:
        return self.workload.probe_command(predicate_key)

    def _display_probe_command(self, predicate_key: str) -> list[str]:
        return self.workload.display_probe_command(predicate_key)

    async def _run(self, command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        def invoke() -> subprocess.CompletedProcess[str]:
            try:
                return subprocess.run(
                    command,
                    cwd=cwd,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                return subprocess.CompletedProcess(
                    command,
                    124,
                    stdout=exc.stdout or "",
                    stderr=exc.stderr or "evaluation timed out",
                )

        return await asyncio.to_thread(invoke)

    def _is_reproduced_counterexample(
        self,
        predicate_key: str,
        returncode: int,
        summary: str,
    ) -> bool:
        if returncode != 1:
            return False
        try:
            result = json.loads(summary.splitlines()[-1])
        except (json.JSONDecodeError, IndexError):
            return False
        if result.get("predicate") != predicate_key or result.get("holds") is not False:
            return False
        totals = {"thread_count", "iterations", "expected_total", "actual_total"}
        if not totals <= result.keys():
            return True
        thread_count = result["thread_count"]
        iterations = result["iterations"]
        return (
            isinstance(thread_count, int)
            and isinstance(iterations, int)
            and result["expected_total"] == thread_count * iterations
            and isinstance(result["actual_total"], int)
            and result["actual_total"] < result["expected_total"]
        )


# Backward compatibility for the production kvstore runtime. The generic
# manifest-driven evaluator has an explicit name so existing evals consumers
# continue to receive the hardened evaluator they were composed against.
from evals.runtime_adapter import EvalsKVEvaluator as InterimKVEvaluator
