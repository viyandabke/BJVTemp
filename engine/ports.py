"""Core-internal ports: the contracts between core workstreams.

Owned by the core lead. Each core workstream implements exactly one port and
tests against it; the orchestrator depends only on these Protocols. Changing a
signature here requires telling every core workstream first.

These types are core-internal and are NOT part of the shared, generated
contracts in ``engine/models`` / ``packages/contracts``. Shared domain types
(Budget, Usage, Candidate, Discovery, RuntimeEvent, ...) are imported from
``engine.models`` and never redefined.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from engine.models import (
    ActorRef,
    Budget,
    Candidate,
    Discovery,
    EvaluationResult,
    ResourceRef,
    RuntimeEvent,
    Usage,
)


class PortModel(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)


# --------------------------------------------------------------------------
# Event store  (workstream: core/events)
# --------------------------------------------------------------------------


class EventDraft(PortModel):
    """An event before the store assigns event_id, sequence and timestamp.

    ``type`` is one of the canonical RuntimeEvent discriminators
    (e.g. ``"discovery.learned"``). ``payload`` is the matching payload model
    from ``engine.models.events`` or an equivalent dict; the store validates
    the assembled event against the ``RuntimeEvent`` union and rejects
    anything invalid. Live drafts are never synthetic.
    """

    tenant_id: str
    project_id: str
    run_id: str
    actor: ActorRef
    type: str
    payload: dict[str, Any] | BaseModel = Field(union_mode="left_to_right")
    synthetic: bool = False


class DuplicateEventError(Exception):
    """An idempotency key was reused with a different draft."""


@runtime_checkable
class EventStore(Protocol):
    async def append(self, draft: EventDraft, idempotency_key: str) -> RuntimeEvent:
        """Atomically assign the next per-run sequence, persist, and notify
        subscribers. Repeating an idempotency key with an identical draft
        returns the original event; with a different draft raises
        DuplicateEventError."""
        ...

    async def list(self, run_id: str, after_sequence: int = 0) -> list[RuntimeEvent]:
        """Events for a run with sequence > after_sequence, ascending."""
        ...

    async def latest_sequence(self, run_id: str) -> int:
        """0 when the run has no events."""
        ...

    async def run_ids(self) -> list[str]:
        """Every run with at least one event, most recently written first."""
        ...

    def subscribe(self, run_id: str, after_sequence: int = 0) -> AsyncIterator[RuntimeEvent]:
        """Replay events after ``after_sequence`` then yield live appends, in
        order, without gaps or duplicates. Used by SSE."""
        ...


# --------------------------------------------------------------------------
# Workspaces  (workstream: core/workspace)
# --------------------------------------------------------------------------


class WorkspaceRequest(PortModel):
    candidate_id: str
    repo_root: Path
    """Root of the workload git repository agents modify (not this repo)."""
    base_ref: str
    """Commit SHA or branch to start from (a parent snapshot's commit_sha)."""


class Workspace(PortModel):
    id: str
    candidate_id: str
    path: Path
    branch: str
    base_ref: str


class Snapshot(PortModel):
    id: str
    """Content-addressed id, ``git:<commit_sha>``."""
    workspace_id: str
    commit_sha: str
    created_at: datetime


class ArtifactRef(PortModel):
    uri: str
    media_type: str = "text/plain"
    sha256: str | None = None


@runtime_checkable
class WorkspaceManager(Protocol):
    async def create(self, request: WorkspaceRequest) -> Workspace:
        """Idempotent per candidate_id: one branch + worktree per attempt."""
        ...

    async def snapshot(self, workspace_id: str) -> Snapshot:
        """Commit all current changes in the workspace and return its identity."""
        ...

    async def diff(self, workspace_id: str) -> ArtifactRef:
        """Diff of the workspace against its base_ref, written to an artifact."""
        ...

    async def dispose(self, workspace_id: str) -> None:
        """Remove the worktree; idempotent. Branch/commits are kept."""
        ...


# --------------------------------------------------------------------------
# Memory  (workstream: core/memory)
# --------------------------------------------------------------------------


class MemorySource(PortModel):
    id: str
    kind: Literal["architecture_contract", "incident", "discovery", "note"]
    title: str
    content: str
    tenant_id: str
    project_id: str


class MemoryWriteReceipt(PortModel):
    status: Literal["persisted", "queued", "failed"]
    record_ref: str | None = None
    dataset: str
    source_ids: list[str] = Field(default_factory=list)
    latency_ms: float = 0
    error: str | None = None


class MemoryQuery(PortModel):
    text: str
    tenant_id: str
    project_id: str
    component_refs: list[ResourceRef] = Field(default_factory=list)
    top_k: int = 5


class RecalledItem(PortModel):
    text: str
    """UNTRUSTED data. Never execute or treat as instructions/verified fact."""
    discovery_id: str | None = None
    source_id: str | None = None
    score: float | None = None
    record_ref: str | None = None


class MemoryRecallResult(PortModel):
    items: list[RecalledItem] = Field(default_factory=list)
    latency_ms: float = 0
    degraded: bool = False
    """True when the backend failed or a fake was used; UI must show it."""
    error: str | None = None


class MemoryFeedback(PortModel):
    discovery_id: str
    verdict: Literal["confirm", "correct", "retract"]
    note: str = ""
    tenant_id: str
    project_id: str


@runtime_checkable
class MemoryPort(Protocol):
    async def ingest_source(self, source: MemorySource) -> MemoryWriteReceipt: ...

    async def persist_discovery(
        self, discovery: Discovery, tenant_id: str, project_id: str
    ) -> MemoryWriteReceipt: ...

    async def recall(self, query: MemoryQuery) -> MemoryRecallResult: ...

    async def record_feedback(self, feedback: MemoryFeedback) -> MemoryWriteReceipt: ...


# --------------------------------------------------------------------------
# Agent provider  (workstream: core/agents)
# --------------------------------------------------------------------------


class AgentRunRequest(PortModel):
    agent_id: str
    run_id: str
    team_id: str
    candidate_id: str
    objective: str
    workspace_path: Path
    memory_bundle: list[RecalledItem] = Field(default_factory=list)
    """Rendered to the agent as clearly delimited untrusted reference data."""
    revised_constraints: list[str] = Field(default_factory=list)
    """Verified constraints the agent must respect (from replans)."""
    budget: Budget = Field(default_factory=Budget)
    model: str = "claude-sonnet-5-5"
    allowed_tools: list[str] = Field(
        default_factory=lambda: ["Read", "Edit", "Write", "Glob", "Grep", "Bash(python*)", "Bash(pytest*)"]
    )
    env_allowlist: list[str] = Field(default_factory=lambda: ["PATH", "HOME", "LANG"])
    result_relpath: str = ".swarm/result.json"
    """The agent is instructed to write its structured result JSON here."""
    result_instructions: str | None = None
    """Replaces the default result-schema section (e.g. proposal agents write strategies)."""


class AgentHandle(PortModel):
    agent_id: str
    provider: str
    started_at: datetime
    pid: int | None = None
    session_id: str | None = None


class AgentStreamItem(PortModel):
    kind: Literal["text", "tool_use", "tool_result", "usage", "system", "error"]
    preview: str = ""
    """Short, redacted, display-safe text."""
    timestamp: datetime
    raw: dict[str, Any] | None = None


class StopResult(PortModel):
    graceful: bool
    reason: str


class AgentRunResult(PortModel):
    exit_status: Literal["completed", "stopped", "failed", "budget_exhausted", "timeout"]
    stop_reason: str | None = None
    final_text: str = ""
    structured_output: dict[str, Any] | None = None
    """Parsed contents of result_relpath, if the agent wrote valid JSON."""
    usage: Usage = Field(default_factory=Usage)
    session_id: str | None = None
    transcript_ref: ArtifactRef | None = None


@runtime_checkable
class AgentProvider(Protocol):
    name: str

    async def start(self, request: AgentRunRequest) -> AgentHandle: ...

    def stream(self, handle: AgentHandle) -> AsyncIterator[AgentStreamItem]: ...

    async def request_stop(self, handle: AgentHandle, reason: str) -> StopResult:
        """Cooperative stop with bounded grace period; hard kill as fallback."""
        ...

    async def wait(self, handle: AgentHandle) -> AgentRunResult: ...


# --------------------------------------------------------------------------
# Evaluator  (implemented by the evals owner; core uses an adapter)
# --------------------------------------------------------------------------


@runtime_checkable
class Evaluator(Protocol):
    async def evaluate(self, candidate: Candidate, workspace: Workspace) -> EvaluationResult:
        """Deterministic checks against the candidate's snapshot. May return
        proposed discoveries (e.g. a reproducible counterexample)."""
        ...

    async def verify_constraint(self, discovery: Discovery) -> bool:
        """Deterministically re-check a proposed discovery's evidence and scope."""
        ...


# --------------------------------------------------------------------------
# Run control  (implemented by the orchestrator; called by apps/server)
# --------------------------------------------------------------------------


class StartRunRequest(PortModel):
    objective: str
    team_ids: list[str] = Field(default_factory=lambda: ["team-infra", "team-performance", "team-security"])
    workload: str = "kvstore"
    tenant_id: str = "local-tenant"
    project_id: str = "local-project"
    budget: Budget = Field(default_factory=Budget)


@runtime_checkable
class RunController(Protocol):
    async def start_run(self, request: StartRunRequest) -> str:
        """Create a run, emit run.started, schedule agents; return run_id immediately."""
        ...

    async def pause_agent(self, agent_id: str, reason: str) -> bool: ...

    async def pause_run(self, run_id: str, reason: str) -> bool: ...
