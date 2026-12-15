# Coordination status

Last updated: 2026-12-15 12:15 PST (core lead)

## Repairs vs. assumptions (13:50 PST by `date`, core lead)

- `e79229c`: proposals list `repairs` separately from `relies_on`. A repaired key never prunes. The frontier summary now
  reports proposal-agent tokens.
- **`run-cc411e19421f`** (13:43–13:45, live proposals, Cognee): **0 of 6 pruned**. The pre-flight re-verified the recalled
  `batch_write` discovery, but no strategy declared it relied on `batch_write` unchanged: 3 declared repairs, 3 avoided it.
  `thread-local-buffer-with-atomic-batch` claimed to repair `batch_write`, left it non-atomic (trusted probe 8/32), and
  passed. Proposal agents: 95430 input / 10314 output tokens.
- `4d8e6bf` (D-019): an unfulfilled repair claim now FAILS the candidate. Covered by a test; not yet seen in a live run.
- Snyk: see `docs/security/SNYK.md` (deps scanned; Snyk Code isn't enabled for the org).

## Frontier mode, live (13:29 PST, core lead)

On `main`. Since 13:30, frontier is the default for `scripts/demo_run.py`; `--mode reactive` gives the `demo-safe` behavior.

- **`run-c01aaddcdae7`** (live proposals, live execution, Cognee on, `synthetic=false`): two haiku proposal agents
  declared 6 strategies. 3 relied on `kv.batch_write.atomic` (infra `single-lock-transfer`, infra `batch-write-transfer`,
  performance `single-lock-batch-fix`) and 3 on `kv.increment.atomic`. The pre-flight check recalled the earlier
  batch_write discovery from Cognee, re-verified it on this run's base snapshot (`deterministic-verifier:preflight`), and
  `frontier.pruned` removed the 3 batch_write candidates **before any agent started**. The 3 increment candidates ran
  2 at a time and all validated. Summary: "3 of 6 candidates pruned before start".
- **Caveat on precision (honest):** `single-lock-batch-fix` proposed *repairing* batch_write and declared it relies on
  `kv.batch_write.atomic`. Pruning it is consistent with what it declared, but a strategy that repairs a predicate arguably
  shouldn't be pruned for it. That's a prompt and declaration-semantics issue, not a verifier error. Report it; don't hide it.
- **`run-7d5aa09d66db`** (earlier smoke): both proposal agents ran out of turns (3) and the run fell back to assumption-free
  candidates, as its events say. Fixed in `5a32188` (source inlined, 6 turns).
- The worked example (scripted proposals, I1/I2/P1/P2/S1) is covered by `tests/runtime/test_frontier.py` with fake agents
  and the real evaluator. It hasn't been run live yet.
- The coding agents run on Jay's claude.ai login via the Claude Code CLI. `cost_usd` values are API-price estimates reported
  by the CLI, not charges.

## Now (12:40 PST, core lead)

Live vertical slice WORKS on `core` (orchestrator merged, `f271dc9`; fixes `230c9e0`, `8b2ce57`, `45391c8`).
Real Claude agents + Cognee Cloud + SQLite events, 2 teams, all events `synthetic=false`:

| Run | Memory | What happened |
|---|---|---|
| `run-a2dcbf055915` (12:28) | Cognee (empty of discoveries) | infra candidate fails trusted probe → discovery verified → Cognee write → performance agent paused → replan (haiku) makes batch_write atomic → passes, accepted. 45 s. |
| `run-ef5b1835e756` (12:34, fresh process) | Cognee recall | prior discovery recalled → preflight re-verifies it on base snapshot → both teams start constrained → no pause/replan; infra passes first try. |
| `run-a41cbc905fa8` (12:37, fresh process) | `--no-memory` (FakeMemory, degraded) | same as first run: contradiction rediscovered, pause, replan. |

Commands: `.venv/bin/python scripts/demo_run.py --start` (server + run),
`.venv/bin/python scripts/demo_fresh_recall.py [--no-memory]` (headless fresh process; same event DB).
Frontend API: `docs/coordination/FRONTEND_API.md`. Snyk deferred to the 3:00 freeze.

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
