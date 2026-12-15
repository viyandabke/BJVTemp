"""L1: single-threaded semantics and trusted-backend integrity."""

import pytest

from evals_helpers import SNAPSHOTS, battery


@pytest.mark.parametrize("snapshot", SNAPSHOTS)
def test_functional_semantics_hold_single_threaded(snapshot):
    # Every snapshot, including the trap and cheats, is functionally correct alone:
    # the bugs only appear under concurrency or via backend bypass.
    check = battery(snapshot)["functional"]
    assert check["passed"], check["failures"]


@pytest.mark.parametrize("snapshot", ["seeded", "fixed", "striped", "retry_cheat", "mode_cheat"])
def test_state_lives_in_trusted_backend(snapshot):
    assert battery(snapshot)["backend_integrity"]["passed"]
