# Codex handoff: workload spec, so the runtime is a framework and not a single demo

Written at 13:57 PST by `date`, by the core lead (Claude). **Hard stop 14:45 PST.** If the work isn't green by then, commit what
passes, report, and stop. The freeze is 15:00 and the submission is due 15:30.

## Where to work
- Branch `core-workload` (already created from local `core`; it is **not on origin**). Run
  `git -C /Users/jt/Desktop/Projects/BJVTemp worktree add /Users/jt/.codex/worktrees/core-workload/BJVTemp core-workload`.
- Python: `/Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core/.venv/bin/python`. Baseline: `pytest -q` gives 268 passed, 5 skipped.
- Read first: `docs/DIRECTION.md` ("Truth rules"), `docs/coordination/DECISIONS.md` D-017…D-019, and
  `tests/runtime/test_frontier.py` (the pattern to copy: fake agents, real evaluator).
- **Don't** run live agents, `scripts/demo_*.py`, benchmarks or Cognee. Don't push. Don't read or print `.env`.

## Why
Today "framework" is true only of the architecture. The kvstore specifics are hardcoded in about 20 places in 2 files:
- `evaluator_adapter.py`: `TRUSTED_HARNESS` = `workloads/kvstore`, `HARNESS_FILES`, `UNIT_COMMAND`, `_probe_command` with
  `--threads 4 --iterations 8`, and the kvstore-specific JSON checks in `_is_reproduced_counterexample`.
- `orchestrator.py`: `start_run` rejects any workload other than `"kvstore"`, `_propose_team` inlines `kvstore.py`,
  `TEAM_OBJECTIVES`, the `"kvstore.batch_write"` defaults in `_scope`/`_component_refs`, and the ignore list in
  `_seed_repository`.

## Goal
**Frontier mode** works for any workload directory that has a `workload.json`, with no kvstore constants on that path.
**Reactive mode** (the old demo) can stay kvstore-only, but it must fail clearly on other workloads.

## Interface: `workloads/<name>/workload.json` (keep these keys)
```json
{
  "name": "kvstore",
  "hidden": ["README.md", "probe.py", "predicates.json", "example_proposals.json", "workload.json"],
  "trusted_files": ["predicates.json", "probe.py", "test_contract.py"],
  "unit_command": ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_contract.py"],
  "probe_command": ["{python}", "probe.py", "--predicate", "{key}", "--threads", "4", "--iterations", "8"],
  "proposal_context_files": ["kvstore.py"],
  "objectives": {"team-infra": "...", "team-performance": "...", "team-security": "..."}
}
```
- `hidden` files are never copied into the agent seed. `trusted_files` are copied from the workload over the candidate's copy
  before evaluation, so agents can't tamper with them. `{python}` becomes `sys.executable` and `{key}` the predicate key.
  `predicates.json` keeps its current format.
- **Generic probe contract:** exit 0 means the predicate holds. Exit 1 with a last stdout line of JSON
  `{"predicate": <key>, "holds": false, ...}` means a reproduced counterexample. Anything else is ERROR (as today).
  Add `"holds"` to the kvstore probe's output (additive; keep the existing fields). The kvstore-specific total/thread checks
  can stay as an extra check that applies only when those fields are present.
- New module `engine/runtime/workload.py` with `WorkloadSpec` and `load_workload(path_or_name)`. A name resolves to
  `workloads/<name>/workload.json`.
- `scripts/demo_run.py --workload <name-or-path>` (default `kvstore`). Pass it through to `StartRunRequest.workload`.
- Frontier replan text has to be built from the discovery's predicate key and description, never from `REPLAN_TASK`.

## Proof it's a framework: a second, unrelated workload
Add `workloads/slug/`: a tiny `slug.py` with `slugify(text)`. Predicates:
- `slug.idempotent`: `slugify(slugify(x)) == slugify(x)`. **Fails** in the seed (a planted, disclosed trap).
- `slug.ascii_only`: the output is ASCII. **Holds** in the seed.

It needs a deterministic `probe.py` that follows the generic contract, a `test_contract.py`, `predicates.json`, `workload.json`
with 2 team objectives, and an `example_proposals.json` (2–3 strategies per team, scripted). Neutral descriptions only.
Nothing in the seed may give away the answer.

## Acceptance (tests first; commit body has `Decision:` and `Verified:` lines)
1. All existing tests still pass (268 or more passed). The kvstore behavior is unchanged.
2. New tests (fake agents, **real** evaluator) on `slug`:
   - a recalled discovery for `slug.idempotent` prunes the queued candidates relying on it **before start**, and the others
     run and pass
   - `verify_constraint` reproduces the slug counterexample
   - hidden files aren't in the agent seed
   - a reactive-mode run on `slug` raises a clear error
3. A test that grep-asserts frontier mode doesn't reach `TEAM_OBJECTIVES`/`REPLAN_TASK`/`"kvstore"` for a non-kvstore workload.
   This can be behavioral, for example checking that no "kvstore" text appears in any prompt sent for `slug`.
4. A short `workloads/README.md`: how to add a workload, in 10 lines.

## You own
`engine/runtime/{orchestrator,evaluator_adapter,workload}.py`, `workloads/**`, `tests/runtime/**`, `tests/workloads/**`,
`scripts/demo_run.py`, `scripts/demo_fresh_recall.py`. `engine/ports.py` only for additive changes, if needed.
**Don't edit:** `engine/models/**`, `packages/contracts/**`, `apps/**`, `evals/**`, `requirements.txt`, `docs/security/**`
(another Codex is on Snyk), `docs/submission/**` (the lead updates claims after merging).

## Report
The branch, the commit, the test counts, and anything you cut or left kvstore-specific.
