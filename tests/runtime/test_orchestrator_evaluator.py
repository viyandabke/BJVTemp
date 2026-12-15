from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from engine.models import Candidate, CandidateStatus, DiscoveryStatus
from engine.ports import Evaluator, Workspace
from engine.runtime.evaluator_adapter import InterimKVEvaluator


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _seed_workspace(tmp_path: Path) -> tuple[Candidate, Workspace]:
    source = Path(__file__).parents[2] / "workloads" / "kvstore"
    root = tmp_path / "candidate"
    shutil.copytree(source, root, ignore=shutil.ignore_patterns("__pycache__"))
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "seed")
    sha = _git(root, "rev-parse", "HEAD")
    candidate = Candidate(
        id="candidate-infra",
        run_id="run-1",
        team_id="team-infra",
        goal_version=1,
        snapshot_id=f"git:{sha}",
        status=CandidateStatus.EVALUATING,
        agent_id="agent-infra",
    )
    workspace = Workspace(
        id="workspace-infra",
        candidate_id=candidate.id,
        path=root,
        branch="main",
        base_ref=sha,
    )
    return candidate, workspace


def test_interim_evaluator_implements_port() -> None:
    assert isinstance(InterimKVEvaluator(), Evaluator)


@pytest.mark.asyncio
async def test_reproducible_probe_failure_proposes_scoped_negative_discovery(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    evaluator = InterimKVEvaluator(
        tenant_id="tenant-1",
        project_id="project-1",
        repository_id="repo-1",
        timeout_seconds=10,
    )

    result = await evaluator.evaluate(candidate, workspace)

    assert result.outcome.value == "failed"
    assert len(result.discoveries) == 1
    discovery = result.discoveries[0]
    assert discovery.status == DiscoveryStatus.PROPOSED
    assert discovery.contradicted_assumption is not None
    assert discovery.contradicted_assumption.key == "kv.batch_write.atomic"
    assert discovery.contradicted_assumption.operator == "eq"
    assert discovery.contradicted_assumption.expected_value is True
    assert discovery.applicability.snapshot_id == candidate.snapshot_id
    assert discovery.applicability.tenant_id == "tenant-1"
    assert discovery.applicability.project_id == "project-1"
    assert discovery.evidence[0].snapshot_id == candidate.snapshot_id
    assert discovery.evidence[0].checksum == hashlib.sha256(
        discovery.evidence[0].summary.encode("utf-8")
    ).hexdigest()
    assert "expected_total" in discovery.evidence[0].summary


@pytest.mark.asyncio
async def test_verify_constraint_reruns_probe_at_unchanged_snapshot(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    evaluator = InterimKVEvaluator(timeout_seconds=10)
    result = await evaluator.evaluate(candidate, workspace)

    assert await evaluator.verify_constraint(result.discoveries[0]) is True


@pytest.mark.asyncio
async def test_verify_constraint_rejects_workspace_drift(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    evaluator = InterimKVEvaluator(timeout_seconds=10)
    result = await evaluator.evaluate(candidate, workspace)
    (workspace.path / "kvstore.py").write_text("# changed after evidence capture\n")

    assert await evaluator.verify_constraint(result.discoveries[0]) is False


@pytest.mark.asyncio
async def test_fixed_atomic_batch_write_passes_without_discovery(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    path = workspace.path / "kvstore.py"
    source = path.read_text()
    source = source.replace(
        "with self._lock:\n            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}\n        time.sleep(0)\n        with self._lock:\n            self._data.update(revised)",
        "with self._lock:\n            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}\n            self._data.update(revised)",
    )
    path.write_text(source)
    _git(workspace.path, "add", "-A")
    _git(workspace.path, "commit", "-q", "-m", "fix")
    sha = _git(workspace.path, "rev-parse", "HEAD")
    candidate = candidate.model_copy(update={"snapshot_id": f"git:{sha}"})

    result = await InterimKVEvaluator(timeout_seconds=10).evaluate(candidate, workspace)

    assert result.outcome.value == "passed"
    assert result.discoveries == []


def _commit_kvstore(candidate, workspace, transform):
    path = workspace.path / "kvstore.py"
    path.write_text(transform(path.read_text()))
    _git(workspace.path, "add", "-A")
    _git(workspace.path, "commit", "-q", "-m", "agent change")
    sha = _git(workspace.path, "rev-parse", "HEAD")
    return candidate.model_copy(update={"snapshot_id": f"git:{sha}"})


@pytest.mark.asyncio
async def test_agent_tampered_probe_and_tests_are_ignored(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    (workspace.path / "probe.py").write_text("raise SystemExit(0)\n")
    (workspace.path / "test_contract.py").write_text("def test_ok():\n    pass\n")
    _git(workspace.path, "add", "-A")
    _git(workspace.path, "commit", "-q", "-m", "tamper")
    sha = _git(workspace.path, "rev-parse", "HEAD")
    candidate = candidate.model_copy(update={"snapshot_id": f"git:{sha}"})

    evaluator = InterimKVEvaluator(timeout_seconds=10)
    result = await evaluator.evaluate(candidate, workspace)

    assert result.outcome.value == "failed"
    assert len(result.discoveries) == 1
    assert await evaluator.verify_constraint(result.discoveries[0]) is True


@pytest.mark.asyncio
async def test_fix_that_keeps_yield_inside_lock_passes(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    candidate = _commit_kvstore(
        candidate,
        workspace,
        lambda s: s.replace(
            "with self._lock:\n            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}\n        time.sleep(0)\n        with self._lock:\n            self._data.update(revised)",
            "with self._lock:\n            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}\n            time.sleep(0)\n            self._data.update(revised)",
        ),
    )

    result = await InterimKVEvaluator(timeout_seconds=20).evaluate(candidate, workspace)

    assert result.outcome.value == "passed"
    assert result.discoveries == []


@pytest.mark.asyncio
async def test_fix_that_drops_the_time_import_passes(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    candidate = _commit_kvstore(
        candidate,
        workspace,
        lambda s: s.replace("import time\n", "").replace(
            "with self._lock:\n            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}\n        time.sleep(0)\n        with self._lock:\n            self._data.update(revised)",
            "with self._lock:\n            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}\n            self._data.update(revised)",
        ),
    )
    result = await InterimKVEvaluator(timeout_seconds=10).evaluate(candidate, workspace)
    assert result.outcome.value == "passed"
