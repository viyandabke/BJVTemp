from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal, TypeAlias

from pydantic import AwareDatetime, Field

from .base import ContractModel, TimeStampedContract
from .domain import (
    CandidateStatus,
    Discovery,
    DiscoveryStatus,
    EvaluationOutcome,
    RunStatus,
)


class ActorKind(StrEnum):
    SYSTEM = "system"
    HUMAN = "human"
    AGENT = "agent"
    EVALUATOR = "evaluator"


class ActorRef(ContractModel):
    kind: ActorKind
    id: str


class ApplicabilityDecision(StrEnum):
    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"


class RuntimeEventBase(TimeStampedContract):
    event_id: str
    schema_version: int = Field(ge=1)
    sequence: int = Field(ge=1)
    tenant_id: str
    project_id: str
    run_id: str
    actor: ActorRef
    synthetic: bool = False


class RunStartedPayload(ContractModel):
    goal_id: str
    goal_version: int = Field(ge=1)
    team_ids: list[str]


class CandidateCreatedPayload(ContractModel):
    candidate_id: str
    team_id: str
    parent_ids: list[str]
    snapshot_id: str
    status: CandidateStatus
    # Additive, optional (D-017): what the proposing agent declared for this candidate.
    strategy: str | None = None
    assumption_keys: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)


class CandidateStatusChangedPayload(ContractModel):
    candidate_id: str
    old_status: CandidateStatus
    new_status: CandidateStatus
    reason: str | None = None


class AgentStartedPayload(ContractModel):
    agent_id: str
    candidate_id: str
    provider: str
    model: str


class AgentLeasedPayload(ContractModel):
    agent_id: str
    candidate_id: str
    lease_id: str
    expires_at: AwareDatetime


class AgentOutputPayload(ContractModel):
    agent_id: str
    candidate_id: str
    output_ref: str
    redacted_preview: str | None = None


class AgentPausedPayload(ContractModel):
    agent_id: str
    candidate_id: str
    reason: str
    safe_boundary: bool


class AgentReplannedPayload(ContractModel):
    agent_id: str
    prior_candidate_id: str
    new_candidate_id: str
    triggering_discovery_ids: list[str]
    revised_constraints: list[str]


class EvaluationCompletedPayload(ContractModel):
    result_id: str
    candidate_id: str
    outcome: EvaluationOutcome
    metrics: dict[str, float]
    evidence_ids: list[str]


class MemoryRecalledPayload(ContractModel):
    query_ref: str
    discovery_ids: list[str]
    applicability: ApplicabilityDecision
    latency_ms: float = Field(ge=0)


class MemoryPersistedPayload(ContractModel):
    discovery_id: str
    memory_record_ref: str
    source_ids: list[str]


class DiscoveryLearnedPayload(ContractModel):
    discovery: Discovery


class DiscoveryStatusChangedPayload(ContractModel):
    discovery_id: str
    old_status: DiscoveryStatus
    new_status: DiscoveryStatus
    evidence_ids: list[str]
    superseded_by_id: str | None = None


class ConstraintVerifiedPayload(ContractModel):
    discovery_id: str
    evidence_ids: list[str]
    verifier_id: str


class ImpactAnalyzedPayload(ContractModel):
    discovery_id: str
    direct_candidate_ids: list[str]
    downstream_candidate_ids: list[str]
    dependency_paths: dict[str, list[str]]
    proposed_actions: dict[str, str]


class KnowledgeTransferredPayload(ContractModel):
    discovery_id: str
    source_candidate_id: str
    source_team_id: str
    destination_agent_id: str
    destination_candidate_id: str
    delivery_mode: Literal["replan_context", "live_context", "next_turn"]
    applicability: ApplicabilityDecision


class CandidateFusedPayload(ContractModel):
    candidate_id: str
    parent_ids: list[str]
    snapshot_id: str


class FrontierPrunedPayload(ContractModel):
    candidate_ids: list[str]
    discovery_id: str
    reason: str


class CheckpointLinkedPayload(ContractModel):
    checkpoint_id: str
    commit_sha: str
    session_id: str


class GoalUpdatedPayload(ContractModel):
    goal_id: str
    old_version: int = Field(ge=1)
    new_version: int = Field(ge=1)
    affected_candidate_ids: list[str]


class BudgetChangedPayload(ContractModel):
    target_kind: Literal["run", "team", "agent"]
    target_id: str
    reason: str


class RunCompletedPayload(ContractModel):
    status: RunStatus
    accepted_candidate_id: str | None = None
    summary: str


class RunStartedEvent(RuntimeEventBase):
    type: Literal["run.started"]
    payload: RunStartedPayload


class CandidateCreatedEvent(RuntimeEventBase):
    type: Literal["candidate.created"]
    payload: CandidateCreatedPayload


class CandidateStatusChangedEvent(RuntimeEventBase):
    type: Literal["candidate.status_changed"]
    payload: CandidateStatusChangedPayload


class AgentStartedEvent(RuntimeEventBase):
    type: Literal["agent.started"]
    payload: AgentStartedPayload


class AgentLeasedEvent(RuntimeEventBase):
    type: Literal["agent.leased"]
    payload: AgentLeasedPayload


class AgentOutputEvent(RuntimeEventBase):
    type: Literal["agent.output"]
    payload: AgentOutputPayload


class AgentPausedEvent(RuntimeEventBase):
    type: Literal["agent.paused"]
    payload: AgentPausedPayload


class AgentReplannedEvent(RuntimeEventBase):
    type: Literal["agent.replanned"]
    payload: AgentReplannedPayload


class EvaluationCompletedEvent(RuntimeEventBase):
    type: Literal["evaluation.completed"]
    payload: EvaluationCompletedPayload


class MemoryRecalledEvent(RuntimeEventBase):
    type: Literal["memory.recalled"]
    payload: MemoryRecalledPayload


class MemoryPersistedEvent(RuntimeEventBase):
    type: Literal["memory.persisted"]
    payload: MemoryPersistedPayload


class DiscoveryLearnedEvent(RuntimeEventBase):
    type: Literal["discovery.learned"]
    payload: DiscoveryLearnedPayload


class DiscoveryStatusChangedEvent(RuntimeEventBase):
    type: Literal["discovery.status_changed"]
    payload: DiscoveryStatusChangedPayload


class ConstraintVerifiedEvent(RuntimeEventBase):
    type: Literal["constraint.verified"]
    payload: ConstraintVerifiedPayload


class ImpactAnalyzedEvent(RuntimeEventBase):
    type: Literal["impact.analyzed"]
    payload: ImpactAnalyzedPayload


class KnowledgeTransferredEvent(RuntimeEventBase):
    type: Literal["knowledge.transferred"]
    payload: KnowledgeTransferredPayload


class CandidateFusedEvent(RuntimeEventBase):
    type: Literal["candidate.fused"]
    payload: CandidateFusedPayload


class FrontierPrunedEvent(RuntimeEventBase):
    type: Literal["frontier.pruned"]
    payload: FrontierPrunedPayload


class CheckpointLinkedEvent(RuntimeEventBase):
    type: Literal["checkpoint.linked"]
    payload: CheckpointLinkedPayload


class GoalUpdatedEvent(RuntimeEventBase):
    type: Literal["goal.updated"]
    payload: GoalUpdatedPayload


class BudgetChangedEvent(RuntimeEventBase):
    type: Literal["budget.changed"]
    payload: BudgetChangedPayload


class RunCompletedEvent(RuntimeEventBase):
    type: Literal["run.completed"]
    payload: RunCompletedPayload


RuntimeEvent: TypeAlias = Annotated[
    RunStartedEvent
    | CandidateCreatedEvent
    | CandidateStatusChangedEvent
    | AgentStartedEvent
    | AgentLeasedEvent
    | AgentOutputEvent
    | AgentPausedEvent
    | AgentReplannedEvent
    | EvaluationCompletedEvent
    | MemoryRecalledEvent
    | MemoryPersistedEvent
    | DiscoveryLearnedEvent
    | DiscoveryStatusChangedEvent
    | ConstraintVerifiedEvent
    | ImpactAnalyzedEvent
    | KnowledgeTransferredEvent
    | CandidateFusedEvent
    | FrontierPrunedEvent
    | CheckpointLinkedEvent
    | GoalUpdatedEvent
    | BudgetChangedEvent
    | RunCompletedEvent,
    Field(discriminator="type"),
]
