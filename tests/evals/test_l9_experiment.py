"""L9: seeded A-E experiment. Oracle-graded pruning, stale work, propagation, export schema."""

import pytest

from evals.experiments.seeded import Configuration, ground_truth_affected, run_configuration

from evals_helpers import run

EXPORT_FIELDS = {
    "run_id", "benchmark", "benchmark_version", "task_id", "configuration", "model", "seed_or_trial",
    "token_budget", "input_tokens", "output_tokens", "total_cost", "elapsed_seconds", "outcome",
    "checker_transitions", "discovery_events", "agent_actions", "invalidated_candidate_ids", "replans",
}


@pytest.fixture(scope="module")
def rows():
    return {c: run(run_configuration(c)) for c in Configuration}


def m(rows, config, name):
    return rows[config]["metrics"][name]


def test_oracle_ground_truth_is_computed_from_real_checks():
    # infra-1/perf-1 run the seeded snapshot; sec-1 requires perf-1; sec-ind-1 is unrelated.
    assert run(ground_truth_affected("kv.batch_write.atomic")) == {"infra-1", "perf-1", "sec-1"}


def test_every_configuration_exports_plan_schema_and_is_labeled(rows):
    for row in rows.values():
        assert EXPORT_FIELDS <= set(row)
        assert row["label"] == "synthetic_policy" and row["measured_llm_result"] is False
        assert row["input_tokens"] is None and row["token_accounting"] == "not_measured_scripted_policy"


def test_every_configuration_reaches_correct_outcome(rows):
    for config, row in rows.items():
        assert row["outcome"] == "accepted", config
        assert m(rows, config, "independent_branch_completed") == 1


def test_full_system_prunes_exactly_the_ground_truth(rows):
    row = rows[Configuration.FULL_SYSTEM]
    assert set(row["invalidated_candidate_ids"]) == {"perf-1", "sec-1"}
    assert m(rows, Configuration.FULL_SYSTEM, "pruning_precision") == 1.0
    assert m(rows, Configuration.FULL_SYSTEM, "pruning_recall") == 1.0
    assert m(rows, Configuration.FULL_SYSTEM, "false_prunes") == 0
    paths = {r["from_candidate"]: r["path"] for r in row["replans"]}
    assert paths == {"perf-1": ["perf-1"], "sec-1": ["perf-1", "sec-1"]}


def test_only_full_system_hard_prunes(rows):
    for config in Configuration:
        if config is not Configuration.FULL_SYSTEM:
            assert m(rows, config, "hard_pruned") == 0, config


def test_full_system_eliminates_stale_and_redundant_work(rows):
    for name in ("stale_steps_after_evidence", "wasted_evaluations_after_evidence", "redundant_exact_evaluations"):
        assert m(rows, Configuration.FULL_SYSTEM, name) == 0
        assert m(rows, Configuration.INDEPENDENT, name) > 0
    # D vs E: retrieval alone does not stop in-flight work (reactive runtime adds value).
    assert m(rows, Configuration.RETRIEVAL_ONLY, "wasted_evaluations_after_evidence") > 0
    # C vs E: broadcasting costs more context than targeted delivery.
    assert m(rows, Configuration.BROADCAST, "context_chars_injected") > m(rows, Configuration.FULL_SYSTEM, "context_chars_injected")
    # E-minus-pruning notifies but does not stop work.
    assert m(rows, Configuration.FULL_NO_PRUNING, "wasted_evaluations_after_evidence") > 0


def test_erroneous_discovery_rejected_wherever_verification_runs(rows):
    for config in (Configuration.BROADCAST, Configuration.RETRIEVAL_ONLY, Configuration.FULL_SYSTEM):
        assert m(rows, config, "false_discoveries_rejected") == 1


def test_positive_discovery_is_reused_when_shared(rows):
    assert m(rows, Configuration.FULL_SYSTEM, "knowledge_reuse") >= 1
    assert m(rows, Configuration.INDEPENDENT, "knowledge_reuse") == 0


def test_single_agent_is_slower_but_shares_one_mind(rows):
    assert rows[Configuration.SINGLE_AGENT]["ticks"] > rows[Configuration.FULL_SYSTEM]["ticks"]
    assert m(rows, Configuration.SINGLE_AGENT, "redundant_exact_evaluations") == 0
