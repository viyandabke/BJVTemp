from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from engine.models import (
    ApplicabilityScope,
    Assumption,
    Candidate,
    CandidateStatus,
    DiscoveryStatus,
    ResourceKind,
)
from engine.ports import Evaluator, Workspace
from evals.evidence import load_verified_artifact
from evals.runtime_adapter import EvalsKVEvaluator
from engine.runtime.evaluator_adapter import InterimKVEvaluator
from engine.runtime.workload import load_workload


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


def _declaring(candidate: Candidate, predicate: str) -> Candidate:
    assumption = Assumption(
        id=f"assumption-{predicate}",
        key=predicate,
        operator="eq",
        expected_value=True,
        applicability=ApplicabilityScope(
            tenant_id="local-tenant",
            project_id="local-project",
            repository_id="kvstore-seed",
            goal_version=candidate.goal_version,
            snapshot_id=candidate.snapshot_id,
        ),
    )
    return candidate.model_copy(update={"assumptions": [assumption]})


def test_evals_evaluator_implements_port() -> None:
    assert isinstance(EvalsKVEvaluator(), Evaluator)


@pytest.mark.asyncio
async def test_slug_evaluator_reproduces_idempotence_counterexample(tmp_path: Path) -> None:
    spec = load_workload("slug")
    root = tmp_path / "slug-candidate"
    spec.seed(root)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "seed")
    sha = _git(root, "rev-parse", "HEAD")
    candidate = Candidate(
        id="candidate-slug", run_id="run-slug", team_id="team-api", goal_version=1,
        snapshot_id=f"git:{sha}", status=CandidateStatus.EVALUATING, agent_id="agent-slug",
    )
    candidate = _declaring(candidate, "slug.idempotent")
    workspace = Workspace(
        id="workspace-slug", candidate_id=candidate.id, path=root, branch="main", base_ref=sha,
    )
    evaluator = InterimKVEvaluator(workload=spec, timeout_seconds=10)

    result = await evaluator.evaluate(candidate, workspace)
    discovery = next(d for d in result.discoveries if d.contradicted_assumption.key == "slug.idempotent")

    assert await evaluator.verify_constraint(discovery) is True


def test_interim_evaluator_implements_port() -> None:
    assert isinstance(InterimKVEvaluator(), Evaluator)


@pytest.mark.asyncio
async def test_probe_uses_last_stdout_json_even_with_stderr(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    candidate = _declaring(candidate, "kv.batch_write.atomic")

    class NoisyProbeEvaluator(InterimKVEvaluator):
        async def _run_trusted(self, workspace_path, *, unit_tests, predicate_keys):
            unit = subprocess.CompletedProcess(["pytest"], 0, "", "")
            probes = {}
            for key in predicate_keys:
                holds = key != "kv.batch_write.atomic"
                payload = {
                    "predicate": key, "holds": holds, "atomic": holds,
                    "thread_count": 4, "iterations": 8, "expected_total": 32,
                    "actual_total": 32 if holds else 8,
                }
                probes[key] = subprocess.CompletedProcess(
                    ["probe"], 0 if holds else 1, json.dumps(payload) + "\n", "diagnostic warning\n"
                )
            return unit, probes

    result = await NoisyProbeEvaluator(timeout_seconds=10).evaluate(candidate, workspace)

    assert [d.contradicted_assumption.key for d in result.discoveries] == ["kv.batch_write.atomic"]
    assert result.evaluator_id == "interim-kv-atomicity"


@pytest.mark.asyncio
async def test_reproducible_probe_failure_proposes_scoped_negative_discovery(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    evaluator = EvalsKVEvaluator(
        tenant_id="tenant-1",
        project_id="project-1",
        repository_id="repo-1",
        timeout_seconds=10,
    )

    result = await evaluator.evaluate(candidate, workspace)

    assert result.outcome.value == "passed"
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
    assert [(ref.kind, ref.id) for ref in discovery.applicability.component_refs] == [
        (ResourceKind.COMPONENT, "kvstore.batch_write")
    ]
    assert discovery.evidence[0].snapshot_id == candidate.snapshot_id
    # Evidence is a checksummed evals artifact recording the exact trusted probe command.
    artifact = load_verified_artifact(discovery.evidence[0].source_ref, discovery.evidence[0].checksum)
    assert artifact is not None
    assert artifact["command"][1:] == [
        "probe.py", "--predicate", "kv.batch_write.atomic", "--threads", "4", "--iterations", "8"
    ]
    assert artifact["counterexample"] == {
        "expected_total": 32, "actual_total": 8, "thread_count": 4, "iterations": 8
    }
    assert "expected_total" in discovery.evidence[0].summary


@pytest.mark.asyncio
async def test_verify_constraint_reruns_probe_at_unchanged_snapshot(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    evaluator = EvalsKVEvaluator(timeout_seconds=10)
    result = await evaluator.evaluate(candidate, workspace)

    assert await evaluator.verify_constraint(result.discoveries[0]) is True


@pytest.mark.asyncio
async def test_verify_constraint_rejects_workspace_drift(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    evaluator = EvalsKVEvaluator(timeout_seconds=10)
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

    result = await EvalsKVEvaluator(timeout_seconds=10).evaluate(candidate, workspace)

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

    evaluator = EvalsKVEvaluator(timeout_seconds=10)
    result = await evaluator.evaluate(candidate, workspace)

    assert result.outcome.value == "passed"
    assert len(result.discoveries) == 1
    assert await evaluator.verify_constraint(result.discoveries[0]) is True


@pytest.mark.asyncio
async def test_agent_tampered_predicate_registry_is_ignored(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    (workspace.path / "predicates.json").write_text('{"predicates": []}\n')
    _git(workspace.path, "add", "-A")
    _git(workspace.path, "commit", "-q", "-m", "tamper registry")
    sha = _git(workspace.path, "rev-parse", "HEAD")
    candidate = candidate.model_copy(update={"snapshot_id": f"git:{sha}"})

    result = await EvalsKVEvaluator(timeout_seconds=10).evaluate(candidate, workspace)

    assert [
        discovery.contradicted_assumption.key for discovery in result.discoveries
    ] == ["kv.batch_write.atomic"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("declared_predicate", "expected_outcome"),
    [
        ("kv.increment.atomic", "passed"),
        ("kv.batch_write.atomic", "failed"),
    ],
)
async def test_candidate_outcome_depends_on_its_declared_predicate(
    tmp_path: Path,
    declared_predicate: str,
    expected_outcome: str,
) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    candidate = _declaring(candidate, declared_predicate)

    result = await EvalsKVEvaluator(timeout_seconds=10).evaluate(candidate, workspace)

    assert result.outcome.value == expected_outcome
    assert [
        discovery.contradicted_assumption.key for discovery in result.discoveries
    ] == ["kv.batch_write.atomic"]


@pytest.mark.asyncio
async def test_non_atomic_increment_proposes_verifiable_increment_discovery(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    candidate = _commit_kvstore(
        candidate,
        workspace,
        lambda source: source.replace(
            "with self._lock:\n            value = self._data.get(key, 0) + delta\n            self._data[key] = value\n            return value",
            "with self._lock:\n            value = self._data.get(key, 0) + delta\n        time.sleep(0)\n        with self._lock:\n            self._data[key] = value\n            return value",
        ),
    )
    evaluator = EvalsKVEvaluator(timeout_seconds=10)

    result = await evaluator.evaluate(candidate, workspace)

    increment_discovery = next(
        discovery
        for discovery in result.discoveries
        if discovery.contradicted_assumption.key == "kv.increment.atomic"
    )
    assert increment_discovery.applicability.component_refs[0].id == "kvstore.increment"
    assert "kv.increment.atomic" in increment_discovery.summary
    assert await evaluator.verify_constraint(increment_discovery) is True


@pytest.mark.asyncio
async def test_unparseable_probe_discards_other_predicate_discoveries(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    candidate = _commit_kvstore(
        candidate,
        workspace,
        lambda source: source.replace(
            "def increment(self, key: str, delta: int = 1) -> int:\n        with self._lock:",
            'def increment(self, key: str, delta: int = 1) -> int:\n        if key == "counter":\n            raise RuntimeError("broken probe")\n        with self._lock:',
        ),
    )

    result = await EvalsKVEvaluator(timeout_seconds=10).evaluate(candidate, workspace)

    assert result.outcome.value == "error"
    assert result.evidence == []
    assert result.discoveries == []


@pytest.mark.asyncio
async def test_verify_constraint_rejects_unregistered_predicate(tmp_path: Path) -> None:
    candidate, workspace = _seed_workspace(tmp_path)
    evaluator = EvalsKVEvaluator(timeout_seconds=10)
    result = await evaluator.evaluate(candidate, workspace)
    discovery = result.discoveries[0]
    unregistered = discovery.model_copy(
        update={
            "contradicted_assumption": discovery.contradicted_assumption.model_copy(
                update={"key": "kv.scan.ordered"}
            )
        }
    )

    assert await evaluator.verify_constraint(unregistered) is False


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

    result = await EvalsKVEvaluator(timeout_seconds=20).evaluate(candidate, workspace)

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
    result = await EvalsKVEvaluator(timeout_seconds=10).evaluate(candidate, workspace)
    assert result.outcome.value == "passed"


@pytest.mark.asyncio
async def test_failing_trusted_unit_tests_fail_the_candidate_without_discoveries(tmp_path: Path) -> None:
    # D-018, first branch: FAIL when the trusted unit tests fail, whatever the candidate declared.
    candidate, workspace = _seed_workspace(tmp_path)
    candidate = _commit_kvstore(
        _declaring(candidate, "kv.increment.atomic"),
        workspace,
        lambda source: source.replace(
            "        with self._lock:\n            return self._data.get(key)",
            "        with self._lock:\n            return None",
        ),
    )

    result = await InterimKVEvaluator(timeout_seconds=10).evaluate(candidate, workspace)

    assert result.outcome.value == "failed"
    assert result.discoveries == []
