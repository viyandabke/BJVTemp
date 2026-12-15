"""Interim deterministic evaluator adapter; replaced when ``evals.api`` lands.

Commands are fixed argument arrays, never shell strings. The adapter records
the workspace and Git snapshot used for each proposed discovery, then refuses
hard verification if tracked files or HEAD have changed before the rerun.

The probe and contract tests are TRUSTED harness files: each check copies the
candidate workspace to a scratch directory and overwrites ``probe.py`` and
``test_contract.py`` with the seeded originals, so an agent cannot make the
deterministic check pass by editing it.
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

EVALUATOR_ID = "interim-kv-atomicity"
EVALUATOR_VERSION = "3"
TRUSTED_HARNESS = Path(__file__).resolve().parents[2] / "workloads" / "kvstore"
HARNESS_FILES = ("predicates.json", "probe.py", "test_contract.py")
UNIT_COMMAND = (sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_contract.py")


@dataclass(frozen=True)
class _Predicate:
    key: str
    description: str
    component: str


@dataclass(frozen=True)
class _RecordedSnapshot:
    workspace_path: Path
    commit_sha: str


class InterimKVEvaluator:
    def __init__(
        self,
        *,
        tenant_id: str = "local-tenant",
        project_id: str = "local-project",
        repository_id: str = "kvstore-seed",
        timeout_seconds: float = 30,
    ) -> None:
        self.tenant_id = tenant_id
        self.project_id = project_id
        self.repository_id = repository_id
        self.timeout_seconds = timeout_seconds
        self.evaluator_version = EVALUATOR_VERSION
        self.environment_fingerprint = (
            f"{platform.system().lower()}-{platform.machine().lower()}-py"
            f"{sys.version_info.major}.{sys.version_info.minor}"
        )
        registry = json.loads((TRUSTED_HARNESS / "predicates.json").read_text())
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
            if not self._is_reproduced_counterexample(predicate.key, probe.returncode, summary):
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
        summary = (probe.stdout + probe.stderr).strip()[-2000:]
        return self._is_reproduced_counterexample(predicate_key, probe.returncode, summary)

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
        with tempfile.TemporaryDirectory(prefix="kv-eval-") as tmp:
            scratch = Path(tmp) / "candidate"
            await asyncio.to_thread(
                shutil.copytree,
                workspace_path,
                scratch,
                ignore=shutil.ignore_patterns(".git", ".swarm", "__pycache__", ".pytest_cache"),
            )
            for name in HARNESS_FILES:
                shutil.copyfile(TRUSTED_HARNESS / name, scratch / name)
            skipped = subprocess.CompletedProcess(list(UNIT_COMMAND), 0, "", "")
            unit = await self._run(list(UNIT_COMMAND), scratch) if unit_tests else skipped
            if unit.returncode != 0:
                return unit, {}
            probes = {
                key: await self._run(self._probe_command(key), scratch)
                for key in predicate_keys
            }
            return unit, probes

    @staticmethod
    def _probe_command(predicate_key: str) -> list[str]:
        return [
            sys.executable,
            "probe.py",
            "--predicate",
            predicate_key,
            "--threads",
            "4",
            "--iterations",
            "8",
        ]

    @staticmethod
    def _display_probe_command(predicate_key: str) -> list[str]:
        return [
            "python",
            "probe.py",
            "--predicate",
            predicate_key,
            "--threads",
            "4",
            "--iterations",
            "8",
        ]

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

    @staticmethod
    def _is_reproduced_counterexample(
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
        thread_count = result.get("thread_count")
        iterations = result.get("iterations")
        expected_total = result.get("expected_total")
        actual_total = result.get("actual_total")
        return (
            result.get("predicate") == predicate_key
            and result.get("atomic") is False
            and isinstance(thread_count, int)
            and isinstance(iterations, int)
            and expected_total == thread_count * iterations
            and isinstance(actual_total, int)
            and actual_total < expected_total
        )
