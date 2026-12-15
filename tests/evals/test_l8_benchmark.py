"""L8: equal-budget benchmark across independent / shared dump / targeted propagation."""

import json

import pytest

from engine.models import BenchmarkCondition, BenchmarkResult
from evals.benchmark import BenchmarkConfig, run_all_conditions, run_benchmark
from evals.evidence import resolve_artifact

from evals_helpers import run


@pytest.fixture(scope="module")
def results():
    return {r.condition: r for r in run(run_all_conditions())}


def test_all_conditions_emit_canonical_results_with_equal_budget(results):
    assert set(results) == set(BenchmarkCondition)
    budgets = {r.budget.model_dump_json() for r in results.values()}
    assert len(budgets) == 1, "conditions must share one budget"
    for result in results.values():
        assert isinstance(result, BenchmarkResult) and result.sample_size == 1


def test_results_are_labeled_synthetic_policy_and_preliminary(results):
    for result in results.values():
        text = " ".join(result.limitations)
        assert "synthetic_policy" in text and "preliminary" in text.lower()
        ref = next(l for l in result.limitations if l.startswith("Raw results: ")).split()[2]
        raw = json.loads(resolve_artifact(ref).read_text())
        assert raw["label"] == "synthetic_policy" and raw["measured_llm_result"] is False


def test_correctness_is_not_traded_for_savings(results):
    for result in results.values():
        assert result.accepted_outcomes == 1 and result.metrics["teams_accepted"] == 3


def test_targeted_propagation_avoids_obsolete_and_duplicate_work(results):
    targeted = results[BenchmarkCondition.TARGETED_PROPAGATION].metrics
    independent = results[BenchmarkCondition.INDEPENDENT].metrics
    assert targeted["verification_calls"] >= 1, "propagation must pass through verify_constraint"
    assert targeted["obsolete_evaluations"] == 0
    assert targeted["evaluation_calls"] < independent["evaluation_calls"]
    assert targeted["duplicate_counterexamples"] < independent["duplicate_counterexamples"]


def test_dump_injects_more_context_than_targeted(results):
    dump = results[BenchmarkCondition.SHARED_MEMORY_DUMP].metrics
    targeted = results[BenchmarkCondition.TARGETED_PROPAGATION].metrics
    assert dump["context_items_injected"] > targeted["context_items_injected"]
    assert dump["obsolete_evaluations"] >= 1, "text-match dump misses the transitive dependency"


def test_live_policy_requires_explicit_adapter():
    with pytest.raises(Exception):
        BenchmarkConfig(condition=BenchmarkCondition.INDEPENDENT, agent_policy="live")
