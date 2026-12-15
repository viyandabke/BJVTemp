"""L6: a verified discovery reaches exactly the right candidates through the engine matcher.

Uses engine.scheduler.impact read-only; evaluates the integration, does not modify it.
"""

import pytest

from engine.models import CandidateStatus, DiscoveryStatus
from engine.scheduler.impact import analyze_impact
from evals.api import evaluate, verify_constraint
from evals.experiments.seeded import all_candidates as build_candidates

from evals_helpers import run


@pytest.fixture(scope="module")
def world():
    candidates = build_candidates("run-l6")
    result = run(evaluate(candidates["infra-1"]))
    discovery = next(d for d in result.discoveries if d.contradicted_assumption.key == "kv.batch_write.atomic")
    return candidates, discovery


def test_unverified_discovery_never_prunes(world):
    candidates, discovery = world
    impact = analyze_impact(list(candidates.values()), discovery)  # status=proposed
    assert impact.direct_candidate_ids == [] and impact.downstream_candidate_ids == []


def test_verified_discovery_hits_direct_and_transitive_only(world):
    candidates, discovery = world
    assert run(verify_constraint(discovery))
    verified = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
    others = [c for cid, c in candidates.items() if cid != "infra-1"]
    impact = analyze_impact(others, verified)
    assert impact.direct_candidate_ids == ["perf-1"]
    assert impact.downstream_candidate_ids == ["sec-1"]
    assert impact.dependency_paths["sec-1"] == ["perf-1", "sec-1"]
    untouched = {"infra-2", "perf-2", "sec-2", "perf-reuse", "sec-reuse", "sec-ind-1"}
    assert untouched.isdisjoint(impact.direct_candidate_ids + impact.downstream_candidate_ids)


def test_terminal_candidates_are_not_reassessed(world):
    candidates, discovery = world
    verified = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
    done = [c.model_copy(update={"status": CandidateStatus.VALIDATED}) for c in candidates.values()]
    assert analyze_impact(done, verified).direct_candidate_ids == []


def test_out_of_scope_assumption_is_not_matched(world):
    candidates, discovery = world
    verified = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
    perf = candidates["perf-1"]
    foreign = perf.assumptions[0].model_copy(
        update={"applicability": perf.assumptions[0].applicability.model_copy(update={"environment_fingerprint": "env:other"})}
    )
    moved = perf.model_copy(update={"assumptions": [foreign]})
    assert analyze_impact([moved], verified).direct_candidate_ids == []
