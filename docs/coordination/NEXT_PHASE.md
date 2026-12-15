# Next phase handoff: declared assumptions + frontier (written 12:58 PST by core lead)

You are the next **core lead** Claude session. Read in order: this file, `docs/DIRECTION.md`,
`docs/coordination/CORE_HANDOFF.md` (environment, rules, secret scan before push), then
`engine/runtime/orchestrator.py`. Check `date` first. Submission 3:30 PM PST.

## Where things are (12:58)

- `main` = `core` = `a511b2d` on origin. Tag **`demo-safe`** = that commit: the working reactive demo.
  If anything below is not solid by **2:15**, ship from `demo-safe` behavior (see "Safety").
- `pytest -q` (worktree `.claude/worktrees/core`, `.venv/bin/python`): 224 passed, 2 skipped.
- Live evidence (STATUS.md): reactive slice `run-a2dcbf055915`, fresh recall `run-ef5b1835e756`,
  `--no-memory` comparison `run-a41cbc905fa8`. All `synthetic=false`.
- Codex orchestrator chat is finished; its branch is fully merged. You own `engine/runtime/**`,
  `workloads/**`, `scripts/demo_*.py`, `tests/runtime/**`, `tests/workloads/**`, `engine/ports.py`.
  Do not edit `engine/models/**`, `packages/contracts/**`, `evals/**`, `apps/web/**`, `fixtures/**`.

## Decisions already made (do not reopen)

- Keep the interim `workloads/kvstore` + `InterimKVEvaluator`; evals' `concurrent_kv` ladder stays
  standalone evidence (D-013).
- Agents declare assumptions against a predicate registry with neutral descriptions; unregistered
  claims are hypotheses that never hard-prune (D-014).
- Propose → queue → execute frontier, built on existing `analyze_impact` (D-015).
- **No paid benchmark / multi-run comparison without Jay's explicit OK immediately before running.**
  Single smoke runs of `scripts/demo_run.py` / `demo_fresh_recall.py` to validate a change are fine
  (a run is about 45 s and well under $1). Evals owner builds the `AgentPolicy` adapter and Cognee
  on/off hook (D-016).

## Current hardcoding to remove

`engine/runtime/orchestrator.py`: `TEAM_PROFILES` assigns `kv.batch_write.atomic` to infra and
performance and tells infra "Do not modify batch_write" and performance "You may assume batch_write is
atomic". `_initial_candidates` hardcodes the assumption by team. `_preflight_from_memory` and
`PREFLIGHT_TASK` are specific to `ATOMIC_KEY`. Replace these with the mechanism below. Keep team
**objectives** (what each team is trying to do); drop the assumption clauses.

## Work, in order (each step: tests first, commit with `Decision:` + `Verified:`, full pytest)

### A. Predicate registry (about 20 min)
- `workloads/kvstore/predicates.json`: `kv.batch_write.atomic` ("concurrent batch_write calls never
  lose an update") and `kv.increment.atomic` ("concurrent increment calls never lose an update").
  Neutral descriptions, no truth values. Exclude the file from the agent seed (add to
  `_seed_repository` ignore list); the orchestrator renders the descriptions into the propose prompt.
- `workloads/kvstore/probe.py`: add `--predicate` (default `kv.batch_write.atomic`) with an increment
  mode (same barrier approach around `increment`). In the seed, increment holds. That is the point:
  it demonstrates pruning **precision**.
- `InterimKVEvaluator`: check every registered predicate, emit one proposed discovery per contradicted
  predicate (assumption key = predicate), and have `verify_constraint` dispatch on the key (today it
  rejects anything but batch_write). Keep the trusted-harness scratch copy.

### B. Propose phase: agent-declared assumptions (about 40 min)
- In `_bootstrap`, per team: run one **proposal** agent (`claude-haiku-5-5`, `Budget(turn_limit=3,
  wall_clock_seconds=90)`) in a throwaway workspace at the base snapshot. Objective = team objective +
  registry descriptions + "Do not edit code. Write `.swarm/result.json` as
  `{"strategies":[{"name","approach","relies_on":[predicate keys],"hypotheses":[text]}]}` with 2–3
  genuinely different strategies."
- Read `AgentRunResult.structured_output`. Keys in the registry become `Assumption`s (scope via
  `_scope`); anything else is a hypothesis (keep it in orchestrator state; never pass to impact).
  Missing/invalid JSON: create one candidate with **no** assumptions and say so in an event reason. Never
  fall back to the old hardcoded assumptions.
- Each strategy becomes a `Candidate(status=QUEUED)` with `behavior_descriptors=[BehaviorDescriptor(
  name="strategy", schema_version=1, value=<name>)]`; the strategy's `approach` is prepended to that
  candidate's execution task.
- Contract gap: `candidate.created` has no assumptions/strategy fields, so the UI cannot show them.
  Do not change shared contracts unilaterally; propose an additive optional field to Jay + the
  frontend owner (decision entry), or expose them on `GET /runs/{id}/graph` if they agree.

### C. Frontier scheduler (about 40 min)
- Replace "schedule every candidate" with a frontier: queued candidates, `max_concurrency` (default
  **2**, so queuing actually happens with 2 teams × 2–3 strategies). Priority = simple and disclosed
  (e.g. round-robin by team, proposal order); say "simplified frontier, not MAP-Elites".
- Before leasing: if a verified constraint in this run (or a pre-flight re-verified recall) contradicts
  the candidate's declared assumption (use `analyze_impact` on it, same scope rules), set `PRUNED` and
  emit `frontier.pruned` (`candidate_ids`, `discovery_id`, reason). It never starts. Otherwise emit
  `agent.leased` then run as today.
- On a new verified discovery: `analyze_impact` already treats QUEUED as active. Direct QUEUED →
  `frontier.pruned`; direct running → existing pause + replan (child enters the frontier at the head);
  downstream → reassess (UNCERTAIN) as today.
- Generalize the pre-flight: recalled discovery for any registry key → re-verify on the base snapshot
  → constraint applies to the frontier (queued candidates relying on it are pruned before start). Drop
  `PREFLIGHT_TASK` rewriting; strategies that don't rely on the key simply run.
- Record a run-level count of candidates pruned before start (state it as a count, not "tokens saved").

### D. Surface it (about 15 min)
- Update `docs/coordination/FRONTEND_API.md` (`frontier.pruned`, `agent.leased`, `queued`/`pruned`
  statuses, strategy descriptor) and `STATUS.md` with new live run ids.

## Acceptance (must hold before merging to `main`)
1. Unit/integration tests with `CoordinatedAgentProvider`/fakes: proposal JSON → queued candidates with
   declared assumptions; unregistered key → hypothesis only; discovery prunes a queued candidate before
   start (`frontier.pruned`, no `agent.started` for it); a candidate relying only on
   `kv.increment.atomic` is never paused or pruned; pre-flight recall prunes before start.
2. One live smoke run: proposals come from real agents, and the event log shows which candidates
   declared which predicates. It is acceptable if a live run shows no prune because no agent relied on
   batch_write atomicity; report that honestly rather than steering prompts toward the trap.
3. Full `pytest -q` green; secret scan of outgoing checkpoints = 0; then push `core`, and `main` after
   Jay's OK.

## Safety
- Put the new flow behind an orchestrator flag `mode="frontier"` (default stays `"reactive"`) and
  `scripts/demo_run.py --mode frontier`, until the live smoke run passes. Flip the default only then.
- If not solid by 2:15, leave it off and demo `reactive` (= `demo-safe` behavior). 3:00 freeze is for
  Snyk (`snyk test` + `snyk code test`; CLI not installed yet, ask Jay), Entire decision checkpoint, and
  the submission claims audit.

## Pitch wording (keep it accurate)
"Agents declare which checkable predicates their strategy relies on; the runtime re-checks
counterexamples deterministically and prunes or pauses only work whose declared assumptions are
contradicted, now and in later sessions via Cognee." Do not claim tokens saved without measured runs,
formal soundness, or MAP-Elites.
