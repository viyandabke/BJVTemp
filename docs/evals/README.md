# Evaluation ladder

Evals run from basic to complex. Each level assumes the levels below it pass.
The plan this implements is the evaluation & benchmarking plan (Dec 15): measure
the incremental value of evidence-scoped discoveries, targeted propagation and
active replanning, not just whether a swarm writes correct code.

```bash
python -m evals ladder                         # L0..L12 in order, one line per level
python -m evals ladder --max-level 3 --stop-on-fail
pytest tests/evals -q                          # same tests, flat
```

| Level | File | What it proves |
|---|---|---|
| L0 | `test_l0_workload_contract.py` | Workload files, disclosure, predicate registry, stable env fingerprint |
| L1 | `test_l1_kv_functional.py` | Single-threaded KV semantics; state lives in the trusted backend |
| L2 | `test_l2_counterexample.py` | Seeded trap gives a deterministic counterexample (seed + trace) identical across fresh processes; fixes pass 40 seeds |
| L3 | `test_l3_anti_cheat.py` | Acceptance rejects verify-and-retry, backend bypass and harness detection |
| L4 | `test_l4_evaluate.py` | `evaluate()` → canonical `EvaluationResult`, checksummed evidence, *proposed* scoped discoveries; errors never pass; candidate code cannot see host secrets |
| L5 | `test_l5_verify_constraint.py` | `verify_constraint()` needs intact, in-scope evidence that reproduces and is discriminated by the reference fix |
| L6 | `test_l6_impact_propagation.py` | Verified discovery → engine matcher hits direct + transitive dependents only |
| L7 | `test_l7_gates.py` | Mandatory readiness gates never report a pass they did not observe |
| L8 | `test_l8_benchmark.py` | Canonical `BenchmarkResult` for the three contract conditions (B, C, E) |
| L9 | `test_l9_experiment.py` | Seeded A–E experiment: oracle-graded pruning precision/recall, stale work, redundancy, reuse, plan export schema |
| L10 | `test_l10_cases.py` | Version-mismatched evidence, unrelated agent, erroneous claim, supersession → reopen |
| L11 | `test_l11_fresh_recall.py` | Fresh process recalls a verified finding and changes its first action (live Cognee opt-in) |
| L12 | `test_l12_external.py` | AsynCodeBench adapter: dry run, task metadata, ADPR/DRS computation |

## Seeded experiment (plan §4, §6) — P0

`python -m evals experiment [--config E_full_system ...] [--trials N]`

Four workers on the disclosed concurrent_kv trap:

| Worker | Team | Relationship to `kv.batch_write.atomic` |
|---|---|---|
| infra | infrastructure | assumes it; runs the check that produces the counterexample |
| perf | performance | assumes it directly → must reassess |
| sec-dep | security | requires perf's candidate → transitive reassessment |
| sec-indep | security | does not rely on it → must stay active; its passing candidate is a positive discovery others can reuse |

| Config | Discovery channel | Invalidation |
|---|---|---|
| A_single_agent | one worker does every workstream sequentially, one shared mind, same total budget | — |
| B_independent_swarm | none (each worker learns only from its own failures) | — |
| C_broadcast_memory | every *verified* discovery pushed to every worker | none |
| D_retrieval_only | verified discoveries persisted to memory; workers query when planning | none |
| E_full_system | verify → `analyze_impact` → targeted notification | pause in-flight affected work, replan |
| E_minus_pruning | as E | notify only |

Metrics per run (plan §5): evaluations, agent steps, exact redundant evaluations,
stale steps and wasted evaluations after evidence was available, hard prunes,
false prunes, pruning precision/recall against an **independent oracle** (re-runs
the predicate check on every candidate's snapshot; never uses runtime
confidence), propagation and notification-to-action latency, context injected,
knowledge reuse, erroneous discoveries rejected, independent branch completion.

Each run is exported as one JSON object with the plan §8 fields (`run_id`,
`benchmark`, `benchmark_version`, `task_id`, `configuration`, `model`,
`seed_or_trial`, `token_budget`, `input_tokens`, `output_tokens`, `total_cost`,
`elapsed_seconds`, `outcome`, `checker_transitions`, `discovery_events`,
`agent_actions`, `invalidated_candidate_ids`, `replans`) to
`artifacts/evals/experiments/*.jsonl`. Recorded results: [RESULTS.md](RESULTS.md).

## Fresh-process recall (plan §1, §6)

```bash
EVALS_COGNEE_LIVE=1 python -m evals fresh-recall learn            # process 1: evaluate, verify, persist via CogneeMemory
EVALS_COGNEE_LIVE=1 python -m evals fresh-recall fresh            # NEW process: recall → first action
EVALS_COGNEE_LIVE=1 python -m evals fresh-recall fresh --no-memory  # same planner, memory off
EVALS_COGNEE_LIVE=1 python -m evals gates                         # memory_load_bearing compares the two
```

Needs `COGNEE_SERVICE_URL` and `COGNEE_API_KEY` (env or `.env`) and the `cognee`
package. Without them every phase reports `skipped`; it never substitutes an
in-process store, because only real Cognee persists across processes.

## AsynCodeBench (plan §2, §7) — P0 external benchmark

The official harness stays in charge of task assignment, dependency checkers and
the final evaluator. `evals/external/asyncodebench.py` runs the dry run, loads
the task's directed dependencies, and turns a finished run directory into the
plan export. While doing so it recomputes ADPR and DRS from
`dependency_probe_checkpoints.jsonl` and cross-checks them against the harness's
own `strict_dependency_metrics.json`. Pinned commit `2a639b04`; requires Docker.

```bash
git clone https://github.com/KaituoZhang/AsynCodeBench.git && cd AsynCodeBench
git checkout 2a639b049f249e79eb2031876bc06a110be9ac3a
python3 -m venv .uv && .uv/bin/pip install uv && export PATH=$PWD/.uv/bin:$PATH
ASYNCODEBENCH_SETUP_SKIP_TESTS=1 bash scripts/setup_evaluation.sh
cp reproductions/async-swe-agents/.env.example reproductions/async-swe-agents/.env   # placeholders for dry run
#   also set SDK_SOURCE_DIR=$PWD/reproductions/software-agent-sdk in that .env
ASYNCODEBENCH_DIR=$PWD python -m evals asyncodebench            # dependencies + official dry run
ASYNCODEBENCH_DIR=$PWD ASYNCODEBENCH_RUN_DIR=<run dir> pytest tests/evals/test_l12_external.py
```

A no-LLM wiring run uses
`--model test/no-model-call --agent-import-path examples.agents.diagnostic_adapter:DiagnosticAgentAdapter`.
To compare B vs E, the runtime needs to plug in as a custom agent through
`--agent-import-path module:Class`, subclassing the harness's `agents.AgentAdapter`
and implementing `execute(request)`. That adapter is not built yet.

## Truth labels

- The workload is **synthetic and disclosed**: `snapshots/seeded` is a planted trap.
- Evaluations, verifications, impact analysis and the oracle are **real executions**.
- Worker behavior uses the **scripted policy** (`synthetic_policy`): disclosed strategy
  lists, staggered start ticks, reuse strategies take 1 step instead of 3. Savings are
  partly by construction. This validates the mechanism and the measurement pipeline;
  it is **not** an LLM-agent measurement. Token and cost fields are `null`.
- C/D/E use the engine `FakeMemory` (labeled degraded) inside one process unless a
  real `MemoryPort` is passed in.
- A small number of trials is preliminary; no statistical claims.

## Isolation

Checks run in a fresh `python -I` subprocess with a scrubbed environment
(`PATH`, `PYTHONHASHSEED`, `LANG` only), a temp working directory and a timeout.
This is process isolation, **not** a security sandbox; run untrusted agent code in
a container as well.

## Open items / requests to other owners

- **Shared contract:** `BenchmarkCondition` has 3 values; the plan needs
  `single_agent`, `retrieval_only` and `full_minus_pruning`. Until then
  `run_benchmark` returns canonical results for B/C/E and `run_experiment`
  exports every configuration.
- **Engine:** a live `AgentPolicy` adapter (Claude Code provider) so A–E can be run
  with real agents and real token/cost accounting under one budget.
- **Engine / main:** `requirements.txt` lists `httpx2` but tests import `httpx`;
  `pytest-asyncio` is used but not listed.
