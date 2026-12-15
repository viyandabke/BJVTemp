"""L13: the live orchestrator's evaluator is the evals-owned one, with evals verification rules."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import evals.runtime_adapter as runtime_adapter
from engine.models import Candidate, CandidateStatus
from engine.ports import Evaluator, Workspace
from evals.evidence import resolve_artifact
from evals.runtime_adapter import EvalsKVEvaluator

ROOT = Path(__file__).resolve().parents[2]


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _seed(tmp_path: Path, transform=None) -> tuple[Candidate, Workspace]:
    root = tmp_path / "candidate"
    shutil.copytree(ROOT / "workloads" / "kvstore", root, ignore=shutil.ignore_patterns("__pycache__"))
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "seed")
    base = _git(root, "rev-parse", "HEAD")
    if transform:
        path = root / "kvstore.py"
        path.write_text(transform(path.read_text()))
        _git(root, "commit", "-qam", "agent change")
    sha = _git(root, "rev-parse", "HEAD")
    candidate = Candidate(
        id="cand-l13", run_id="run-l13", team_id="team-infra", goal_version=1,
        snapshot_id=f"git:{sha}", status=CandidateStatus.EVALUATING, agent_id="agent-l13",
    )
    return candidate, Workspace(id="ws-l13", candidate_id=candidate.id, path=root, branch="main", base_ref=base)


async def _seed_discovery(tmp_path: Path, evaluator: EvalsKVEvaluator | None = None):
    candidate, workspace = _seed(tmp_path)
    result = await (evaluator or EvalsKVEvaluator(timeout_seconds=20)).evaluate(candidate, workspace)
    [discovery] = result.discoveries
    return candidate, workspace, result, discovery


def test_runtime_composition_uses_evals_evaluator() -> None:
    from engine.runtime.evaluator_adapter import InterimKVEvaluator

    assert isinstance(EvalsKVEvaluator(), Evaluator)
    assert InterimKVEvaluator is EvalsKVEvaluator  # retired module is only an alias
    assert "EvalsKVEvaluator(" in (ROOT / "scripts" / "demo_run.py").read_text()


@pytest.mark.asyncio
async def test_seed_discovery_is_artifact_backed_and_verifies_statelessly(tmp_path: Path) -> None:
    candidate, _, result, discovery = await _seed_discovery(tmp_path)
    assert result.evaluator_id == runtime_adapter.EVALUATOR_ID
    assert discovery.contradicted_assumption.key == "kv.batch_write.atomic"
    assert discovery.evidence[0].source_ref.startswith("artifact:runtime-counterexamples/")
    # A different evaluator instance (e.g. after a server restart) verifies from the artifact alone.
    report = await EvalsKVEvaluator(timeout_seconds=20).verify_constraint_report(discovery)
    assert report.verified, report.reasons
    assert "reference fix passes" in report.reasons[-1]


@pytest.mark.asyncio
async def test_candidate_code_never_sees_host_secrets(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "fake-canary-value-not-a-key")
    candidate, workspace = _seed(
        tmp_path,
        lambda s: s.replace(
            "import threading\n",
            "import os\nimport threading\nassert 'LLM_API_KEY' not in os.environ, 'host secret leaked'\n",
        ),
    )
    result = await EvalsKVEvaluator(timeout_seconds=20).evaluate(candidate, workspace)
    assert result.metrics["unit_tests_passed"] == 1.0
    assert [d.contradicted_assumption.key for d in result.discoveries] == ["kv.batch_write.atomic"]


@pytest.mark.asyncio
async def test_tampered_evidence_is_rejected(tmp_path: Path) -> None:
    _, _, _, discovery = await _seed_discovery(tmp_path)
    path = resolve_artifact(discovery.evidence[0].source_ref)
    payload = json.loads(path.read_text())
    payload["counterexample"]["actual_total"] = 1
    path.write_text(json.dumps(payload))
    report = await EvalsKVEvaluator(timeout_seconds=20).verify_constraint_report(discovery)
    assert not report.verified and "tampered" in report.reasons[-1]


@pytest.mark.asyncio
async def test_scope_outside_this_evaluator_is_rejected(tmp_path: Path) -> None:
    _, _, _, discovery = await _seed_discovery(tmp_path)
    evaluator = EvalsKVEvaluator(timeout_seconds=20)
    for update, reason in (
        ({"environment_fingerprint": "other-env"}, "environment"),
        ({"evaluator_version": "3"}, "evaluator version"),
        ({"repository_id": "other-repo"}, "repository"),
    ):
        moved = discovery.model_copy(update={"applicability": discovery.applicability.model_copy(update=update)})
        report = await evaluator.verify_constraint_report(moved)
        assert not report.verified and reason in report.reasons[-1]


@pytest.mark.asyncio
async def test_staged_edit_after_capture_is_drift(tmp_path: Path) -> None:
    _, workspace, _, discovery = await _seed_discovery(tmp_path)
    (workspace.path / "kvstore.py").write_text("# rewritten after evidence capture\n")
    _git(workspace.path, "add", "kvstore.py")
    report = await EvalsKVEvaluator(timeout_seconds=20).verify_constraint_report(discovery)
    assert not report.verified and "drifted" in report.reasons[-1]


@pytest.mark.asyncio
async def test_failing_reference_control_blocks_verification(tmp_path: Path, monkeypatch) -> None:
    _, _, _, discovery = await _seed_discovery(tmp_path)
    # If the "known good" control also fails, the check itself is suspect: never verify.
    # (Swapping the reference fix changes the fingerprint, so build the evaluator first.)
    evaluator = EvalsKVEvaluator(timeout_seconds=20)
    monkeypatch.setattr(runtime_adapter, "REFERENCE_FIX", ROOT / "workloads" / "kvstore")
    monkeypatch.setattr(runtime_adapter, "_CONTROL_PASSED", set())
    report = await evaluator.verify_constraint_report(discovery)
    assert not report.verified and "discriminating control" in report.reasons[-1]


@pytest.mark.asyncio
async def test_crashing_operation_is_an_error_not_a_counterexample(tmp_path: Path) -> None:
    candidate, workspace = _seed(
        tmp_path,
        lambda s: s.replace(
            "def increment(self, key: str, delta: int = 1) -> int:\n        with self._lock:",
            'def increment(self, key: str, delta: int = 1) -> int:\n        if key == "counter":\n'
            '            raise RuntimeError("crash")\n        with self._lock:',
        ),
    )
    result = await EvalsKVEvaluator(timeout_seconds=20).evaluate(candidate, workspace)
    assert result.outcome.value == "error" and result.discoveries == []
