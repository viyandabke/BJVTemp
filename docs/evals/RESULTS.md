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

## Not yet run (and why)

| Plan item | Status |
|---|---|
| AsynCodeBench with real agents (B vs E, ADPR/DRS) | Needs an `AgentAdapter` that drives our runtime, plus provider credentials and budget approval. |
| Fresh-process Cognee recall (live) | Needs the `cognee` package and `COGNEE_SERVICE_URL`/`COGNEE_API_KEY`; neither is present in this environment. Code and tests are ready (`EVALS_COGNEE_LIVE=1`). |
| A–E with LLM agents and real token accounting | Needs an engine `AgentPolicy` adapter. |
| SWE-bench Verified, GSO, ChainSWE, Terminal-Bench (P1/P2) | Not attempted. |
