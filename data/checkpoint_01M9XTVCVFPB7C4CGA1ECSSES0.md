# Entire checkpoint 01M9XTVCVFPB7C4CGA1ECSSES0

Source: `entire checkpoint explain 01M9XTVCVFPB7C4CGA1ECSSES0` (excerpt; author contact removed), linked to commit
4d8e6bf "fix(frontier): a claimed repair must hold on the candidate's own snapshot (D-019)".

- Checkpoint ID: 01M9XTVCVFPB7C4CGA1ECSSES0
- Commit: 4d8e6bf
- Created: 2026-12-15 21:48 UTC (13:48 PST)
- Files: docs/coordination/DECISIONS.md, docs/coordination/FRONTEND_API.md, engine/runtime/orchestrator.py,
  tests/runtime/test_frontier.py

## Decision recorded in this checkpoint (docs/coordination/DECISIONS.md)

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
