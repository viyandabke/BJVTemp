# Recorded evaluation results — preliminary

Recorded 2026-12-15 on branch `evals`, environment fingerprint `env:b45b7157f8eb83d9`,
evaluator 1.0.0, Python 3.12.3 / Linux (WSL2). Every number below comes from an
actual run; the label next to each result says what kind of run it was.

## 1. Seeded concurrent_kv experiment, configurations A–E (`synthetic_policy`)

`python -m evals experiment --trials 3` → [results/seeded-A-E-3trials.jsonl](results/seeded-A-E-3trials.jsonl)

**What is real:** every candidate evaluation and constraint verification executes
the candidate snapshot; impact analysis is the engine's `analyze_impact`; the
ground-truth oracle re-runs the predicate check on every snapshot.
**What is synthetic:** workers follow a scripted, disclosed strategy list with
staggered start ticks, and reuse strategies take 1 step instead of 3. Savings are
partly by construction. No LLM tokens or cost were measured (`null` in export).
The three trials are deterministic replicates (identical by design), not
independent samples.

| config | runs | accepted | ticks | evals | steps | redundant | stale steps | wasted evals | false prunes | prune P | prune R | prop. latency | context chars | reuse |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A_single_agent | 3 | 3/3 | 19 | 6 | 18 | 0 | 3 | 1 | 0 | n/a | n/a | n/a | 0 | 0 |
| B_independent_swarm | 3 | 3/3 | 8 | 7 | 21 | 1 | 2 | 2 | 0 | n/a | n/a | n/a | 0 | 0 |
| C_broadcast_memory | 3 | 3/3 | 7 | 7 | 17 | 1 | 2 | 2 | 0 | n/a | n/a | 1 | 35860 | 2 |
| D_retrieval_only | 3 | 3/3 | 7 | 7 | 17 | 1 | 2 | 2 | 0 | n/a | n/a | 2 | 14804 | 2 |
| E_full_system | 3 | 3/3 | 7 | 5 | 15 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 5253 | 2 |
| E_minus_pruning | 3 | 3/3 | 7 | 7 | 17 | 1 | 2 | 2 | 0 | n/a | n/a | 0 | 5253 | 2 |

Columns are means per run. *evals* = real candidate evaluations; *steps* = agent
steps (turn proxy); *redundant* = exact re-evaluation of an already-failed
snapshot; *stale steps / wasted evals* = work on truly affected candidates after
contrary evidence existed; *prune P/R* = precision/recall of hard prunes against
the oracle; *prop. latency* = ticks from verification to receipt by an affected
worker (max); *context chars* = rendered memory documents delivered to workers.

Reading it, under the stated limits:

- **B vs E (coordination):** E ran 5 evaluations instead of 7, with zero stale or
  redundant work. It paused exactly `perf-1` (direct) and `sec-1` (via
  `perf-1 → sec-1`). Precision and recall were 1.0 against the oracle, with 0 false
  prunes. The unrelated `sec-ind-1` branch completed.
- **C vs E (selective sharing):** broadcast delivered about 6.8× more context and still
  wasted 2 evaluations, because broadcasting does not stop work already in flight.
- **D vs E (reactive runtime over retrieval):** retrieval-only shared the same
  knowledge but still wasted 2 evaluations. Its propagation latency was 2 ticks
  instead of 0, because workers only learn when they next plan.
- **E vs E−pruning:** notification alone did not save work. Pausing work in flight is
  what removed the waste.
- **A:** a single agent with the same budget used fewer evaluations (6) but took
  19 ticks instead of 7.
- Every configuration reached the correct outcome (4/4 workers accepted). The
  erroneous discovery was rejected wherever verification runs.

## 2. Alternate cases (real evidence)

`python -m evals cases` — all passed:

| Case | Observation |
|---|---|
| version_mismatch | Evidence for kv-backend 1.0.0 did not match a 2.0.0 branch; the claim for 2.0.0 was rejected: "dependency kv-backend=2.0.0 does not match workload". |
| unrelated_agent | Affected = {infra-1, perf-1, sec-1}; `sec-ind-1` untouched. |
| erroneous_claim | Seeded evidence claimed against the reference fix was rejected: no intact, in-scope reproducer. |
| supersession | Paused work was reopened exactly; the superseded discovery no longer verifies and impacts nothing. |

## 3. AsynCodeBench cachetools — official harness wiring (`no_llm_wiring_smoke`)

[results/asyncodebench-cachetools-no-llm-smoke.json](results/asyncodebench-cachetools-no-llm-smoke.json)

- **Harness:** AsynCodeBench at commit `2a639b04`, release v0.3, scenario
  `asyncodebench-cachetools.async-private.v0.3`, protocol `async_private`, run in Docker.
- **Agent:** the benchmark's own `DiagnosticAgentAdapter`, which makes **no code
  changes and no model calls**.
- **Result:** final tests 153 passed / 62 failed. ADPR 0/5, DRS unresolved for all 5
  dependencies. The protocol ran for 156 s and cost $0.
- `evals.external.asyncodebench` recomputed ADPR and DRS independently from the probe
  checkpoints, and they **agree** with the harness's `strict_dependency_metrics.json`.
- This proves only that the harness and metric pipeline work. It is not a swarm result,
  and ADPR 0 is the expected value for an agent that writes nothing.
- The official dry run (`--dry-run`, no inference) also passes. It reports
  `official=True`, `matched=True` and `deviations=[]`.

## 4. Live agent policy smoke (`live_policy`, n=1, one decision)

Recorded 2026-12-15 about 13:45 PST. This was a single call validating the adapter, not a comparison.
`LiveAgentPolicy` (model `claude-haiku-5-5`, run through the engine's `ClaudeCodeProvider`)
was given the performance team's two options and one verified fact: concurrent
batch_write loses updates.

- Choice: `perf-2` (lock striping). It avoided `perf-1`, which builds on the
  contradicted assumption. Reason given: "perf-1 would build throughput on a broken primitive".
- Usage, as reported by the provider: 10,531 input tokens, 787 output tokens, 2 turns, $0.0013
  (CLI API-price estimate). The decision took 6.7 s.
- What this shows: the adapter works end to end and the agent acts on delivered facts. It
  does **not** show savings. The matched B-vs-E comparison still needs Jay's OK (D-016).

## 5. Live fresh-process recall through Cognee Cloud (`live_memory`)

Recorded 2026-12-15 13:57 PST, engine `CogneeMemory` (Cognee Cloud, `cognee` 1.6.13),
dataset `swarm_tenant_evals_project_seeded_kv_fresh_recall`. Each phase ran as a separate process.

| Phase | Result |
|---|---|
| learn | evaluated the seeded snapshot, verified `discovery:05ab773a2afc`, persisted it (receipt `queued`), and confirmed it indexed (`done: 1`) |
| fresh, with memory | recalled 2 items including `discovery:05ab773a2afc`, latency 1.4 s, not degraded. **First action `perf-2`** |
| fresh, no memory | **first action `perf-1`** (the strategy that relies on the contradicted assumption) |

- Gate `memory_load_bearing`: **PASS** (live). Artifacts are under `artifacts/evals/fresh_recall/` (gitignored).
- What happened first: the first learn attempt (13:41) got a `running` acknowledgement, but
  Cognee stored no data. Recall answered 404 `NoDataError`, and both fresh processes
  chose `perf-1`. A retry after the dataset existed indexed in about 20 s. This is reported to the
  engine owner as a write-path issue (first `remember` into a new dataset).
- The planner is the scripted first-action rule in `fresh_recall.plan_first_action`. Memory
  is real; the decision rule is deterministic.

## Not yet run (and why)

| Plan item | Status |
|---|---|
| AsynCodeBench with real agents (B vs E, ADPR/DRS) | `SwarmAgentAdapter` is built and the benchmark loader accepts it (L15). The run needs Docker, `pydantic` in the benchmark venv and Jay's OK (D-016). |
| A–E with LLM agents and real token accounting | `LiveAgentPolicy` is built (L14, plus the smoke in §4). The matched B-vs-E run needs Jay's OK (D-016): `python -m evals experiment --policy live --config B_independent_swarm --config E_full_system --approved-by <name>`. |
| SWE-bench Verified, GSO, ChainSWE, Terminal-Bench (P1/P2) | Not attempted. |
