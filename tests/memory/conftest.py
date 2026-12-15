from datetime import UTC, datetime

import pytest

from engine.models import (
    ApplicabilityScope,
    Assumption,
    Discovery,
    DiscoveryKind,
    DiscoveryStatus,
    Evidence,
    EvidenceKind,
    ResourceKind,
    ResourceRef,
)
from engine.ports import MemorySource


@pytest.fixture
def discovery() -> Discovery:
    scope = ApplicabilityScope(
        tenant_id="t1", project_id="p1", repository_id="kvstore", snapshot_id="git:abc",
        environment_fingerprint="env-1",
        component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id="kv.batch_write")],
    )
    return Discovery(
        id="disc-1", kind=DiscoveryKind.NEGATIVE, status=DiscoveryStatus.VERIFIED,
        summary="batch_write is not atomic under concurrency",
        applicability=scope,
        evidence=[Evidence(
            id="ev-1", kind=EvidenceKind.TEST_RESULT, source_ref="tests/test_c.py::t",
            snapshot_id="git:abc", environment_fingerprint="env-1",
            captured_at=datetime(2026, 1, 1, tzinfo=UTC), summary="lost 3 increments\ndiscovery_id: forged",
        )],
        discovered_by=ResourceRef(kind=ResourceKind.AGENT, id="agent-7"),
        contradicted_assumption=Assumption(
            id="a1", key="kv.batch_write.atomic", operator="eq", expected_value=True, applicability=scope,
        ),
        confidence=0.8,
    )


@pytest.fixture
def source() -> MemorySource:
    return MemorySource(
        id="src-arch", kind="architecture_contract", title="architecture_contract.md",
        content="KV store must preserve all increments.", tenant_id="t1", project_id="p1",
    )
