from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Sequence

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from engine.models import (
    ApplicabilityScope,
    AssumptionStatus,
    Candidate,
    CandidateStatus,
    DependencyKind,
    Discovery,
    DiscoveryKind,
    DiscoveryStatus,
    ResourceKind,
)

ACTIVE_CANDIDATE_STATUSES = {
    CandidateStatus.PROPOSED,
    CandidateStatus.QUEUED,
    CandidateStatus.LEASED,
    CandidateStatus.EXPLORING,
    CandidateStatus.EVALUATING,
    CandidateStatus.UNCERTAIN,
    CandidateStatus.PAUSED,
}


@dataclass(frozen=True)
class ImpactAnalysis:
    direct_candidate_ids: list[str]
    downstream_candidate_ids: list[str]
    dependency_paths: dict[str, list[str]]


def _version_matches(requirement: str, actual: str) -> bool:
    try:
        if requirement.startswith(("<", ">", "=", "!", "~")):
            return Version(actual) in SpecifierSet(requirement)
        return Version(actual) == Version(requirement)
    except (InvalidSpecifier, InvalidVersion):
        return False


def _scope_applies(discovery: ApplicabilityScope, candidate: ApplicabilityScope) -> bool:
    if (
        discovery.tenant_id != candidate.tenant_id
        or discovery.project_id != candidate.project_id
        or discovery.repository_id != candidate.repository_id
    ):
        return False

    for field_name in ("goal_version", "environment_fingerprint", "evaluator_version"):
        expected = getattr(discovery, field_name)
        if expected is not None and getattr(candidate, field_name) != expected:
            return False

    if discovery.snapshot_id is not None and (
        candidate.snapshot_id != discovery.snapshot_id
        and discovery.snapshot_id not in candidate.snapshot_ancestor_ids
    ):
        return False

    for dependency, requirement in discovery.dependency_versions.items():
        actual = candidate.dependency_versions.get(dependency)
        if actual is None or not _version_matches(requirement, actual):
            return False

    candidate_components = {(ref.kind, ref.id) for ref in candidate.component_refs}
    if any((ref.kind, ref.id) not in candidate_components for ref in discovery.component_refs):
        return False

    return True


def _same_predicate(discovery: Discovery, candidate: Candidate) -> bool:
    predicate = discovery.contradicted_assumption
    if predicate is None:
        return False
    return any(
        assumption.status is AssumptionStatus.ACTIVE
        and assumption.key == predicate.key
        and assumption.operator == predicate.operator
        and assumption.expected_value == predicate.expected_value
        and _scope_applies(discovery.applicability, assumption.applicability)
        for assumption in candidate.assumptions
    )


def analyze_impact(
    candidates: Sequence[Candidate],
    discovery: Discovery,
) -> ImpactAnalysis:
    if (
        discovery.kind is not DiscoveryKind.NEGATIVE
        or discovery.status is not DiscoveryStatus.VERIFIED
        or discovery.contradicted_assumption is None
        or not discovery.evidence
    ):
        return ImpactAnalysis([], [], {})

    direct = sorted(
        candidate.id
        for candidate in candidates
        if candidate.status in ACTIVE_CANDIDATE_STATUSES
        and _same_predicate(discovery, candidate)
    )
    direct_set = set(direct)

    reverse_dependencies: dict[str, set[str]] = {}
    candidate_ids = {candidate.id for candidate in candidates}
    for candidate in candidates:
        if candidate.status not in ACTIVE_CANDIDATE_STATUSES:
            continue
        for edge in candidate.dependency_edges:
            if (
                edge.kind is DependencyKind.REQUIRES
                and edge.required
                and edge.consumer_candidate_id == candidate.id
                and edge.producer.kind is ResourceKind.CANDIDATE
                and edge.producer.id in candidate_ids
            ):
                reverse_dependencies.setdefault(edge.producer.id, set()).add(candidate.id)

    paths: dict[str, list[str]] = {candidate_id: [candidate_id] for candidate_id in direct}
    queue = deque(direct)
    visited = set(direct)
    while queue:
        producer_id = queue.popleft()
        for consumer_id in sorted(reverse_dependencies.get(producer_id, set())):
            if consumer_id in visited:
                continue
            visited.add(consumer_id)
            paths[consumer_id] = [*paths[producer_id], consumer_id]
            queue.append(consumer_id)

    downstream = sorted(visited - direct_set)
    return ImpactAnalysis(direct, downstream, {key: paths[key] for key in sorted(paths)})


def affected_candidates(
    candidates: list[Candidate],
    discovery: Discovery,
) -> tuple[set[str], set[str]]:
    """Compatibility wrapper for the original scaffold interface."""

    result = analyze_impact(candidates, discovery)
    return set(result.direct_candidate_ids), set(result.downstream_candidate_ids)
