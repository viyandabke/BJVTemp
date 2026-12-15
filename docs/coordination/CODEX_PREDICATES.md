# Codex handoff: predicate registry + multi-predicate evaluator (NEXT_PHASE step A)

Written about 13:10 PST by the core lead (Claude), who is building steps B and C (`engine/runtime/orchestrator.py`) **in
parallel**. Submission deadline is 3:30 PM PST. Aim to finish by **13:55**.

## Where to work
- Worktree: `/Users/jt/.codex/worktrees/core-predicates/BJVTemp`, branch `core-predicates` (cut from `core`).
- Python: `/Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core/.venv/bin/python` (shared env). No
  Cognee and no live agents needed for this task.
- Read first: `docs/coordination/NEXT_PHASE.md` (step A, "Worked example", "Acceptance") and `docs/DIRECTION.md`
  ("Truth rules"). Don't reopen the decisions listed there.

## You own (only these files)
- `workloads/kvstore/predicates.json` (new), `workloads/kvstore/probe.py`
- `engine/runtime/evaluator_adapter.py`
- `tests/workloads/test_kvstore.py`, `tests/runtime/test_orchestrator_evaluator.py`, and new test files under
  `tests/workloads/` or `tests/runtime/test_evaluator_*.py`

**Do not edit** `engine/runtime/orchestrator.py` (the lead adds `predicates.json` to the seed ignore list there),
`tests/runtime/test_orchestrator.py`, `engine/models/**`, `packages/contracts/**`, `evals/**`, `apps/**`, `fixtures/**`.

## Interface (the lead codes against this, so keep it exactly)

`workloads/kvstore/predicates.json`:
```json
{
  "predicates": [
    {"key": "kv.batch_write.atomic", "description": "concurrent batch_write calls never lose an update",
     "component": "kvstore.batch_write"},
    {"key": "kv.increment.atomic", "description": "concurrent increment calls never lose an update",
     "component": "kvstore.increment"}
  ]
}
```
Neutral descriptions only. Never put a truth value or hint in this file (agents see the descriptions).

## Tasks (tests first; commit body has `Decision:` and `Verified:` lines)
1. **Probe:** add `--predicate` to `probe.py` (default `kv.batch_write.atomic`). Add an `increment` mode that uses the same
   barrier/yield approach around `increment(key, 1)`. JSON output stays `{atomic, expected_total, actual_total, thread_count,
   iterations}` plus `"predicate": <key>`; exit 1 iff not atomic. In the seed, `increment` holds (exit 0) and `batch_write`
   fails (expected 32, actual 8).
2. **Evaluator:** `InterimKVEvaluator` loads the registry from the **trusted** harness dir (`TRUSTED_HARNESS / "predicates.json"`,
   never the candidate workspace). `evaluate()` runs unit tests, then the probe once per registered predicate (keep the
   scratch copy and the harness overwrite). It emits **one proposed `Discovery` per contradicted predicate**, with:
   - `contradicted_assumption.key = <predicate key>`
   - scope `component_refs = [ResourceRef(COMPONENT, <predicate component>)]`
   - `snapshot_id` = base ref, as today
   - evidence `source_ref` = the exact probe command including `--predicate`
   - summary naming the predicate
   Record the snapshot per discovery as today.
3. **Outcome rule (D-018: Jay asked the lead to decide):** `FAILED` if unit tests fail **or** a predicate listed in
   `candidate.assumptions` (by key) is contradicted. Otherwise `PASSED`, even if another predicate is contradicted; that
   contradiction is still emitted as a discovery. `ERROR` stays as today for unparseable probe output. Rationale: a candidate
   is judged on what it declared; contradictions it didn't rely on are knowledge, not its failure.
4. **`verify_constraint`:** dispatch on `contradicted_assumption.key`. Accept any registered key, rerun only that predicate's
   probe on the recorded snapshot (keep the HEAD and clean-diff check), and reject unregistered keys.
   `_is_reproduced_counterexample` must validate the predicate-specific expected/actual totals, not a hardcoded 32/8 for
   every predicate.
5. Bump `EVALUATOR_VERSION` to `"3"`.

## Tests that must exist
- Seed workspace: exactly one discovery (`kv.batch_write.atomic`) and none for `kv.increment.atomic`. `verify_constraint` → True.
- A workspace with `increment` made non-atomic (test-only mutation) → an `increment` discovery whose `verify_constraint` → True.
- A candidate declaring only `kv.increment.atomic` on the seed → `PASSED` with a `batch_write` discovery attached.
  A candidate declaring `kv.batch_write.atomic` → `FAILED`.
- A discovery with an unregistered key → `verify_constraint` False.
- An agent edit to `probe.py` or `predicates.json` in the workspace has no effect (trusted copies win).
- Existing reactive tests stay green: `.venv/bin/python -m pytest -q` (the lead's baseline is 244 passed, 5 skipped).

## Done
- Run the full `pytest -q` and commit on `core-predicates`. **Don't push and don't merge.** Tell Jay the commit SHA and the test
  count; the lead merges into `core` with `--no-ff`.
- Never print `.env` values. No benchmarks and no paid runs.
