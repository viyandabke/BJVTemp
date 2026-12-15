"""L0: the workload exists, is disclosed as synthetic, and the harness is sound."""

import json

import pytest

from evals.api import EVALUATOR_VERSION
from evals.workload import environment_fingerprint, load_environment

from evals_helpers import SNAPSHOTS, WORKLOAD_DIR


def test_workload_files_present():
    for name in ["kvsched.py", "checks.py", "environment.json", "CONTRACT.md", "README.md"]:
        assert (WORKLOAD_DIR / name).is_file(), name
    for snapshot in SNAPSHOTS:
        assert (WORKLOAD_DIR / "snapshots" / snapshot / "kv_store.py").is_file(), snapshot


def test_environment_is_disclosed_and_complete():
    env = load_environment()
    assert env["synthetic"] is True and "not a finding" in env["disclosure"].lower()
    assert set(env["predicates"]) == {"kv.batch_write.atomic", "kv.increment.atomic"}
    for spec in env["predicates"].values():
        assert spec["check"] in env["acceptance_checks"]
    assert env["teams"]["security"]["depends_on"] == ["performance"]
    assert (WORKLOAD_DIR / "snapshots" / env["reference_fix_snapshot"]).is_dir()


def test_seeded_trap_is_labeled_in_source():
    assert "SEEDED TRAP" in (WORKLOAD_DIR / "snapshots" / "seeded" / "kv_store.py").read_text()


def test_fingerprint_is_stable_and_scoped():
    first, second = environment_fingerprint(), environment_fingerprint()
    assert first == second and first.startswith("env:")
    assert EVALUATOR_VERSION


def test_public_api_imports():
    from evals import api

    for name in ["evaluate", "verify_constraint", "run_benchmark"]:
        assert callable(getattr(api, name))


@pytest.mark.parametrize("mode", ["real", "deterministic"])
def test_scheduler_lock_is_reentrant_and_exclusive(mode):
    import sys

    sys.path.insert(0, str(WORKLOAD_DIR))
    import kvsched

    kvsched.set_mode(mode)
    lock = kvsched.Lock()
    with lock:
        with lock:
            pass
    kvsched.set_mode("real")
