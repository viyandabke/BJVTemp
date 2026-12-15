# Core lead handoff (written 13:31 PST by the core-lead Claude session; time from `date`)

You are the next **core lead** for Jay. Run `date` first. **Submit by 3:30 PM PST** (presentations 4:15).
Read this file, then `docs/DIRECTION.md` (truth rules), then `docs/coordination/STATUS.md` ("Frontier mode, live").
Environment, rules and the secret scan are in `docs/coordination/CORE_HANDOFF.md` and still apply.
`NEXT_PHASE.md` steps A–D are **done**; don't rebuild them.

## State at handoff
- `main` = `core` on origin (see `git log -1 origin/main`). Tag `demo-safe` = old reactive demo (`a511b2d`).
- Lead worktree `/Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core` (branch `core`), Python `.venv/bin/python`.
  `.env` is a symlink to the main checkout's `.env` (Cognee keys); never print it.
- `pytest -q`: 262 passed, 5 skipped.
- **Agents run on Jay's claude.ai login** via the headless `claude` CLI (no API key; env allowlist is PATH/HOME/LANG/USER/LOGNAME).
  `cost_usd` values are API-price estimates the CLI reports, not charges. They use Jay's subscription limits, so large batches can
  hit usage limits partway through.

## What was built this session (all on main)
| Piece | Where | Notes |
|---|---|---|
| Predicate registry | `workloads/kvstore/predicates.json` | `kv.batch_write.atomic` (fails in seed), `kv.increment.atomic` (holds). Neutral descriptions. Not in the agent seed. |
| Multi-predicate evaluator v3 | `engine/runtime/evaluator_adapter.py` (built by Codex, branch `core-predicates`, merged) | One discovery per contradicted predicate. `verify_constraint` checks only the discovery's own predicate. **D-018:** FAIL only if unit tests fail or a *declared* predicate is contradicted. |
| Frontier mode | `engine/runtime/orchestrator.py` (`mode="frontier"`) | Propose (haiku, 6 turns, read-only, `kvstore.py` inlined) → queued candidates (round-robin by team; "simplified frontier, not MAP-Elites") → `agent.leased` → max 2 running → verified discovery prunes queued (`frontier.pruned`, never started), pauses or replans running ones (child goes to the front of the queue). Pre-flight re-verifies recalled discoveries for every registered key and prunes before any agent starts. |
| Contract (D-017) | `CandidateCreatedPayload.strategy/assumption_keys/hypotheses` | Optional and additive. The graph projection copies them onto nodes. |
| Launcher | `scripts/demo_run.py`, `scripts/demo_fresh_recall.py` | **Frontier is the default since 13:30.** `--mode reactive` = demo-safe. `--proposals workloads/kvstore/example_proposals.json` = scripted proposals, live execution (labeled in events). `Orchestrator()` itself still defaults to reactive. |
| Docs | `FRONTEND_API.md` (frontier section), `STATUS.md`, `DECISIONS.md` D-017/D-018, `CODEX_PREDICATES.md` | |

**Live evidence:** `run-c01aaddcdae7` (frontier, live proposals, Cognee). 6 strategies were declared, 3 relying on batch_write.
All 3 were pruned before start by the pre-flight check, and the 3 increment strategies all validated. `run-7d5aa09d66db` is the
earlier failed propose step, since fixed. Events are in the core worktree at `artifacts/frontier-smoke/events.sqlite` (gitignored).

## Open items, in priority order
1. **Snyk at the 3:00 freeze** (`snyk test` + `snyk code test`). The CLI isn't installed; ask Jay. Put sanitized summaries in `docs/security/`.
2. **Entire decision checkpoint + submission claims audit** (3:00). Every claim needs a run id or test. Use the pitch wording in `NEXT_PHASE.md`.
   Don't claim tokens saved, formal soundness or MAP-Elites.
3. **Precision caveat to disclose, or fix if time allows:** `single-lock-batch-fix` *repairs* batch_write but declared
   `relies_on: kv.batch_write.atomic`, so it was pruned. Option: tell proposers to list only predicates the approach needs **without
   changing them**, and to list repairs as hypotheses. If you change the prompt, rerun one smoke run and report both runs.
4. **Optional live runs, each needing Jay's OK right before:** (a) the scripted worked example live
   (`--proposals workloads/kvstore/example_proposals.json`) to show the in-session prune (P1/S1) on video; (b) `--no-memory` frontier
   for the in-session-vs-pre-flight contrast. **Rule D-016: no benchmark or multi-run comparison without Jay's explicit OK immediately before.**
5. **Proposal-agent usage isn't recorded** (no `agent.started` for proposal agents, and their tokens aren't in any event). Disclose it, or
   add it to the run summary if needed.
6. **Frontend:** the teammate pushed `origin/frontend/mockups` (docs and SVGs only). They need `FRONTEND_API.md` § Frontier mode.
   Jay is coordinating.
7. **Cross-team inconsistencies to resolve with Jay (not edited by the lead):**
   - D-016 says the evals owner builds the live `AgentPolicy` adapter. `docs/evals/README.md` lists it as engine + evals.
   - `docs/evals/README.md` says `cognee` isn't installed and `.env` has no Cognee keys. Both are present in the core worktree
     (`cognee` 1.6.2, both keys set), so that's probably true only of the evals worktree.

## Rules learned this session (keep)
- **Timestamps in docs and commits come from `date`, never estimates.** Two estimated times got into docs and one into a pushed merge
  message (corrected in `DECISIONS.md`). Teammates noticed.
- Fetch before claiming branch state; the evals owner pushes often, sometimes straight to `main`.
- Push `main` only with Jay's explicit OK. Before every push run the secret scan in `CORE_HANDOFF.md` (all counts must be 0), then
  `git push origin core`, then `git push origin core:main` when approved, then `git -C /Users/jt/Desktop/Projects/BJVTemp merge --ff-only core`
  (the main checkout must be clean).
- To parallelize, give Codex disjoint files and a written interface (see `CODEX_PREDICATES.md`), and trial-merge its work in a
  scratch worktree before merging.
- Single smoke runs to validate a change are fine (about 1–2 minutes; coding agents about $0.10 estimated per run).
