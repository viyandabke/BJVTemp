"""L8: canonical BenchmarkResult for the three conditions in the shared contract."""

import json

import pytest

from engine.models import BenchmarkCondition, BenchmarkResult
from evals.benchmark import BenchmarkConfig, run_all_conditions
from evals.evidence import artifact_root

from evals_helpers import run


@pytest.fixture(scope="module")
def results():
    return {r.condition: r for r in run(run_all_conditions())}


def test_all_conditions_emit_canonical_results_with_equal_budget(results):
    assert set(results) == set(BenchmarkCondition)
    assert len({r.budget.model_dump_json() for r in results.values()}) == 1
    for result in results.values():
        assert isinstance(result, BenchmarkResult) and result.sample_size == 1


def test_results_are_labeled_and_point_to_raw_export(results):
    for result in results.values():
        text = " ".join(result.limitations)
        assert "synthetic_policy" in text and "preliminary" in text.lower()
        ref = next(l for l in result.limitations if l.startswith("Raw results: ")).split()[2]
        rows = [json.loads(line) for line in (artifact_root() / ref.removeprefix("artifact:")).read_text().splitlines()]
        assert all(r["label"] == "synthetic_policy" and r["measured_llm_result"] is False for r in rows)


def test_correctness_is_not_traded_for_savings(results):
    for result in results.values():
        assert result.accepted_outcomes == 1 and result.metrics["workers_accepted"] == 4


def test_targeted_beats_independent_on_waste_without_false_prunes(results):
    targeted = results[BenchmarkCondition.TARGETED_PROPAGATION].metrics
    independent = results[BenchmarkCondition.INDEPENDENT].metrics
    assert targeted["verification_calls"] >= 1
    assert targeted["wasted_evaluations_after_evidence"] < independent["wasted_evaluations_after_evidence"]
    assert targeted["false_prunes"] == 0


def test_live_policy_requires_explicit_adapter():
    with pytest.raises(Exception):
        BenchmarkConfig(condition=BenchmarkCondition.INDEPENDENT, agent_policy="live")
