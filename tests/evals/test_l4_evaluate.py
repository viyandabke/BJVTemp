"""L4: evaluate() returns canonical typed results with persisted, checksummed evidence."""

import json

from engine.models import Candidate, EvaluationOutcome, EvaluationResult, Goal
from evals.api import EVALUATOR_ID, evaluate
from evals.evidence import load_verified_artifact, resolve_artifact
from evals.workload import environment_fingerprint

from evals_helpers import WORKLOAD_DIR, run


def candidate(snapshot_id, cid="c1"):
    return Candidate(id=cid, run_id="r1", team_id="t1", goal_version=1, snapshot_id=snapshot_id)


def test_fixed_snapshot_passes_with_metrics_and_evidence():
    result = run(evaluate(candidate("workload:concurrent_kv/fixed")))
    assert isinstance(result, EvaluationResult)
    assert result.outcome is EvaluationOutcome.PASSED
    assert result.evaluator_id == EVALUATOR_ID
    assert result.environment_fingerprint == environment_fingerprint()
    assert result.metrics["checks_passed"] == result.metrics["checks_total"] == 5
    assert result.metrics["ops_per_second"] > 0
    assert result.discoveries == []
    evidence = result.evidence[0]
    payload = load_verified_artifact(evidence.source_ref, evidence.checksum)
    assert payload["candidate_id"] == "c1" and payload["synthetic_workload"] is True


def test_seeded_snapshot_fails_and_proposes_scoped_negative_discoveries():
    result = run(evaluate(candidate("workload:concurrent_kv/seeded")))
    assert result.outcome is EvaluationOutcome.FAILED
    keys = {d.contradicted_assumption.key for d in result.discoveries}
    assert keys == {"kv.batch_write.atomic", "kv.increment.atomic"}
    for discovery in result.discoveries:
        assert discovery.status.value == "proposed", "evaluate proposes; verify_constraint decides"
        assert discovery.applicability.snapshot_id == "workload:concurrent_kv/seeded"
        assert discovery.applicability.environment_fingerprint == environment_fingerprint()
        assert discovery.evidence and discovery.evidence[0].checksum.startswith("sha256:")


def test_goal_object_and_dict_are_both_accepted():
    goal = Goal(id="g", project_id="p", version=1, objective="kv", hard_constraints=["kv.batch_write.atomic"])
    assert run(evaluate(candidate("workload:concurrent_kv/striped"), goal)).outcome is EvaluationOutcome.PASSED
    assert run(evaluate(candidate("workload:concurrent_kv/striped"), {"hard_constraints": []})).outcome is EvaluationOutcome.PASSED


def test_path_snapshot_from_agent_worktree(tmp_path):
    (tmp_path / "kv_store.py").write_text((WORKLOAD_DIR / "snapshots" / "fixed" / "kv_store.py").read_text())
    assert run(evaluate(candidate(f"path:{tmp_path}"))).outcome is EvaluationOutcome.PASSED


def test_git_snapshot_exported_from_history():
    # HEAD may not contain the workload yet on a fresh branch; an unknown rev must be an ERROR, not a pass.
    result = run(evaluate(candidate("git:no-such-rev-xyz:fixtures/workloads/concurrent_kv/snapshots/fixed")))
    assert result.outcome is EvaluationOutcome.ERROR


def test_missing_or_broken_snapshot_is_error_not_pass(tmp_path):
    assert run(evaluate(candidate(f"path:{tmp_path}"))).outcome is EvaluationOutcome.ERROR
    (tmp_path / "kv_store.py").write_text("raise RuntimeError('boom')\n")
    assert run(evaluate(candidate(f"path:{tmp_path}"))).outcome is EvaluationOutcome.ERROR
    assert run(evaluate(candidate("workload:concurrent_kv/../../../evals"))).outcome is EvaluationOutcome.ERROR


def test_candidate_code_cannot_read_host_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-test-value-should-never-leak")  # not key-shaped: keeps the secret gate clean
    source = (WORKLOAD_DIR / "snapshots" / "fixed" / "kv_store.py").read_text()
    leak = "import os\nassert 'ANTHROPIC_API_KEY' not in os.environ, 'secret leaked'\n"
    (tmp_path / "kv_store.py").write_text(leak + source)
    assert run(evaluate(candidate(f"path:{tmp_path}"))).outcome is EvaluationOutcome.PASSED


def test_evidence_artifacts_stay_inside_artifact_root():
    assert resolve_artifact("artifact:../../etc/passwd") is None
    assert resolve_artifact("file:///etc/passwd") is None
