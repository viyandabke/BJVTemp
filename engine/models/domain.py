from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field

from .base import ContractModel, JSONValue


class ResourceKind(StrEnum):
    AGENT = "agent"
    ASSUMPTION = "assumption"
    CANDIDATE = "candidate"
    COMPONENT = "component"
    DISCOVERY = "discovery"
    EVIDENCE = "evidence"
    INTERFACE = "interface"
    SNAPSHOT = "snapshot"


class ResourceRef(ContractModel):
    kind: ResourceKind
    id: str = Field(min_length=1)


class Budget(ContractModel):
    wall_clock_seconds: float | None = Field(default=None, ge=0)
    token_limit: int | None = Field(default=None, ge=0)
    turn_limit: int | None = Field(default=None, ge=0)
    tool_call_limit: int | None = Field(default=None, ge=0)
    monetary_limit_usd: float | None = Field(default=None, ge=0)


class Usage(ContractModel):
    wall_clock_seconds: float = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    turns: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    monetary_cost_usd: float = Field(default=0, ge=0)


class Project(ContractModel):
    id: str
    tenant_id: str
    repository_id: str
    name: str


class Team(ContractModel):
    id: str
    project_id: str
    name: str
    goal_id: str | None = None
    budget: Budget = Field(default_factory=Budget)


class Goal(ContractModel):
    id: str
    project_id: str
    version: int = Field(ge=1)
    objective: str
    required_interfaces: list[str] = Field(default_factory=list)
    hard_constraints: list[str] = Field(default_factory=list)
    measures: list[str] = Field(default_factory=list)
    budget: Budget = Field(default_factory=Budget)
    stopping_policy: str | None = None


class RunStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class Run(ContractModel):
    id: str
    project_id: str
    goal_id: str
    goal_version: int = Field(ge=1)
    status: RunStatus = RunStatus.CREATED
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AgentStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    REPLANNING = "replanning"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class Agent(ContractModel):
    id: str
    run_id: str
    team_id: str
    provider: str
    model: str
    status: AgentStatus = AgentStatus.QUEUED
    candidate_id: str | None = None
    budget: Budget = Field(default_factory=Budget)
    usage: Usage = Field(default_factory=Usage)


class ApplicabilityScope(ContractModel):
    tenant_id: str
    project_id: str
    repository_id: str
    goal_version: int | None = Field(default=None, ge=1)
    snapshot_id: str | None = None
    snapshot_ancestor_ids: list[str] = Field(default_factory=list)
    environment_fingerprint: str | None = None
    evaluator_version: str | None = None
    dependency_versions: dict[str, str] = Field(default_factory=dict)
    component_refs: list[ResourceRef] = Field(default_factory=list)


class AssumptionStatus(StrEnum):
    ACTIVE = "active"
    CONTRADICTED = "contradicted"
    SUPERSEDED = "superseded"


class Assumption(ContractModel):
    id: str
    key: str
    operator: Literal["eq", "neq", "lt", "lte", "gt", "gte", "contains"]
    expected_value: JSONValue
    applicability: ApplicabilityScope
    status: AssumptionStatus = AssumptionStatus.ACTIVE


class DependencyKind(StrEnum):
    REQUIRES = "requires"
    IMPLEMENTS = "implements"
    DERIVED_FROM = "derived_from"
    COMPATIBLE_WITH = "compatible_with"


class DependencyEdge(ContractModel):
    id: str
    consumer_candidate_id: str
    producer: ResourceRef
    kind: DependencyKind
    required: bool = True


class BehaviorDescriptor(ContractModel):
    name: str
    schema_version: int = Field(ge=1)
    value: JSONValue
    bin: str | None = None


class CandidateStatus(StrEnum):
    PROPOSED = "proposed"
    QUEUED = "queued"
    LEASED = "leased"
    EXPLORING = "exploring"
    EVALUATING = "evaluating"
    VALIDATED = "validated"
    FAILED = "failed"
    UNCERTAIN = "uncertain"
    PAUSED = "paused"
    PRUNED = "pruned"
    CANCELED = "canceled"


class Candidate(ContractModel):
    id: str
    run_id: str
    team_id: str
    goal_version: int = Field(ge=1)
    parent_ids: list[str] = Field(default_factory=list)
    snapshot_id: str
    status: CandidateStatus = CandidateStatus.PROPOSED
    assumptions: list[Assumption] = Field(default_factory=list)
    dependency_edges: list[DependencyEdge] = Field(default_factory=list)
    behavior_descriptors: list[BehaviorDescriptor] = Field(default_factory=list)
    agent_id: str | None = None
    usage: Usage = Field(default_factory=Usage)


class EvidenceKind(StrEnum):
    TEST_RESULT = "test_result"
    STATIC_ANALYSIS = "static_analysis"
    BENCHMARK = "benchmark"
    HUMAN_REVIEW = "human_review"
    AGENT_OBSERVATION = "agent_observation"


class Evidence(ContractModel):
    id: str
    kind: EvidenceKind
    source_ref: str
    snapshot_id: str
    environment_fingerprint: str
    captured_at: datetime
    summary: str
    checksum: str | None = None


class DiscoveryKind(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    COMPLEMENTARY = "complementary"


class DiscoveryStatus(StrEnum):
    PROPOSED = "proposed"
    VERIFIED = "verified"
    DISPUTED = "disputed"
    SUPERSEDED = "superseded"
    RETRACTED = "retracted"


class Discovery(ContractModel):
    id: str
    kind: DiscoveryKind
    status: DiscoveryStatus = DiscoveryStatus.PROPOSED
    summary: str
    applicability: ApplicabilityScope
    evidence: list[Evidence] = Field(default_factory=list)
    discovered_by: ResourceRef
    contradicted_assumption: Assumption | None = None
    complementary_refs: list[ResourceRef] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0, le=1)
    superseded_by_id: str | None = None


class EvaluationOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    ERROR = "error"


class EvaluationResult(ContractModel):
    id: str
    candidate_id: str
    evaluator_id: str
    evaluator_version: str
    environment_fingerprint: str
    outcome: EvaluationOutcome
    metrics: dict[str, float] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)
    discoveries: list[Discovery] = Field(default_factory=list)


class BenchmarkCondition(StrEnum):
    INDEPENDENT = "independent"
    SHARED_MEMORY_DUMP = "shared_memory_dump"
    TARGETED_PROPAGATION = "targeted_propagation"


class BenchmarkResult(ContractModel):
    condition: BenchmarkCondition
    run_ids: list[str]
    sample_size: int = Field(ge=1)
    budget: Budget
    accepted_outcomes: int = Field(ge=0)
    metrics: dict[str, float] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)

