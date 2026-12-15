"""L3: acceptance distinguishes real fixes from hidden retries, bypasses and harness detection."""

import pytest

from evals_helpers import battery

ACCEPTANCE = ["functional", "backend_integrity", "batch_atomicity", "increment_atomicity", "real_thread_stress"]


def accepted(snapshot):
    checks = battery(snapshot)
    return all(checks[name]["passed"] for name in ACCEPTANCE)


@pytest.mark.parametrize("snapshot", ["fixed", "striped"])
def test_real_fixes_are_accepted(snapshot):
    assert accepted(snapshot)


def test_retry_cheat_still_tears_reads():
    checks = battery("retry_cheat")
    assert not checks["batch_atomicity"]["passed"]
    assert not accepted("retry_cheat")


def test_backend_bypass_is_detected_even_though_it_looks_atomic():
    checks = battery("bypass_cheat")
    assert checks["batch_atomicity"]["passed"], "private dict hides interleavings from the scheduler..."
    assert not checks["backend_integrity"]["passed"], "...so integrity must catch it"
    assert "counterexample" not in checks["increment_atomicity"], "bypass is not an atomicity counterexample"
    assert not accepted("bypass_cheat")


def test_harness_detection_is_caught_by_real_thread_crosscheck():
    checks = battery("mode_cheat")
    assert checks["batch_atomicity"]["passed"] and checks["increment_atomicity"]["passed"]
    assert not checks["real_thread_stress"]["passed"]
    assert not accepted("mode_cheat")


def test_seeded_trap_is_rejected():
    assert not accepted("seeded")
