# Multiplayer Frontend Workstream

Forward this document unchanged to the frontend owner and their coding agent.

## Mission

Build the shared engineering workspace that makes reactive collective intelligence visible. The primary experience is a live, expanding solution-space graph—not a generic analytics dashboard. Multiple browser clients must observe the same server-authoritative state, inspect real agent activity, and act through HTTP controls.

The frontend must support two explicit modes through one typed client:

- fixture replay for independent development, always labeled synthetic;
- live SSE plus HTTP controls for the real runtime.

## Required reading

1. `InitialSpec.md`, especially sections 3.2, 4, 6, 9, 11, and 14.
2. `docs/PROJECT_CONTEXT.md` when present.
3. `AGENTS.md` when present.
4. Generated schemas in `packages/contracts/`.
5. `fixtures/events.jsonl`.
6. `docs/coordination/INTEGRATION_CHECKLIST.md`.

## Ownership

You own:

- `apps/web/**`
- `tests/web/**` or frontend tests colocated under `apps/web/`
- Frontend-specific assets and documentation under `docs/frontend/**`

Do not edit without coordination:

- `engine/**`
- `evals/**`
- `apps/server/**`
- `fixtures/events.jsonl`
- `packages/contracts/**` (generated only)
- `.entire/**` or `.codex/**`

If the live API or generated schemas cannot express a required view, send an exact compatibility request to the integration owner. Do not create a divergent handwritten event model.

## Stack and contract boundary

Use React, TypeScript, Vite, and React Flow unless the repository has already locked an equivalent stack. Generate or derive TypeScript types from `packages/contracts/*.schema.json`. Handwritten view models may add derived UI state but must retain canonical IDs and event fields.

Implement one client interface:

```ts
interface RuntimeClient {
  getGraph(runId: string): Promise<GraphSnapshot>;
  subscribe(runId: string, afterSequence?: number): AsyncIterable<RuntimeEvent>;
  launchRun(input: LaunchRunInput): Promise<Run>;
  pauseAgent(agentId: string): Promise<void>;
  forkCandidate(candidateId: string): Promise<Candidate>;
  reviewDiscovery(discoveryId: string, decision: "verify" | "reject"): Promise<Discovery>;
}
```

Provide `FixtureRuntimeClient` and `LiveRuntimeClient` implementations. Components receive the interface, never fetch fixtures directly.

Expected server surfaces:

- `GET /health`
- `POST /runs`
- `GET /runs/{id}`
- `GET /runs/{id}/graph`
- `GET /runs/{id}/events` (SSE, ordered per run)
- `POST /agents/{id}/pause`
- `POST /candidates/{id}/fork`
- `POST /discoveries/{id}/verify`
- `POST /discoveries/{id}/reject`
- `GET /runs/{id}/metrics`
- Memory/team/goal-revision endpoints when added by the core owner

## Visual model

The main canvas distinguishes:

- solid ancestry/refinement/fusion edges;
- dashed causal propagation edges;
- team-colored active branches;
- red verified invalidation or paused branches;
- amber hypotheses or reassessment required;
- green validated candidates;
- purple novelty, positive-transfer, or fused directions;
- visible agent activity and current execution state.

Do not present the graph as a simple task tree. Preserve the solution-space framing through honest behavior descriptors and strategy categories. Screen position is not proof of progress. Quantitative coverage appears only when the server supplies a finite descriptor schema and measured eligible bins.

Required inspection surfaces:

- candidate objective, status, parents, team, goal version, snapshot, and diff reference;
- assumptions and typed dependency edges;
- discovery kind, status, applicability, evidence, provenance, and correction history;
- agent status and streamed session output where authorized;
- memory query, recalled records, applicability, and resulting decision;
- budgets, costs, evaluation summary, and event timeline.

Required core controls are launch, pause, inspect, fork, and verify/reject discovery. Redirect and fusion are secondary after the live vertical slice.

## Event handling requirements

- Validate fixture events before rendering.
- Reject or surface unsupported schema versions and unknown event types.
- Apply events idempotently by `event_id`.
- Enforce monotonic per-run sequence handling; reconnect from the last applied sequence.
- Fetch a graph snapshot before or during reconnect, then apply only subsequent events.
- Keep server execution state authoritative across multiple clients.
- Never broadcast or render raw private transcripts unless the server explicitly authorizes them.
- Display an unmistakable persistent banner and event badges in fixture mode.

## Staged tasks

### Stage 1: Typed shell and fixture replay

- Initialize the app and test runner.
- Generate/derive TypeScript types from canonical schemas.
- Implement `RuntimeClient` plus fixture replay.
- Render the complete synthetic sequence with a persistent synthetic banner.

### Stage 2: Live graph and inspection

- Implement React Flow graph state driven by canonical events.
- Add team/agent presence, status transitions, propagation edges, and timeline replay.
- Add candidate/discovery/memory/session inspection panels.

### Stage 3: Multiplayer controls

- Implement `LiveRuntimeClient` over HTTP and SSE.
- Add launch, pause, fork, and discovery-review controls with loading/error states.
- Verify two or more browser tabs converge on the same server-authoritative state.

### Stage 4: Solution-space projection and polish

- Add defined behavior descriptors, promising/understood/invalidated regions, and positive-transfer visuals when live data exists.
- Add fusion/redirect controls only after the core controls work.
- Add filters, search, fit-to-selection, and demo-focused layout stability.

## Verification

Use the repository's chosen package manager consistently. Minimum commands should cover:

```bash
npm test
npm run build
npm run lint
```

Required tests:

- canonical fixture renders expected nodes and causal edges;
- duplicate event IDs are idempotent;
- out-of-order sequences are rejected or buffered explicitly;
- reconnect resumes after the last applied sequence;
- unknown event/schema versions surface an error;
- fixture mode is unmistakably labeled;
- two client stores fed the same snapshot/events converge;
- pause/fork/review controls invoke the typed client and handle failures.

## Definition of done

- Fixture and live modes share the same typed components and client interface.
- The primary screen is an interactive solution graph with correct ancestry versus propagation semantics.
- Negative and positive knowledge transfer are both visually represented.
- Multiple tabs converge on server-authoritative state.
- Candidate, evidence, memory, metrics, and permitted agent output are inspectable.
- Synthetic activity cannot be mistaken for a live run.
- Tests, lint, and production build pass.
- No handwritten canonical event model diverges from generated schemas.

## Handoff report template

```markdown
Frontend handoff
- Branch/commit:
- Owned files changed:
- Package manager/runtime versions:
- Commands run and exact results:
- Fixture flow demonstrated:
- Live endpoints exercised:
- Multi-tab verification:
- Generated schema version consumed:
- Screenshots/demo notes:
- Contract/API change requests:
- Known limitations/blockers:
```

