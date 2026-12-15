# READ FIRST — project name undecided
Build a multiplayer, memory-driven search runtime for autonomous software engineering. Read docs/SPEC.md and docs/HACKATHON.md before implementation. The live deadline announced at opening is 3:30 PM PST Dec 15, 2026 (written rules previously said 4:30; confirm extensions with organizer).

## Before coding
Verify Entire is installed, repository mirrored and `entire enable -y` has run; run `entire status`. Do not generate fake provenance. Make a tracked commit, push checkpoints and save a real decision checkpoint. If untracked work already exists, disclose to mentor. Never commit credentials. Entire is required build provenance, not a runtime dependency.

## Team ownership
- Engine owner (Jay): engine/, apps/server/ — real agent adapters, scheduler, DAG, Cognee, dependency matching, event API.
- Evals owner: evals/ — standalone workload, evaluator, evidence verification, baseline and measurements, Snyk scans.
- Workspace owner: apps/web/ — live graph, teams, controls, sessions, memory inspector, benchmark display.
- packages/contracts/ is shared; coordinate any schema changes first. Fixtures are synthetic, never present them as actual runs. Use distinct branches/worktrees; do not edit other owners' files without agreement.

## Non-negotiable behavior
LLMs propose; deterministic checks enforce. Only scoped, verified contradictions can pause or prune work; unknowns are hypotheses. A failing test is not a general proof. Cognee must be called at runtime and persist across restarts. Every UI execution event must correspond to actual runtime activity outside explicit fixture mode. Budget and isolate agent execution. Do not expose host secrets or untrusted shell access. Maintain a working vertical slice before expanding. Run tests before merging.

## Interfaces
Canonical shared JSON Schema: packages/contracts/runtime-event.schema.json and candidate.schema.json. Python interfaces in engine/contracts.py. Evaluation owner implements evaluate and verify_constraint in evals/api.py. Server exposes GET /health, GET /runs/{id}/graph, GET /runs/{id}/events (SSE), POST /runs, and controls for pause/fork as implemented. Frontend can replay fixtures/events.jsonl immediately. Agree on real provider and auth configuration before launch.
