# Coordination status

Last updated: 2026-12-15 12:15 PST (core lead)

## Now

- `main` (origin) = foundation + teammate's Entire setup, merge commit `f294f95`.
- `core` (origin) = core runtime pieces, all merged and green: `pytest -q` → 134 passed, 2 skipped
  (live Claude and live Cognee tests are opt-in via `RUN_LIVE_CLAUDE=1` / `RUN_LIVE_COGNEE=1`).
- Chat B (Codex session) is building the orchestrator on `core-orchestrator`
  (`docs/coordination/CHAT_B_ORCHESTRATOR.md`). Critical path.
- Core handoff for any new lead session: `docs/coordination/CORE_HANDOFF.md`.

## Gate status

1. Contracts lock — done (foundation).
2. First vertical slice — components done and live-verified individually; orchestrator in progress.
3. First integration — event API ready for frontend (`create_app`, SSE `id: <sequence>`, `/runs/{id}/graph`).
4. Demo ready — pending orchestrator.
5. Final verification — pending (Snyk, submission audit).

## Previous status (foundation, 11:40)

## Repository state

- Primary checkout: `main` at baseline commit `b11ea59`.
- Foundation worktree: branch `codex/facilitation-foundation`.
- Evaluation worktree: branch `codex/evals` at
  `/Users/jt/.codex/worktrees/evals/BJVTemp`.
- Frontend worktree: branch `codex/frontend` at
  `/Users/jt/.codex/worktrees/frontend/BJVTemp`.
- Remote: configured as `origin`; no push is authorized.
- Entire CLI 0.14.1 is installed, authenticated, enabled for Codex, and configured to synchronize checkpoints to `origin` when pushed.
- Baseline provenance: the user-provided scaffold and specification existed before Entire was enabled. They were committed locally as `chore: establish pre-implementation baseline`. No preexisting session provenance is claimed.

## Current gate: contracts lock

Completed on the foundation branch:

- Flatten the downloaded starter directory into the repository root.
- Add durable agent handoff context and workstream briefs.
- Replace dual-maintained contracts with canonical Pydantic models and generated schemas.
- Validate typed replay fixtures and fixture API.

Foundation verification after the independent review fix pass:

- `.venv/bin/python scripts/generate_schemas.py --check` — passed.
- `.venv/bin/python -m pytest -q` — 38 passed.
- `.venv/bin/python -m compileall -q apps engine evals scripts` — passed.
- `git diff --check b11ea59` — passed across the complete foundation range.

The review fixes exclude inactive/terminal candidates and invalid dependency
edges from impact propagation, generate every public domain schema, restore
four specification-required event variants, reject non-object fixture input,
and keep synthetic references causally ordered. D-008 records the coordinated
event compatibility completion.

A focused Codex CLI session `01a27b2f-43b1-7f80-82c7-1d5623da42a6` reviewed and recorded the foundation contract freeze in D-007. Commit `a03a9e6` created and was inspected as Entire checkpoint `01M9XK0WYBNWPXYMD6YRT644DA`; Entire reports 0 redactions and one tracked decision file. The checkpoint has not been pushed and is not yet accessible on origin.

Parallel work may begin immediately in the attached evaluation and frontend
worktrees. Each branch starts from reviewed foundation commit `6ab4634` and
has its workstream brief in `docs/coordination/`. Shared contracts are
facilitator-owned and compatibility changes require a decision entry.

## External blockers

- GitHub repository import/mirroring in the Entire web application has not been verified.
- No push has been authorized, so checkpoint synchronization and teammate remote access are not yet proven.
- Cognee installation and provider credentials are not yet verified.
- Final teammate names and current implementation state are unknown; the local
  branches and worktrees are ready for assignment.
- The announced deadline is 3:30 PM PST unless an organizer grants an extension.

## Integration gates

1. **Contracts lock:** generated schemas, typed fixture, briefs, and full foundation tests pass.
2. **First vertical slice:** real agents, evaluated discovery, Cognee write/recall, impact propagation, real replan.
3. **First integration:** frontend consumes live SSE; evaluator runs against a real candidate snapshot.
4. **Demo ready:** fresh-start recall, synchronized clients, benchmark evidence, backup recording path.
5. **Final verification:** Entire checkpoint accessible after authorized push, Snyk evidence, no secrets, submission claims audited.
