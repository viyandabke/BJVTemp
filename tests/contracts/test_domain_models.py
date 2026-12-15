from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from engine.models import (
    ApplicabilityScope,
    Assumption,
    Candidate,
    CandidateStatus,
    DependencyEdge,
    DependencyKind,
    Discovery,
    DiscoveryKind,
    DiscoveryStatus,
    Evidence,
    EvidenceKind,
    ResourceKind,
    ResourceRef,
)


def scope() -> ApplicabilityScope:
    return ApplicabilityScope(
        tenant_id="tenant-1",
        project_id="project-1",
        repository_id="repo-1",
        goal_version=1,
        snapshot_id="abc123",
        environment_fingerprint="python-3.14-linux-x86_64",
        dependency_versions={"kv-core": "1.0.0"},
    )


def test_contracts_forbid_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        ApplicabilityScope(
            tenant_id="tenant-1",
            project_id="project-1",
            repository_id="repo-1",
            surprise="unsafe",
        )


def test_assumption_requires_structured_applicability() -> None:
    assumption = Assumption(
        id="assumption-1",
        key="kv.batch_write.atomic",
        operator="eq",
        expected_value=True,
        applicability=scope(),
    )

    assert assumption.applicability.repository_id == "repo-1"
    assert assumption.expected_value is True


def test_dependency_edge_uses_typed_resource_reference() -> None:
    edge = DependencyEdge(
        id="edge-1",
        consumer_candidate_id="candidate-security",
        producer=ResourceRef(kind=ResourceKind.CANDIDATE, id="candidate-performance"),
        kind=DependencyKind.REQUIRES,
    )

    assert edge.producer.kind is ResourceKind.CANDIDATE
    assert edge.required is True


def test_discovery_lifecycle_supports_correction_and_supersession() -> None:
    evidence = Evidence(
        id="evidence-1",
        kind=EvidenceKind.TEST_RESULT,
        source_ref="artifacts/lost-update.txt",
        snapshot_id="abc123",
        environment_fingerprint="python-3.14-linux-x86_64",
        captured_at=datetime.now(UTC),
        summary="Deterministic lost-update counterexample",
    )
    discovery = Discovery(
        id="discovery-1",
        kind=DiscoveryKind.NEGATIVE,
        status=DiscoveryStatus.SUPERSEDED,
        summary="Batch write is not atomic in the scoped implementation",
        applicability=scope(),
        evidence=[evidence],
        superseded_by_id="discovery-2",
        discovered_by=ResourceRef(kind=ResourceKind.AGENT, id="agent-infra"),
        contradicted_assumption=Assumption(
            id="assumption-1",
            key="kv.batch_write.atomic",
            operator="eq",
            expected_value=True,
            applicability=scope(),
        ),
    )

    assert discovery.status is DiscoveryStatus.SUPERSEDED
    assert discovery.superseded_by_id == "discovery-2"
    assert discovery.evidence[0].id == "evidence-1"


def test_candidate_separates_snapshot_identity_from_agent_identity() -> None:
    candidate = Candidate(
        id="candidate-1",
        run_id="run-1",
        team_id="team-1",
        goal_version=1,
        snapshot_id="git:abc123",
        status=CandidateStatus.EXPLORING,
        agent_id="agent-1",
    )

    assert candidate.snapshot_id == "git:abc123"
    assert candidate.agent_id == "agent-1"
    assert candidate.parent_ids == []

