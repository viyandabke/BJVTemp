from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError

from engine.models import (
    ActorKind,
    ActorRef,
    ApplicabilityDecision,
    CandidateCreatedPayload,
    CandidateStatus,
    KnowledgeTransferredPayload,
    RuntimeEvent,
)


def envelope(event_type: str, payload: dict) -> dict:
    return {
        "event_id": "event-1",
        "schema_version": 1,
        "sequence": 1,
        "timestamp": datetime.now(UTC).isoformat(),
        "tenant_id": "tenant-1",
        "project_id": "project-1",
        "run_id": "run-1",
        "actor": {"kind": "system", "id": "scheduler"},
        "synthetic": False,
        "type": event_type,
        "payload": payload,
    }


def test_runtime_event_union_dispatches_by_type() -> None:
    event = TypeAdapter(RuntimeEvent).validate_python(
        envelope(
            "candidate.created",
            {
                "candidate_id": "candidate-1",
                "team_id": "team-1",
                "parent_ids": [],
                "snapshot_id": "git:abc123",
                "status": "queued",
            },
        )
    )

    assert isinstance(event.payload, CandidateCreatedPayload)
    assert event.payload.status is CandidateStatus.QUEUED
    assert event.actor == ActorRef(kind=ActorKind.SYSTEM, id="scheduler")


def test_unknown_event_type_is_rejected() -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(RuntimeEvent).validate_python(envelope("made.up", {}))


def test_event_payload_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(RuntimeEvent).validate_python(
            envelope(
                "candidate.created",
                {
                    "candidate_id": "candidate-1",
                    "team_id": "team-1",
                    "parent_ids": [],
                    "snapshot_id": "git:abc123",
                    "status": "queued",
                    "untyped_surprise": True,
                },
            )
        )


def test_positive_knowledge_transfer_is_first_class() -> None:
    event = TypeAdapter(RuntimeEvent).validate_python(
        envelope(
            "knowledge.transferred",
            {
                "discovery_id": "discovery-positive-1",
                "source_candidate_id": "candidate-infra",
                "source_team_id": "team-infra",
                "destination_agent_id": "agent-performance",
                "destination_candidate_id": "candidate-performance",
                "delivery_mode": "replan_context",
                "applicability": "applicable",
            },
        )
    )

    assert isinstance(event.payload, KnowledgeTransferredPayload)
    assert event.payload.applicability is ApplicabilityDecision.APPLICABLE


def test_event_requires_timezone_aware_timestamp() -> None:
    raw = envelope(
        "candidate.created",
        {
            "candidate_id": "candidate-1",
            "team_id": "team-1",
            "parent_ids": [],
            "snapshot_id": "git:abc123",
            "status": "queued",
        },
    )
    raw["timestamp"] = "2026-12-15T11:30:00"

    with pytest.raises(ValidationError):
        TypeAdapter(RuntimeEvent).validate_python(raw)


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [
        (
            "agent.leased",
            {
                "agent_id": "agent-1",
                "candidate_id": "candidate-1",
                "lease_id": "lease-1",
                "expires_at": "2026-12-15T12:00:00-08:00",
            },
        ),
        (
            "constraint.verified",
            {
                "discovery_id": "discovery-1",
                "evidence_ids": ["evidence-1"],
                "verifier_id": "evaluator-1",
            },
        ),
        (
            "frontier.pruned",
            {
                "candidate_ids": ["candidate-1"],
                "discovery_id": "discovery-1",
                "reason": "Verified scoped contradiction",
            },
        ),
        (
            "checkpoint.linked",
            {
                "checkpoint_id": "checkpoint-1",
                "commit_sha": "abc123",
                "session_id": "session-1",
            },
        ),
    ],
)
def test_spec_required_event_variants_are_supported(event_type: str, payload: dict) -> None:
    event = TypeAdapter(RuntimeEvent).validate_python(envelope(event_type, payload))

    assert event.type == event_type
