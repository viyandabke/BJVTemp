# Core Runtime and Memory Workstream

Forward this document unchanged to the core-systems owner and their coding agent.

## Mission

Build the real, provider-independent control plane that turns verified discoveries into changes in active agent execution. The runtime must launch coding agents in isolated worktrees, persist operational state and ordered events, use Cognee as load-bearing memory, deterministically calculate discovery impact, and cause affected agents to genuinely replan and continue.

The concurrent key-value store is the first evaluation workload. Do not embed KV-specific logic in the scheduler, memory, provider, event-store, or API layers.

## Required reading

1. `InitialSpec.md`, especially sections 3.1–3.3, 5–9, 11, and 14.
2. `docs/PROJECT_CONTEXT.md`.
3. `AGENTS.md`.
4. `engine/models/domain.py` and `engine/models/events.py`.
5. `engine/scheduler/impact.py` and `tests/scheduler/test_impact.py`.
6. `engine/events/validation.py`, `fixtures/events.jsonl`, and `apps/server/main.py`.
7. `docs/coordination/INTEGRATION_CHECKLIST.md`.

## Ownership

You own:

- `engine/agents/**`
- `engine/runtime/**`
- `engine/scheduler/**`
- `engine/memory/**`
- `engine/graph/**`
- `engine/events/**`
- `apps/server/**`
- `tests/agents/**`
- `tests/runtime/**`
- `tests/scheduler/**`
- `tests/memory/**`
- `tests/graph/**`
- `tests/events/**`
- `tests/server/**`

You coordinate, but do not unilaterally edit:

- `engine/models/**`
- `engine/contracts.py`
- `scripts/generate_schemas.py`
- `packages/contracts/**` (generated only)
- `fixtures/events.jsonl`

Do not edit:

- `evals/**` or `tests/evals/**`
- `apps/web/**`
- `.entire/**` or `.codex/**`
- Benchmark result files produced by the evaluation owner

Shared-contract changes require a decision-log entry, regenerated schemas, contract tests, and notification to both evaluation and frontend owners.

## Existing canonical contracts

Import public types through `engine.models` or the compatibility surface in `engine.contracts`. Do not create parallel dataclasses or dictionaries for these entities.

Domain models include:

- `Project`, `Team`, `Goal`, `Run`, `Agent`
- `Budget`, `Usage`
- `Candidate`, `CandidateStatus`, `BehaviorDescriptor`
- `ApplicabilityScope`, `Assumption`, `AssumptionStatus`
- `DependencyEdge`, `DependencyKind`, `ResourceRef`, `ResourceKind`
- `Evidence`, `EvidenceKind`
- `Discovery`, `DiscoveryKind`, `DiscoveryStatus`
- `EvaluationResult`, `EvaluationOutcome`
- `BenchmarkResult`, `BenchmarkCondition`

Canonical runtime event types are:

- `run.started`
- `candidate.created`
- `candidate.status_changed`
- `agent.started`
- `agent.leased`
- `agent.output`
- `agent.paused`
- `agent.replanned`
- `evaluation.completed`
- `memory.recalled`
- `memory.persisted`
- `discovery.learned`
- `discovery.status_changed`
- `constraint.verified`
- `impact.analyzed`
- `knowledge.transferred`
- `candidate.fused`
- `frontier.pruned`
- `checkpoint.linked`
- `goal.updated`
- `budget.changed`
- `run.completed`

Every emitted event must use the typed `RuntimeEvent` discriminated union and envelope fields `event_id`, `schema_version`, `sequence`, `tenant_id`, `project_id`, `run_id`, `timestamp`, `actor`, and `synthetic`. Live events always set `synthetic=False`.

## Provider adapter

Create a narrow provider interface rather than integrating an entire coding platform:

```python
class AgentProvider(Protocol):
    async def start(self, request: AgentRunRequest) -> AgentHandle: ...
    async def stream(self, handle: AgentHandle) -> AsyncIterator[AgentStreamItem]: ...
    async def request_stop(self, handle: AgentHandle) -> StopResult: ...
    async def wait(self, handle: AgentHandle) -> AgentRunResult: ...
```

`AgentRunRequest` must include agent/run/team/candidate IDs, objective, snapshot/worktree path, applicable memory bundle, revised constraints, budget, provider/model, allowed tools, and environment policy. `AgentRunResult` must include exit status, structured output reference, resulting snapshot/diff reference, usage, and stop reason.

Implement one real adapter for the simplest installed Codex or Claude Code CLI. Keep CLI invocation, stream parsing, process management, and usage extraction inside the adapter. Tests use a deterministic fake adapter; live mode must never present the fake as real execution.

Cooperative cancellation is preferred. `request_stop` first signals a supported safe boundary and waits for a bounded grace period; hard process termination is a recorded fallback.

## Worktree manager

Expose a repository-isolation boundary:

```python
class WorkspaceManager(Protocol):
    async def create(self, request: WorkspaceRequest) -> Workspace: ...
    async def snapshot(self, workspace_id: str) -> Snapshot: ...
    async def diff(self, workspace_id: str) -> ArtifactRef: ...
    async def dispose(self, workspace_id: str) -> None: ...
```

Requirements:

- one explicit branch/worktree per candidate attempt;
- validated repository root and branch names;
- no shell interpolation of agent-controlled strings;
- idempotent creation/cleanup;
- content-addressed snapshot identity where practical;
- bounded commands and explicit environment allowlist;
- no claim that worktrees are security sandboxes.

Use containers or a remote sandbox only if readily available. Preserve the provider/workspace boundary so stronger isolation can replace local worktrees later.

## Operational event store

SQLite is authoritative for hackathon operational state. Cognee is not the run database.

Implement an append-only event store:

```python
class EventStore(Protocol):
    async def append(self, event: RuntimeEvent, idempotency_key: str) -> RuntimeEvent: ...
    async def list(self, run_id: str, after_sequence: int = 0) -> list[RuntimeEvent]: ...
    async def latest_sequence(self, run_id: str) -> int: ...
```

The store assigns strictly increasing per-run sequence numbers atomically, rejects conflicting duplicate event IDs, and returns the original result for a repeated idempotency key. Persist run, candidate, agent, discovery, lease, budget, and memory-outbox state in normalized tables or explicit repositories. Rebuildable UI projections may derive from the event log; scheduling decisions must use transactional operational state.

SSE reconnect accepts the client's last applied sequence and returns only later events after the authoritative graph snapshot.

## Cognee memory port

Define an interface whose production implementation calls real Cognee APIs:

```python
class MemoryPort(Protocol):
    async def ingest_source(self, source: MemorySource) -> MemoryWriteReceipt: ...
    async def persist_discovery(self, discovery: Discovery) -> MemoryWriteReceipt: ...
    async def recall(self, query: MemoryQuery) -> MemoryRecallResult: ...
    async def record_feedback(self, feedback: MemoryFeedback) -> MemoryWriteReceipt: ...
```

The real adapter must:

- use a persistent dataset/storage configuration;
- ingest `fixtures/architecture_contract.md` and `fixtures/historical_failure.md` as two distinct sources;
- preserve operational IDs, applicability, evidence references, provenance, and correction history;
- return explicit receipts or errors instead of silently falling back to a dictionary;
- treat recalled text as untrusted data;
- emit typed `memory.persisted` and `memory.recalled` events;
- expose latency and selected discovery IDs;
- support a load → process exit → fresh recall test.

A deterministic in-memory fake is allowed only in unit tests and explicit degraded/test modes. The live UI must expose degraded memory state rather than pretending Cognee succeeded.

Use a durable memory outbox so an agent result and operational discovery are not lost when indexing is delayed. Hard enforcement requires verified operational evidence; Cognee retrieval supplies applicable knowledge, not authority by itself.

## Scheduler and genuine replan sequence

Use the existing deterministic `analyze_impact(candidates, discovery) -> ImpactAnalysis`. Do not replace it with LLM similarity.

Required negative-discovery sequence:

1. Agent produces structured proposed `Discovery` plus real `Evidence`.
2. Evaluation owner’s deterministic `verify_constraint` approves or rejects the scoped claim.
3. Persist the discovery operationally and emit `discovery.learned`.
4. Queue Cognee persistence; after receipt emit `memory.persisted`.
5. Transition the discovery to `VERIFIED` and emit `discovery.status_changed`.
6. Call `analyze_impact`; emit `impact.analyzed` with direct IDs, downstream IDs, paths, and proposed actions.
7. For directly contradicted active candidates, request cooperative agent stop and emit `agent.paused` plus `candidate.status_changed`.
8. For downstream candidates, mark reassessment required; do not claim direct contradiction.
9. Create a new candidate snapshot/attempt. Recall applicable memory and build a bounded replan context containing the previous objective, current diff/snapshot, verified evidence, and revised constraints.
10. Start a real bounded provider turn. Emit `agent.replanned` only after the new execution actually starts, then stream real `agent.output` references.
11. Re-evaluate the new candidate and continue normal scheduling.

Required positive-discovery sequence:

1. Verify and persist an applicable positive discovery.
2. Select relevant active agents deterministically by declared components/interfaces and scope.
3. Deliver through `live_context`, `next_turn`, or `replan_context` according to provider capability.
4. Emit `knowledge.transferred` only when delivery succeeds.
5. Record whether the destination agent used the discovery in a resulting action/evaluation.

Superseded or retracted discoveries must cease hard enforcement. Preserve historical events and schedule reassessment/reopening where relevant.

## API surface

Replace fixture-only behavior incrementally while preserving fixture mode:

- `GET /health`
- `POST /runs`
- `GET /runs/{id}`
- `GET /runs/{id}/graph`
- `GET /runs/{id}/events?after_sequence=N`
- `POST /runs/{id}/pause`
- `POST /agents/{id}/pause`
- `POST /candidates/{id}/fork`
- `POST /discoveries/{id}/verify`
- `POST /discoveries/{id}/reject`
- `GET /runs/{id}/metrics`
- `GET /projects/{id}/memory`
- Team and goal-revision endpoints when their state is implemented

Mutations require idempotency keys. HTTP actions update operational state; clients never write authoritative graph state directly.

## Staged tasks and acceptance tests

### Stage 1: Event store and projections

- Test atomic per-run sequences under concurrent appends.
- Test repeated idempotency keys return one event.
- Test duplicate event ID conflicts are rejected.
- Test replay after a sequence and graph projection rebuild.
- Replace in-memory fixture-only routing with explicit fixture/live repositories.

Verification:

```bash
pytest tests/events tests/server -q
```

### Stage 2: Workspace and provider adapter

- Test workspace creation, validated names, snapshot/diff capture, idempotent cleanup, and command-injection rejection.
- Test provider lifecycle, streamed items, budgets, cooperative stop, hard-stop fallback, and crash/rate-limit reporting with the fake adapter.
- Add one opt-in smoke test against the installed real provider; skip with an explicit reason when credentials are absent.

Verification:

```bash
pytest tests/agents tests/runtime -q
```

### Stage 3: Cognee persistence and fresh recall

- Test both required sources ingest separately.
- Test discovery persistence preserves applicability/evidence/provenance.
- Test process restart/fresh adapter recalls the stored discovery.
- Test missing credentials, indexing failure, stale result, and outbox retry are explicit.
- Test recalled content cannot directly execute tools or become a verified constraint.

Verification:

```bash
pytest tests/memory -q
```

Run and document one real Cognee load/quit/recall smoke test outside the fake adapter.

### Stage 4: Negative propagation and real replanning

- Test proposed/unverified/mismatched-scope discoveries do not pause agents.
- Test verified direct contradiction pauses the direct candidate only.
- Test downstream candidates enter reassessment rather than direct invalidation.
- Test dependency paths and all emitted event payloads.
- Test a real provider turn starts from the revised snapshot/context and continues to evaluation.
- Test cancellation, worker crash, budget exhaustion, and retry idempotency.

Verification:

```bash
pytest tests/scheduler tests/runtime tests/server -q
```

### Stage 5: Positive transfer and multiplayer live integration

- Test deterministic relevance selection for positive discoveries.
- Test successful delivery emits `knowledge.transferred`; failed delivery does not.
- Test two SSE clients receive identical ordered live state and reconnect without duplicates.
- Test fixture mode remains explicitly synthetic and cannot contaminate live metrics.

Verification:

```bash
pytest tests/events tests/memory tests/runtime tests/server -q
pytest -q
python3 scripts/generate_schemas.py --check
python3 -m compileall -q apps engine evals scripts
git diff --check
```

## Definition of done

- At least two real coding agents execute distinct worktree candidates concurrently.
- A real scoped counterexample is deterministically verified and persisted.
- Direct and transitive impact are distinguished and visible through canonical events.
- At least one affected agent genuinely replans, executes, and reaches evaluation.
- Cognee ingests two sources, persists a runtime discovery, and changes a fresh agent’s plan after restart.
- Positive knowledge is delivered to a relevant agent and represented honestly.
- Operational state and events survive server restart and support idempotent replay.
- Two browser clients can consume the same authoritative live event stream.
- Fixture/test doubles are never represented as real live behavior.
- Core tests, full Python suite, schema check, compilation, and whitespace verification pass.
- No cross-owner files changed without an approved coordination decision.

## Handoff report template

```markdown
Core runtime handoff
- Branch/commit range:
- Owned files changed:
- Canonical contract/schema version consumed:
- Commands run and exact results:
- Real provider adapter and model:
- Worktree/isolation behavior verified:
- Operational database/event-store state:
- Cognee dataset/configuration (no secrets):
- Two sources ingested:
- Fresh-recall evidence:
- Negative propagation/replan evidence:
- Positive-transfer evidence:
- API endpoints exercised:
- Entire checkpoint ID:
- Contract change requests:
- Known limitations/blockers:
```
