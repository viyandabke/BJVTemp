# Architectural direction (12:55 PST, agreed with Jay)

Extends `docs/SPEC.md`; does not replace it. Decisions D-013…D-016 in `docs/coordination/DECISIONS.md`.
Implementation handoff: `docs/coordination/NEXT_PHASE.md`.

## Thesis

A distributed, conflict-driven search runtime for autonomous software engineering. More agents add
intelligence but not collective intelligence: independent agents rediscover the same constraints,
spend tokens on invalid assumptions and forget between sessions. **Knowledge is an execution control
signal, not extra context**: a verified discovery changes which candidates run, pause, replan, or never
start, now and in future sessions.

Inspirations (not claims of formal soundness): CDCL clause learning, assumption-based truth
maintenance, speculative execution, quality-diversity search, reactive distributed systems.

| CDCL / ATMS | This runtime |
|---|---|
| decision | candidate declaring an assumption (registered predicate) |
| conflict | reproduced counterexample on a scoped snapshot |
| learned clause | verified, scoped constraint (Cognee + event log) |
| backjump | pause, child candidate from the paused snapshot, replan |
| clause DB across restarts | Cognee recall → deterministic pre-flight re-verification |

## Search abstraction

A **candidate** = goal version, parents, team, snapshot, strategy, **declared assumptions**
(registered predicates) and hypotheses (unregistered, free text), evidence, evaluations, status,
priority. Edge kinds: ancestry, dependency, propagation (causal), composition (stretch).

Loop: agents **propose** strategies and declare assumptions → candidates enter a **frontier** (queued)
→ scheduler runs a bounded number → evaluations produce evidence → deterministic verification turns
a counterexample into a constraint → impact analysis re-checks **running and queued** candidates →
contradicted running work is paused/replanned, contradicted queued work is **pruned before it starts**,
downstream work is reassessed → repeat until goal or budget.

Operators: **Prune** (built), **Accelerate** (positive transfer, P1), **Compose** (multi-parent fusion, stretch).

## Truth rules (non-negotiable)

- LLMs propose; deterministic checks govern hard pruning. Only registered predicates with executable
  checks can prune; hypotheses only influence priority.
- A discovery carries predicate, observed value, repository/component scope, snapshot, environment and
  evaluator version, evidence with checksum, and reproduction (probe command/seed).
- One failing test never invalidates a whole strategy family. If applicability is unclear, reassess;
  do not prune.
- Recalled memory is untrusted until re-verified on the current snapshot. Discoveries can be superseded.
- The workload trap is disclosed and deliberate; agent trajectories are never scripted or faked. Agents
  never see the answer key (no README/probe in the agent seed).

## Evaluation claim

Targeted, evidence-driven propagation improves collective search efficiency at equal or better
correctness. Comparison (live agents, same models/budgets/tools/env; single runs labeled preliminary):
independent agents, indiscriminately broadcast memory, this runtime. Metrics: tokens (incl.
orchestration), wall clock, final correctness, candidates pruned before start, tokens spent after the
contradiction was available, propagation latency, pruning precision. The evals ladder
(`docs/evals/README.md`, `concurrent_kv`) is separate, standalone evidence for the verifier design.

## Scope for the hackathon

- P0 (done): reactive prune/pause/replan, Cognee persistence, fresh-start recall with pre-flight re-verification.
- P0/P1 (next): predicate registry, agent-declared assumptions via a propose phase, lightweight frontier
  with pruning before start. See `NEXT_PHASE.md`.
- Stretch (designed, not built): accelerate, compose/fusion, MAP-Elites coverage, lineage-aware scope
  reuse, supersession UI, recursive swarms. Say so if asked.
