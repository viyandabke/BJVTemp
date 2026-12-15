"""Interim deterministic evaluator adapter; replaced when ``evals.api`` lands.

Commands are fixed argument arrays, never shell strings. The adapter records
the workspace and Git snapshot used for each proposed discovery, then refuses
hard verification if tracked files or HEAD have changed before the rerun.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import platform
import subprocess
import sys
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
EVALUATOR_VERSION = "1"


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
        self.environment_fingerprint = (
            f"{platform.system().lower()}-{platform.machine().lower()}-py"
            f"{sys.version_info.major}.{sys.version_info.minor}"
        )
        self._snapshots: dict[str, _RecordedSnapshot] = {}

    async def evaluate(self, candidate, workspace: Workspace) -> EvaluationResult:
        unit = await self._run([sys.executable, "-m", "pytest", "-q", "test_contract.py"], workspace.path)
        if unit.returncode != 0:
            return self._result(candidate.id, EvaluationOutcome.FAILED, [], [])

        probe = await self._run(
            [sys.executable, "probe.py", "--threads", "4", "--iterations", "8"],
            workspace.path,
        )
        summary = (probe.stdout + probe.stderr).strip()[-2000:]
        if probe.returncode == 0:
            return self._result(candidate.id, EvaluationOutcome.PASSED, [], [])

        if not self._is_reproduced_counterexample(probe.returncode, summary):
            return self._result(candidate.id, EvaluationOutcome.ERROR, [], [])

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
            component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id="kvstore.batch_write")],
        )
        evidence = Evidence(
            id=f"evidence-{uuid4().hex}",
            kind=EvidenceKind.TEST_RESULT,
            source_ref="command:python probe.py --threads 4 --iterations 8",
            snapshot_id=candidate.snapshot_id,
            environment_fingerprint=self.environment_fingerprint,
            captured_at=datetime.now(UTC),
            summary=summary,
            checksum=hashlib.sha256(summary.encode("utf-8")).hexdigest(),
        )
        assumption = Assumption(
            id=f"assumption-{uuid4().hex}",
            key="kv.batch_write.atomic",
            operator="eq",
            expected_value=True,
            applicability=scope,
        )
        discovery = Discovery(
            id=f"discovery-{uuid4().hex}",
            kind=DiscoveryKind.NEGATIVE,
            status=DiscoveryStatus.PROPOSED,
            summary="Deterministic lost update disproves atomic batch_write",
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
        return self._result(candidate.id, EvaluationOutcome.FAILED, [evidence], [discovery])

    async def verify_constraint(self, discovery: Discovery) -> bool:
        if (
            discovery.kind != DiscoveryKind.NEGATIVE
            or discovery.status != DiscoveryStatus.PROPOSED
            or discovery.contradicted_assumption is None
            or discovery.contradicted_assumption.key != "kv.batch_write.atomic"
            or not discovery.evidence
        ):
            return False
        recorded = self._snapshots.get(discovery.id)
        if recorded is None or not await self._matches_snapshot(recorded):
            return False
        probe = await self._run(
            [sys.executable, "probe.py", "--threads", "4", "--iterations", "8"],
            recorded.workspace_path,
        )
        summary = (probe.stdout + probe.stderr).strip()[-2000:]
        return self._is_reproduced_counterexample(probe.returncode, summary)

    def _result(self, candidate_id, outcome, evidence, discoveries) -> EvaluationResult:
        return EvaluationResult(
            id=f"evaluation-{uuid4().hex}",
            candidate_id=candidate_id,
            evaluator_id=EVALUATOR_ID,
            evaluator_version=EVALUATOR_VERSION,
            environment_fingerprint=self.environment_fingerprint,
            outcome=outcome,
            metrics={"unit_tests_passed": 1.0 if outcome != EvaluationOutcome.ERROR else 0.0},
            evidence=evidence,
            discoveries=discoveries,
        )

    async def _matches_snapshot(self, recorded: _RecordedSnapshot) -> bool:
        head = await self._run(["git", "rev-parse", "HEAD"], recorded.workspace_path)
        diff = await self._run(["git", "diff", "--quiet", "--"], recorded.workspace_path)
        return head.returncode == 0 and head.stdout.strip() == recorded.commit_sha and diff.returncode == 0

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
    def _is_reproduced_counterexample(returncode: int, summary: str) -> bool:
        if returncode != 1:
            return False
        try:
            result = json.loads(summary.splitlines()[-1])
        except (json.JSONDecodeError, IndexError):
            return False
        return (
            result.get("atomic") is False
            and result.get("expected_total") == 32
            and result.get("actual_total") == 8
        )
