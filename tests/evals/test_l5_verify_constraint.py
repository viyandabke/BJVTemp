"""L5: verify_constraint accepts only intact, in-scope, reproducible, discriminating evidence."""

import json

import pytest

from engine.models import Candidate, DiscoveryKind, DiscoveryStatus
from evals.api import evaluate, verify_constraint, verify_constraint_report
from evals.evidence import resolve_artifact

from evals_helpers import run


@pytest.fixture(scope="module")
def seeded_discovery():
    candidate = Candidate(id="c-seeded", run_id="r", team_id="infra", goal_version=1,
                          snapshot_id="workload:concurrent_kv/seeded")
    result = run(evaluate(candidate))
    return next(d for d in result.discoveries if d.contradicted_assumption.key == "kv.batch_write.atomic")


def scope_update(discovery, **changes):
    return discovery.model_copy(update={"applicability": discovery.applicability.model_copy(update=changes)})


def test_genuine_counterexample_is_verified(seeded_discovery):
    report = run(verify_constraint_report(seeded_discovery))
    assert report.verified, report.reasons
    assert resolve_artifact(report.reproduction_ref) is not None
    assert run(verify_constraint(seeded_discovery)) is True


def test_missing_evidence_rejected(seeded_discovery):
    assert run(verify_constraint(seeded_discovery.model_copy(update={"evidence": []}))) is False


def test_non_negative_or_retracted_rejected(seeded_discovery):
    assert run(verify_constraint(seeded_discovery.model_copy(update={"kind": DiscoveryKind.POSITIVE}))) is False
    assert run(verify_constraint(seeded_discovery.model_copy(update={"status": DiscoveryStatus.RETRACTED}))) is False


def test_missing_predicate_rejected(seeded_discovery):
    assert run(verify_constraint(seeded_discovery.model_copy(update={"contradicted_assumption": None}))) is False


@pytest.mark.parametrize(
    "changes",
    [
        {"repository_id": "some-other-repo"},
        {"environment_fingerprint": "env:different-machine"},
        {"evaluator_version": "0.0.1"},
        {"dependency_versions": {"kv-backend": "2.0.0"}},
        {"snapshot_id": None},
    ],
)
def test_mismatched_scope_rejected(seeded_discovery, changes):
    assert run(verify_constraint(scope_update(seeded_discovery, **changes))) is False


def test_claim_moved_to_correct_snapshot_is_rejected(seeded_discovery):
    # Same evidence, but claimed against the fixed snapshot: the scope/evidence pairing breaks.
    moved = scope_update(seeded_discovery, snapshot_id="workload:concurrent_kv/fixed")
    assert run(verify_constraint(moved)) is False


def test_tampered_evidence_rejected(seeded_discovery):
    path = resolve_artifact(seeded_discovery.evidence[0].source_ref)
    original = path.read_text()
    try:
        payload = json.loads(original)
        payload["seed"] = 999
        path.write_text(json.dumps(payload))
        assert run(verify_constraint(seeded_discovery)) is False
    finally:
        path.write_text(original)


def test_unregistered_predicate_is_hypothesis_not_constraint(seeded_discovery):
    predicate = seeded_discovery.contradicted_assumption.model_copy(update={"key": "kv.scan.ordered"})
    report = run(verify_constraint_report(seeded_discovery.model_copy(update={"contradicted_assumption": predicate})))
    assert not report.verified and "no deterministic reproducer" in report.reasons[-1]


def test_wrong_predicate_form_rejected(seeded_discovery):
    predicate = seeded_discovery.contradicted_assumption.model_copy(update={"expected_value": False})
    assert run(verify_constraint(seeded_discovery.model_copy(update={"contradicted_assumption": predicate}))) is False
