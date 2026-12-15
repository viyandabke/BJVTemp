from datetime import UTC, datetime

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
from engine.scheduler.impact import analyze_impact


def scope(
    *,
    snapshot_id: str = "base",
    ancestors: list[str] | None = None,
    environment: str = "linux-py314",
) -> ApplicabilityScope:
    return ApplicabilityScope(
        tenant_id="tenant-1",
        project_id="project-1",
        repository_id="repo-1",
        goal_version=1,
        snapshot_id=snapshot_id,
        snapshot_ancestor_ids=ancestors or [],
        environment_fingerprint=environment,
        dependency_versions={"kv-core": "1.0.0"},
    )


def assumption(candidate_scope: ApplicabilityScope) -> Assumption:
    return Assumption(
        id=f"assumption-{candidate_scope.snapshot_id}",
        key="kv.batch_write.atomic",
        operator="eq",
        expected_value=True,
        applicability=candidate_scope,
    )


def candidate(
    candidate_id: str,
    *,
    candidate_scope: ApplicabilityScope | None = None,
    depends_on: list[str] | None = None,
    include_assumption: bool = True,
) -> Candidate:
    return Candidate(
        id=candidate_id,
        run_id="run-1",
        team_id=f"team-{candidate_id}",
        goal_version=1,
        snapshot_id=f"git:{candidate_id}",
        status=CandidateStatus.EXPLORING,
        assumptions=[assumption(candidate_scope or scope())] if include_assumption else [],
        dependency_edges=[
            DependencyEdge(
                id=f"edge-{candidate_id}-{producer}",
                consumer_candidate_id=candidate_id,
                producer=ResourceRef(kind=ResourceKind.CANDIDATE, id=producer),
                kind=DependencyKind.REQUIRES,
            )
            for producer in (depends_on or [])
        ],
    )


def discovery(*, status: DiscoveryStatus = DiscoveryStatus.VERIFIED) -> Discovery:
    discovery_scope = scope()
    return Discovery(
        id="discovery-1",
        kind=DiscoveryKind.NEGATIVE,
        status=status,
        summary="Batch write is not atomic",
        applicability=discovery_scope,
        evidence=[
            Evidence(
                id="evidence-1",
                kind=EvidenceKind.TEST_RESULT,
                source_ref="artifact://lost-update",
                snapshot_id="base",
                environment_fingerprint="linux-py314",
                captured_at=datetime.now(UTC),
                summary="Lost update reproduced",
            )
        ],
        discovered_by=ResourceRef(kind=ResourceKind.AGENT, id="agent-infra"),
        contradicted_assumption=assumption(discovery_scope),
    )


def test_unverified_discovery_has_no_hard_impact() -> None:
    result = analyze_impact([candidate("performance")], discovery(status=DiscoveryStatus.PROPOSED))

    assert result.direct_candidate_ids == []
    assert result.downstream_candidate_ids == []


def test_verified_scoped_contradiction_is_direct_impact() -> None:
    result = analyze_impact([candidate("performance")], discovery())

    assert result.direct_candidate_ids == ["performance"]
    assert result.downstream_candidate_ids == []
    assert result.dependency_paths == {"performance": ["performance"]}


def test_mismatched_environment_is_not_applicable() -> None:
    result = analyze_impact(
        [candidate("performance", candidate_scope=scope(environment="macos-py314"))],
        discovery(),
    )

    assert result.direct_candidate_ids == []


def test_discovery_applies_to_descendant_snapshot() -> None:
    descendant = scope(snapshot_id="child", ancestors=["base"])
    result = analyze_impact([candidate("performance", candidate_scope=descendant)], discovery())

    assert result.direct_candidate_ids == ["performance"]


def test_transitive_dependencies_require_reassessment_not_direct_invalidation() -> None:
    candidates = [
        candidate("performance"),
        candidate("security", candidate_scope=scope(snapshot_id="security", ancestors=["base"]), depends_on=["performance"], include_assumption=False),
        candidate("integration", candidate_scope=scope(snapshot_id="integration", ancestors=["base"]), depends_on=["security"], include_assumption=False),
    ]

    result = analyze_impact(candidates, discovery())

    assert result.direct_candidate_ids == ["performance"]
    assert result.downstream_candidate_ids == ["integration", "security"]
    assert result.dependency_paths["security"] == ["performance", "security"]
    assert result.dependency_paths["integration"] == ["performance", "security", "integration"]


def test_dependency_cycles_do_not_loop_or_duplicate_results() -> None:
    candidates = [
        candidate("a", depends_on=["b"]),
        candidate("b", candidate_scope=scope(snapshot_id="b", ancestors=["base"]), depends_on=["a"], include_assumption=False),
    ]

    result = analyze_impact(candidates, discovery())

    assert result.direct_candidate_ids == ["a"]
    assert result.downstream_candidate_ids == ["b"]
