"""L12: AsynCodeBench adapter. ADPR/DRS recomputation and run parsing.

The unit tests use a tiny hand-built checkpoint list (test fixture, not a
benchmark result). Tests against a real checkout or run directory run only when
ASYNCODEBENCH_DIR / ASYNCODEBENCH_RUN_DIR point at them.
"""

import os
from pathlib import Path

import pytest

from evals.external.asyncodebench import compute_dependency_metrics, dry_run, load_dependencies, locate, parse_run, AsynCodeBenchError

DEPS = ["dep.a", "dep.b"]


def checkpoint(at, kind, workspace, passed):
    return {"recorded_at": at, "checkpoint_type": kind, "workspace_kind": workspace, "agent_id": "x",
            "logical_step": 1,
            "dependency_results": [{"dependency_id": d, "groups": {"integrated": {"passed": d in passed}}} for d in DEPS]}


def test_adpr_and_drs_from_checkpoints():
    checkpoints = [
        checkpoint("2026-12-15T10:00:03", "final_integrated", "integrated_workspace", {"dep.a", "dep.b"}),
        checkpoint("2026-12-15T10:00:01", "integration_after_merge", "integrated_workspace", {"dep.a"}),
        checkpoint("2026-12-15T10:00:00", "agent_artifact", "agent_workspace", {"dep.a", "dep.b"}),  # not integrated
    ]
    metrics = compute_dependency_metrics(checkpoints, DEPS)
    assert metrics["ADPR"] == {"resolved": 2, "total": 2, "value": 1.0}
    assert metrics["dependencies"]["dep.a"]["drs_integrated_step"] == 1
    assert metrics["dependencies"]["dep.b"]["drs_integrated_step"] == 2


def test_regression_after_first_pass_is_caught_by_final_state():
    checkpoints = [
        checkpoint("t1", "integration_after_merge", "integrated_workspace", {"dep.a"}),
        checkpoint("t2", "final_integrated", "integrated_workspace", set()),
    ]
    metrics = compute_dependency_metrics(checkpoints, DEPS)
    assert metrics["ADPR"]["resolved"] == 0
    assert metrics["dependencies"]["dep.a"]["drs_integrated_step"] == 1  # passed once, then regressed


def test_missing_final_checkpoint_resolves_nothing():
    metrics = compute_dependency_metrics([checkpoint("t1", "integration_after_merge", "integrated_workspace", set(DEPS))], DEPS)
    assert metrics["ADPR"]["resolved"] == 0 and not metrics["has_final_checkpoint"]


def test_locate_refuses_without_checkout(monkeypatch, tmp_path):
    monkeypatch.delenv("ASYNCODEBENCH_DIR", raising=False)
    with pytest.raises(AsynCodeBenchError):
        locate(tmp_path)


@pytest.mark.skipif(not os.environ.get("ASYNCODEBENCH_DIR"), reason="needs an AsynCodeBench checkout")
def test_real_checkout_dependencies_and_dry_run():
    repo = locate()
    assert len(load_dependencies(repo)) == 5
    result = dry_run(repo)
    assert result["ok"], result
    assert result["fields"].get("task_id") == "asyncodebench:cachetools"


@pytest.mark.skipif(not os.environ.get("ASYNCODEBENCH_RUN_DIR"), reason="needs a finished AsynCodeBench run dir")
def test_real_run_parses_and_agrees_with_official_metrics():
    record = parse_run(Path(os.environ["ASYNCODEBENCH_RUN_DIR"]), configuration="external")
    assert record["metrics_agree_with_official"]
    assert record["ADPR"] == record["ADPR_official"]
