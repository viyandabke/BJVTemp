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

## D-013 — Keep the interim kvstore workload for the runtime demo

**Status:** accepted (Jay, 12:55)

The runtime keeps `workloads/kvstore` and `InterimKVEvaluator` (trusted harness copy, seed without
answer key). The evals owner's `concurrent_kv` ladder (L0–L8) stays standalone evidence for the
verifier design. Switching workloads would rework agent tasks for little demo gain this late.

## D-014 — Agent-declared assumptions against a predicate registry

**Status:** accepted (Jay, 12:55)

Agents choose strategies and declare which registered predicates (neutral descriptions, no truth
values) each strategy relies on. Only registered predicates with executable checks can hard-prune;
anything else is a recorded hypothesis that may only affect priority. Replaces the hardcoded
`TEAM_PROFILES` assumptions.

## D-015 — Lightweight frontier: propose → queue → execute

**Status:** accepted (Jay, 12:55)

Proposals become QUEUED candidates; a bounded scheduler leases them; verified constraints prune
queued candidates before they start (`frontier.pruned`) and pause/replan running ones. Simplified
priority, disclosed as not MAP-Elites. Shipped behind `mode="frontier"` until a live smoke run passes;
`demo-safe` tag preserves the reactive demo.

## D-016 — Benchmark runs are gated

**Status:** accepted (Jay, 12:55)

No paid benchmark or multi-run comparison without Jay's explicit OK immediately before running.
Single smoke runs to validate a change are allowed. The evals owner builds the live `AgentPolicy`
adapter and the Cognee on/off hook.

## D-017 — `candidate.created` carries declared strategy and assumptions (additive)

**Status:** accepted (Jay, in the core-lead session, between 13:03 and 13:15)

`CandidateCreatedPayload` gains optional `strategy` (string|null), `assumption_keys` (registered
predicate keys) and `hypotheses` (unregistered free text). Defaults keep old events valid. The graph
projection copies them onto nodes. Frontend: show the strategy and the declared keys on each candidate;
hypotheses never prune.

## D-018 — Candidates are judged on what they declared

**Status:** accepted (Jay asked the lead to make its best guess, between 13:03 and 13:15)

The evaluator FAILS a candidate if its unit tests fail or a predicate **it declared** is contradicted.
Contradictions of other registered predicates are still emitted as discoveries (knowledge), but do not
fail that candidate. Work is split: Codex builds step A on `core-predicates` (`CODEX_PREDICATES.md`),
and the lead builds B+C on `core`.

Correction (lead): commit `039be3f`'s parent merge message says "Jay approved 13:08". That time was
estimated, not read from a clock. The approval came between 13:03 and 13:15.

## D-019 — Repairs are separate from assumptions and are checked after the run

**Status:** accepted (Jay approved the precision fix and one smoke run between 13:40 and 13:43 by `date`; this rule was written at 13:48)

Proposals list `relies_on` (predicates that must hold in the current code, unchanged) separately from `repairs`
(predicates the strategy makes true itself). A repaired key never becomes an assumption, so it never prunes or pauses
the candidate. Instead the candidate **FAILS** if the predicate it claimed to repair is still contradicted on its own
snapshot. That's a third FAIL condition alongside D-018's two. It's enforced by the orchestrator using the evaluator's
per-predicate discoveries, and recorded as `metrics.repair_claims_failed` plus the final status reason.
Evidence: `run-c01aaddcdae7` pruned the repair strategy `single-lock-batch-fix`. `run-cc411e19421f` (13:43–13:45, repairs
field but no post-run check) pruned 0 of 6, but `thread-local-buffer-with-atomic-batch` claimed the repair, left
`batch_write` non-atomic (the trusted probe gives actual_total 8 of 32), and passed. The post-run check closes that gap.

## D-020 — Project name: Groundhog

**Status:** accepted (team, 2026-12-15)

The project is named **Groundhog**. This settles the "name undecided" placeholder in `README.md`, `CLAUDE.md`,
`docs/SPEC.md` and `docs/PROJECT_CONTEXT.md`. `InitialSpec.md` is kept as the original specification and is not edited.
The repository stays `viyandabke/BJVTemp`.
