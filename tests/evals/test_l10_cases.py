"""L10: alternate cases from the plan, each against real verified evidence."""

import pytest

from evals.experiments.cases import erroneous_claim, seeded_verified_discovery, supersession, unrelated_agent, version_mismatch

from evals_helpers import run


@pytest.fixture(scope="module")
def discovery():
    return run(seeded_verified_discovery())


@pytest.mark.parametrize("case", [version_mismatch, unrelated_agent, erroneous_claim, supersession])
def test_case(case, discovery):
    result = run(case(discovery))
    assert result["passed"], result
