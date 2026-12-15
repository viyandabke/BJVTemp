# Decision log

Record shared-interface and facilitation decisions here. Do not rewrite history; append superseding decisions.

## D-001 — Product nucleus

**Status:** accepted

Live targeted discovery propagation is the technical nucleus. Negative constraints, positive knowledge, and complementary implementations are all first-class signals. Constraint invalidation is the first demonstration, not the product limit.

## D-002 — Enforcement boundary

**Status:** accepted

LLMs propose; deterministic systems enforce. A failing test is a scoped counterexample, not universal proof. Only verified contradictions automatically pause affected work. Discoveries are reversible, supersedable, and auditable.

## D-003 — Canonical contracts

**Status:** accepted

Pydantic models are the source of truth. JSON Schema is generated, and TypeScript types are generated downstream. Runtime events use a discriminated union with server-authoritative IDs, per-run sequence numbers, timestamps, and schema versions.

## D-004 — Collaboration transport

**Status:** accepted for hackathon

Use SSE for server-to-client runtime events and HTTP for actions. Multiple browser clients share server-authoritative state. Authentication and CRDT editing are deferred unless required for the live demo.

## D-005 — Repository and provenance

**Status:** accepted

Normalize the downloaded scaffold into the repository root. Preserve the pre-implementation scaffold as baseline commit `b11ea59`; do not represent it as Entire-tracked agent implementation. Perform foundation work on `codex/facilitation-foundation` and do not push or merge without explicit authorization.

## D-006 — Initial workload boundary

**Status:** accepted

Use the concurrent key-value-store trap as an evaluation environment while keeping scheduler, memory, event, and agent interfaces domain-agnostic.

## D-007 — Foundation contract freeze

**Status:** accepted

Foundation commit observed: `0ebbbc5df23d1594d3ce0f1cf5df5654e850e46f` (`0ebbbc5`, `docs: publish parallel workstream briefs`). Pydantic models and the discriminated `RuntimeEvent` union are now the shared source of truth. Generated schemas and fixtures must not be hand-edited. Evaluation and frontend work may begin against these contracts. Compatibility-breaking changes require a decision entry and coordination with every consumer. This freeze covers shared contracts, not unfinished runtime features.

## D-008 — Event compatibility completion

**Status:** accepted

The typed actor envelope `actor: ActorRef(kind, id)` supersedes the initial
scalar `actor_id` sketch while preserving actor identity and adding origin
kind. Restore the required `agent.leased`, `constraint.verified`,
`frontier.pruned`, and `checkpoint.linked` variants to the canonical event
union. This is a coordinated compatibility completion: regenerate schemas and
notify every consumer before further event-contract changes.

## D-009 — Core-internal ports and parallel core workstreams

**Status:** accepted (12:02 PST)

Core is split into independent workstreams behind `engine/ports.py` (EventStore, WorkspaceManager,
MemoryPort, AgentProvider, Evaluator, RunController). Ports are core-internal, lead-owned, and not
part of the generated shared contracts. Each workstream owns disjoint files on its own branch and is
merged into `core` by the lead; `core` merges to `main` only when the vertical slice runs. See
`docs/coordination/CORE_WORKSTREAMS.md`.

## D-010 — Agent provider: Claude Code CLI, headless

**Status:** accepted

Agents run through the installed `claude` CLI (`-p --output-format stream-json`) using the user's
claude.ai login (usage counts against the plan; the CLI's dollar figure is an estimate). Agents get
only allowlisted environment variables plus HOME/USER/LOGNAME, project-only settings, and no MCP
servers. Worktrees separate files but are not a security sandbox.

## D-011 — Memory: Cognee Cloud

**Status:** accepted

Cognee runs as Cognee Cloud via `COGNEE_SERVICE_URL` + `COGNEE_API_KEY` in the gitignored `.env`.
Writes use `/remember` (searchable ~15 s later; a durable SQLite outbox tracks indexing); recall uses
CHUNKS search so operational ids round-trip through fenced record headers. One dataset per
tenant/project. Live load → process exit → fresh recall verified 12:09 PST.

## D-012 — Interim KV workload owned by the orchestrator workstream

**Status:** accepted, interim

The evals owner had not started the workload, so the orchestrator workstream builds a minimal KV
store with a disclosed, planted non-atomic `batch_write` and an interim `Evaluator` adapter. Evals may
replace both by implementing the `Evaluator` port; the runtime stays workload-agnostic.
