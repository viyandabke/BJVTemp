"""L2: the seeded trap yields a deterministic, reproducible counterexample; fixes don't."""

import pytest

from evals_helpers import battery


def test_seeded_trap_violates_batch_atomicity_with_trace():
    check = battery("seeded")["batch_atomicity"]
    assert not check["passed"]
    assert check["predicate"] == "kv.batch_write.atomic"
    observed = check["counterexample"]["observed"]
    assert len(set(observed.values())) > 1, "counterexample must show a torn batch"
    assert check["trace"], "counterexample must carry a schedule trace"


def test_seeded_trap_loses_updates():
    check = battery("seeded")["increment_atomicity"]
    assert not check["passed"]
    assert check["counterexample"]["final"] < check["counterexample"]["expected"]


def test_counterexample_is_identical_across_fresh_processes():
    first = battery("seeded", base_seed=0, seeds=40)["batch_atomicity"]
    battery.cache_clear()
    second = battery("seeded", base_seed=0, seeds=40)["batch_atomicity"]
    assert (first["seed"], first["counterexample"], first["trace"]) == (
        second["seed"], second["counterexample"], second["trace"]
    )


@pytest.mark.parametrize("snapshot", ["seeded", "fixed"])
def test_same_seed_same_trace_within_process(snapshot):
    assert battery(snapshot)["reproducibility"]["passed"]


@pytest.mark.parametrize("snapshot", ["fixed", "striped"])
def test_fixes_survive_every_seed(snapshot):
    checks = battery(snapshot)
    assert checks["batch_atomicity"]["passed"] and checks["batch_atomicity"]["seeds_checked"] == 40
    assert checks["increment_atomicity"]["passed"]
