"""L7: mandatory-requirement readiness gates report honestly (never a pass without observation)."""

from evals.gates import (
    gate_cognee_fresh_process_recall,
    gate_fixture_events_synthetic,
    gate_memory_load_bearing,
    gate_no_tracked_secrets,
    gate_two_sources,
    run_gates,
)


def test_two_distinct_sources_available_for_ingestion():
    assert gate_two_sources().status == "pass"


def test_no_secrets_in_tracked_files():
    gate = gate_no_tracked_secrets()
    assert gate.status == "pass", gate.detail


def test_fixture_events_are_labeled_synthetic():
    assert gate_fixture_events_synthetic().status == "pass"


def test_cognee_gate_never_fakes_a_pass(monkeypatch):
    monkeypatch.delenv("EVALS_COGNEE_LIVE", raising=False)
    assert gate_cognee_fresh_process_recall().status in {"skipped"}


def test_load_bearing_gate_never_fakes_a_pass(monkeypatch):
    monkeypatch.delenv("EVALS_COGNEE_LIVE", raising=False)
    assert gate_memory_load_bearing().status == "skipped"


def test_all_gates_have_known_status():
    for gate in run_gates():
        assert gate["status"] in {"pass", "fail", "skipped", "pending"}
