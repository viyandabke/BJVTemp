"""Evals-grade ``Evaluator`` for the live orchestrator's ``workloads/kvstore`` runs.

Drop-in for ``engine.runtime.evaluator_adapter.InterimKVEvaluator``: same
constructor, same predicate registry, same outcome rule (D-017: a candidate
FAILS only if unit tests fail or a predicate it *declared* is contradicted;
other contradictions are still emitted as proposed discoveries). It adds the
verification rules the ``concurrent_kv`` ladder tests:

- Candidate code runs with a scrubbed environment (no host secrets such as
  ``LLM_API_KEY``), ``-s -E`` and a timeout, against a scratch copy whose
  harness files are overwritten with the trusted originals. Not a sandbox.
- Evidence is a checksummed artifact (probe JSON, commit, workspace, scope),
  so verification is stateless, survives restarts and detects tampering.
- ``verify_constraint`` requires: a registered predicate in the registered
  form, a scope matching this evaluator (repository, environment fingerprint,
  evaluator version), intact in-scope evidence, an unchanged snapshot (HEAD
  and no tracked edits), the *same* counterexample on rerun, and the
  discriminating control: the same probe must PASS on the evals-owned
  reference fix, otherwise the check itself is suspect.

LLMs propose; this module decides. A reproduced counterexample is scoped to
one snapshot, environment and evaluator version, never a general proof.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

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
    ResourceKind,
    ResourceRef,
)

from .evidence import load_verified_artifact, write_artifact

REPO_ROOT = Path(__file__).resolve().parents[1]
TRUSTED_HARNESS = REPO_ROOT / "workloads" / "kvstore"
REFERENCE_FIX = REPO_ROOT / "fixtures" / "workloads" / "kvstore_runtime" / "reference_fix"
HARNESS_FILES = ("predicates.json", "probe.py", "test_contract.py")
EVALUATOR_ID = "evals.kvstore_runtime"
EVALUATOR_VERSION = "evals-1.0.0"
PROBE_THREADS = 4
PROBE_ITERATIONS = 8
_IGNORE = shutil.ignore_patterns(".git", ".swarm", ".swarm-meta", "__pycache__", ".pytest_cache")

_CONTROL_PASSED: set[tuple[str, str]] = set()

__all__ = ["EvalsKVEvaluator", "VerificationReport", "EVALUATOR_ID", "EVALUATOR_VERSION"]


@dataclass(frozen=True)
class _Predicate:
    key: str
    description: str
    component: str


@dataclass
class VerificationReport:
    verified: bool
    reasons: list[str] = field(default_factory=list)


def _sanitized_env() -> dict[str, str]:
    """Candidate code never sees host secrets: only a minimal allowlisted environment."""

    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
        "HOME": tempfile.gettempdir(),
    }


def _harness_digest() -> str:
    digest = hashlib.sha256()
    for directory, names in ((TRUSTED_HARNESS, HARNESS_FILES), (REFERENCE_FIX, ("kvstore.py",))):
        for name in names:
            digest.update(name.encode())
            digest.update((directory / name).read_bytes())
    return digest.hexdigest()[:16]


class EvalsKVEvaluator:
    """Implements ``engine.ports.Evaluator`` with the evals verification rules."""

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
        self.evaluator_id = EVALUATOR_ID
        self.evaluator_version = EVALUATOR_VERSION
        self.environment_fingerprint = (
            f"{platform.system().lower()}-{platform.machine().lower()}-py"
            f"{sys.version_info.major}.{sys.version_info.minor}-harness:{_harness_digest()}"
        )
        registry = json.loads((TRUSTED_HARNESS / "predicates.json").read_text())
        self._predicates = tuple(_Predicate(**item) for item in registry["predicates"])
        self._by_key = {predicate.key: predicate for predicate in self._predicates}

    # ------------------------------------------------------------------ evaluate
    async def evaluate(self, candidate: Candidate, workspace) -> EvaluationResult:
        unit, probes = await self._run_trusted(Path(workspace.path), tuple(self._by_key), unit_tests=True)
        if unit.returncode != 0:
            return self._result(candidate.id, EvaluationOutcome.FAILED, [], [], unit_ok=False)

        commit = await self._head(Path(workspace.path))
        evidence: list[Evidence] = []
        discoveries: list[Discovery] = []
        for predicate in self._predicates:
            probe = probes[predicate.key]
            if probe.returncode == 0:
                continue
            parsed = self._counterexample(predicate.key, probe)
            if parsed is None:
                return self._result(candidate.id, EvaluationOutcome.ERROR, [], [], unit_ok=True)
            item, discovery = self._build_discovery(candidate, workspace, predicate, parsed, commit)
            evidence.append(item)
            discoveries.append(discovery)

        declared = {assumption.key for assumption in candidate.assumptions}
        contradicted = {d.contradicted_assumption.key for d in discoveries if d.contradicted_assumption}
        outcome = EvaluationOutcome.FAILED if declared & contradicted else EvaluationOutcome.PASSED
        return self._result(candidate.id, outcome, evidence, discoveries, unit_ok=True)

    # ------------------------------------------------------------------ verify
    async def verify_constraint(self, discovery: Discovery) -> bool:
        return (await self.verify_constraint_report(discovery)).verified

    async def verify_constraint_report(self, discovery: Discovery) -> VerificationReport:
        reasons: list[str] = []

        def reject(reason: str) -> VerificationReport:
            reasons.append(reason)
            return VerificationReport(False, reasons)

        predicate = discovery.contradicted_assumption
        scope = discovery.applicability
        if discovery.kind is not DiscoveryKind.NEGATIVE:
            return reject("only negative discoveries can be verified as constraints")
        if discovery.status is not DiscoveryStatus.PROPOSED:
            return reject(f"discovery is {discovery.status.value}, not proposed")
        if predicate is None or predicate.key not in self._by_key:
            return reject("contradicted predicate is not in the trusted registry")
        if predicate.operator != "eq" or predicate.expected_value is not True:
            return reject("contradicted predicate does not match the registered form (eq true)")
        if not discovery.evidence:
            return reject("no evidence references")
        if scope.repository_id != self.repository_id:
            return reject(f"repository {scope.repository_id!r} is not {self.repository_id!r}")
        if scope.environment_fingerprint != self.environment_fingerprint:
            return reject("environment fingerprint does not match this evaluator")
        if scope.evaluator_version != EVALUATOR_VERSION:
            return reject(f"evaluator version {scope.evaluator_version!r} is not {EVALUATOR_VERSION!r}")

        record: dict[str, Any] | None = None
        for item in discovery.evidence:
            if item.environment_fingerprint != self.environment_fingerprint:
                continue
            payload = load_verified_artifact(item.source_ref, item.checksum)
            if (
                payload
                and payload.get("predicate") == predicate.key
                and payload.get("snapshot_id") == item.snapshot_id
                and payload.get("scope_snapshot_id") == scope.snapshot_id
            ):
                record = payload
                break
        if record is None:
            return reject("no intact, in-scope evidence artifact (missing, tampered, or mismatched)")

        workspace = Path(record["workspace_path"])
        if not workspace.is_dir():
            return reject("recorded workspace no longer exists")
        if not await self._unchanged(workspace, record["commit_sha"]):
            return reject("workspace drifted from the recorded snapshot (HEAD or tracked files changed)")

        (_, target), control_passes = await asyncio.gather(
            self._run_trusted(workspace, (predicate.key,), unit_tests=False),
            self._control_passes(predicate.key),
        )
        rerun = self._counterexample(predicate.key, target[predicate.key])
        if rerun is None:
            return reject("counterexample did not reproduce on the recorded snapshot")
        if rerun != record["counterexample"]:
            return reject("reproduced counterexample differs from recorded evidence")
        if not control_passes:
            return reject("discriminating control (reference fix) also fails; the check itself is suspect")

        reasons.append(
            f"{predicate.key} contradicted on {record['snapshot_id']}; reproduced with the same totals; "
            "reference fix passes the same probe"
        )
        return VerificationReport(True, reasons)

    # ------------------------------------------------------------------ helpers
    async def _control_passes(self, key: str) -> bool:
        """Probe the evals-owned reference fix. The trusted probe and the reference fix
        are immutable for a given harness digest, so a passing result is cached."""

        cache_key = (self.environment_fingerprint, key)
        if cache_key not in _CONTROL_PASSED:
            _, control = await self._run_trusted(REFERENCE_FIX, (key,), unit_tests=False)
            if control[key].returncode != 0:
                return False
            _CONTROL_PASSED.add(cache_key)
        return True

    def _build_discovery(self, candidate, workspace, predicate: _Predicate, parsed: dict, commit: str):
        scope = ApplicabilityScope(
            tenant_id=self.tenant_id,
            project_id=self.project_id,
            repository_id=self.repository_id,
            goal_version=candidate.goal_version,
            # Observed on the candidate snapshot; applicability starts at the common
            # base so siblings that still contain the seeded component can be checked.
            snapshot_id=f"git:{workspace.base_ref.removeprefix('git:')}",
            environment_fingerprint=self.environment_fingerprint,
            evaluator_version=EVALUATOR_VERSION,
            component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id=predicate.component)],
        )
        source_ref, checksum = write_artifact(
            "runtime-counterexamples",
            {
                "evaluator_id": EVALUATOR_ID,
                "evaluator_version": EVALUATOR_VERSION,
                "environment_fingerprint": self.environment_fingerprint,
                "predicate": predicate.key,
                "candidate_id": candidate.id,
                "snapshot_id": candidate.snapshot_id,
                "scope_snapshot_id": scope.snapshot_id,
                "commit_sha": commit,
                "workspace_path": str(Path(workspace.path).resolve()),
                "command": self._probe_display(predicate.key),
                "counterexample": parsed,
                "synthetic_workload": True,
            },
        )
        evidence = Evidence(
            id=f"evidence-{uuid4().hex}",
            kind=EvidenceKind.TEST_RESULT,
            source_ref=source_ref,
            snapshot_id=candidate.snapshot_id,
            environment_fingerprint=self.environment_fingerprint,
            captured_at=datetime.now(UTC),
            summary=(
                f"{' '.join(self._probe_display(predicate.key))}: expected_total="
                f"{parsed['expected_total']} actual_total={parsed['actual_total']}"
            ),
            checksum=checksum,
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
            summary=(
                f"Deterministic counterexample contradicts {predicate.key} on {candidate.snapshot_id} "
                f"(expected {parsed['expected_total']}, observed {parsed['actual_total']}); "
                "scoped to this snapshot lineage, environment and evaluator version"
            ),
            applicability=scope,
            evidence=[evidence],
            discovered_by=ResourceRef(
                kind=ResourceKind.AGENT, id=candidate.agent_id or f"evaluator-for-{candidate.id}"
            ),
            contradicted_assumption=assumption,
            confidence=1.0,
        )
        return evidence, discovery

    def _result(self, candidate_id, outcome, evidence, discoveries, *, unit_ok: bool) -> EvaluationResult:
        return EvaluationResult(
            id=f"evaluation-{uuid4().hex}",
            candidate_id=candidate_id,
            evaluator_id=EVALUATOR_ID,
            evaluator_version=EVALUATOR_VERSION,
            environment_fingerprint=self.environment_fingerprint,
            outcome=outcome,
            metrics={"unit_tests_passed": 1.0 if unit_ok else 0.0},
            evidence=evidence,
            discoveries=discoveries,
        )

    @staticmethod
    def _counterexample(key: str, probe: subprocess.CompletedProcess[str]) -> dict | None:
        # A crash in a worker thread (traceback on stderr) is an error, not a lost update.
        if probe.returncode != 1 or probe.stderr.strip():
            return None
        try:
            result = json.loads(probe.stdout.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError):
            return None
        threads, iterations = result.get("thread_count"), result.get("iterations")
        expected, actual = result.get("expected_total"), result.get("actual_total")
        valid = (
            result.get("predicate") == key
            and result.get("atomic") is False
            and threads == PROBE_THREADS
            and iterations == PROBE_ITERATIONS
            and expected == threads * iterations
            and isinstance(actual, int)
            and 0 < actual < expected
        )
        if not valid:
            return None
        return {"expected_total": expected, "actual_total": actual, "thread_count": threads, "iterations": iterations}

    @staticmethod
    def _probe_display(key: str) -> list[str]:
        return [
            "python", "probe.py", "--predicate", key,
            "--threads", str(PROBE_THREADS), "--iterations", str(PROBE_ITERATIONS),
        ]

    async def _head(self, path: Path) -> str:
        head = await self._run(["git", "rev-parse", "HEAD"], path, env=None)
        return head.stdout.strip() if head.returncode == 0 else ""

    async def _unchanged(self, path: Path, commit: str) -> bool:
        if not commit:
            return False
        head = await self._head(path)
        diff = await self._run(["git", "diff", "--quiet", "HEAD", "--"], path, env=None)
        return head == commit and diff.returncode == 0

    async def _run_trusted(self, source: Path, keys: tuple[str, ...], *, unit_tests: bool):
        """Run the trusted harness against a scratch copy of ``source``."""

        with tempfile.TemporaryDirectory(prefix="evals-kv-") as tmp:
            scratch = Path(tmp) / "candidate"
            await asyncio.to_thread(shutil.copytree, source, scratch, ignore=_IGNORE)
            for name in HARNESS_FILES:
                shutil.copyfile(TRUSTED_HARNESS / name, scratch / name)
            env = _sanitized_env()
            unit = subprocess.CompletedProcess([], 0, "", "")
            if unit_tests:
                unit = await self._run(
                    [sys.executable, "-s", "-E", "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_contract.py"],
                    scratch,
                    env=env,
                )
                if unit.returncode != 0:
                    return unit, {}
            probes = {}
            for key in keys:
                command = [sys.executable, "-s", "-E", *self._probe_display(key)[1:]]
                probes[key] = await self._run(command, scratch, env=env)
            return unit, probes

    async def _run(self, command: list[str], cwd: Path, *, env: dict[str, str] | None):
        if env is None:  # trusted git calls: minimal env, no prompts
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}

        def invoke() -> subprocess.CompletedProcess[str]:
            try:
                return subprocess.run(
                    command, cwd=cwd, env=env, capture_output=True, text=True,
                    timeout=self.timeout_seconds, check=False,
                )
            except subprocess.TimeoutExpired as exc:
                return subprocess.CompletedProcess(command, 124, exc.stdout or "", exc.stderr or "timed out")

        return await asyncio.to_thread(invoke)
