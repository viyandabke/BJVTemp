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

## Still to develop

Status as of 2026-12-15 14:00 PST (branch `evals-runtime-wiring`). Items are ordered by priority.
Each one names its owner and what counts as done. See [RESULTS.md](RESULTS.md) for
everything that has actually run.

### P0 — needed for the demo claims

1. **Wire the evals rules into the live orchestrator: DONE (`968cdf5`, agreed by Jay).**
   `scripts/demo_run.py` and `tests/runtime` now use `evals.runtime_adapter.EvalsKVEvaluator`.
   It keeps the runtime's `workloads/kvstore` (D-013) and the D-017 outcome rule,
   and adds a scrubbed candidate environment (the interim adapter passed host
   LLM credentials to agent code), checksummed evidence with stateless
   verification, scope checks, staged-edit drift detection, an identical
   counterexample on rerun, and the reference-fix control
   (`fixtures/workloads/kvstore_runtime/reference_fix/`, never seeded to agents).
   `engine/runtime/evaluator_adapter.py` is now just an alias for in-flight branches.
   Evidence: L13 (8 tests); `tests/runtime` 55 passed; full suite 269 passed, 5 skipped.
   - Remaining: delete the alias once no branch imports `InterimKVEvaluator`.

2. **Live fresh-process Cognee recall: DONE (measured 2026-12-15 13:57 PST).**
   Against Cognee Cloud through the engine's `CogneeMemory`, one process verified and persisted the
   discovery and exited. A brand-new process recalled it (2 items, 1.4 s) and its first action
   was `perf-2`. The same planner without memory chose `perf-1`. The
   `memory_load_bearing` gate passes live (`EVALS_COGNEE_LIVE=1`). The
   `cognee_fresh_process_recall` gate now uses the same cloud path: learn, then recall the
   exact discovery id in a new process. The old local-Cognee probe
   (`evals/cognee_probe.py`, which ran litellm/OpenAI) is removed. See RESULTS.md §5.
   - Engine follow-up (reported to Jay): the first `remember` into a brand-new dataset was
     acknowledged as `running`, but no data was stored (`list_data` was empty), so the outbox stays
     `pending_index` forever. A retry into the now-existing dataset indexed within about 20 s.

3. **Live agent policy for A–E: BUILT (`2ee5310`); the comparison run is waiting for Jay's OK.**
   Owner: evals only (D-016). The engine supplies the provider and does not
   implement a second policy. `evals/experiments/policy.py` has `ScriptedPolicy`
   (default, recorded results unchanged) and `LiveAgentPolicy`, which runs the
   engine's `ClaudeCodeProvider`. The agent sees neutral option descriptions and
   exactly the facts its configuration delivered, and it chooses. Tokens and cost
   are provider-reported. With a live policy, only E's system pruning is enforced:
   in C and D, acting on a delivered fact is the agent's own decision.
   Evidence: L14 (fake provider) and one live smoke decision (see RESULTS.md §4).
   - Done when one matched B-vs-E pair runs with
     `python -m evals experiment --policy live --config B_independent_swarm --config E_full_system --approved-by <name>`.
     The CLI refuses a live run without `--approved-by` (D-016). Label n=1 preliminary.

4. **AsynCodeBench with our runtime: ADAPTER BUILT (`5518c71`); the run is waiting for Jay's OK.**
   `evals/external/asyncodebench_agent.py:SwarmAgentAdapter` implements the
   benchmark's `AgentAdapter`. It copies the harness workspace out, runs our
   agent with the dependency notes published by the producers its annotations
   name, writes back only files under `writable_paths`, and returns tokens and
   cost. The benchmark's own loader accepts it (`--agent-import-path`).
   Evidence: L15 (local workspace, fake provider).
   - Before a run: install `pydantic` into the benchmark venv and put this repo
     on its `PYTHONPATH`. Run cachetools `async_private` with the official
     OpenHands adapter (B) and with this adapter (E), on the same model and
     budget, then check `metrics_agree_with_official`.
   - Done when two credible matched runs are recorded.

5. **Event-log export for the frontend (evals; schema from the facilitator).**
   Experiment runs export plan-format JSON but not canonical `RuntimeEvent`s.
   Emit `evaluation.completed`, `discovery.learned`, `constraint.verified`,
   `impact.analyzed`, `agent.paused` and `agent.replanned` through the event
   models with `synthetic: false`, so the workspace can replay a real evaluator-driven run.
   Done when an export loads with `engine.events.load_event_fixture` and
   renders in `/runs/{id}/graph`.

### P1

6. **Retrieval-only and broadcast with real memory.** C and D currently run on the
   engine's `FakeMemory` (labeled degraded, one process). Pass `CogneeMemory`
   into `ExperimentConfig.memory`, and record recall latency, relevance and
   indexing delay (about 15 s for a fresh write).
7. **Oracle relevance baseline.** Plan §4's optional configuration: deliver each
   discovery to exactly the workers the oracle marks affected. That gives an
   upper bound for targeted propagation.
8. **Semantic redundancy.** Only exact redundancy (the same failed snapshot
   re-evaluated) is measured. Add reviewed semantic matches as a separate column.
   Never merge it into the exact count.
9. **Positive and complementary discoveries in the verifier.** `verify_constraint`
   handles negative discoveries only. Positive discoveries are currently accepted
   on a passing evaluation alone. Add explicit verification, and a fusion check:
   a merged candidate must be re-evaluated, and two independent passes must not
   be assumed to compose.
10. **Goal changes.** Version the goal mid-run and confirm that affected candidates
    are re-evaluated, while historical evaluations stay valid under their own goal version.
11. **One SWE-bench Verified or GSO task**, pinned subset and official harness.
    Never report it as a leaderboard score.

### P2

12. ChainSWE issue chain with restart and recall at each boundary (no leakage of
    future solutions); Terminal-Bench (pinned version); SWE-bench Pro V2 and Live.
13. Repeated, non-deterministic trials. The seeded experiment's trials are
    identical by design; real-agent runs need several trials per configuration
    with variance reported.
14. Container sandbox for candidate execution. Process isolation with a scrubbed
    environment is not a security sandbox.
15. Snyk SAST and dependency scans of `evals/` and `fixtures/workloads/`, with
    sanitized summaries under `docs/security/`.

### Requests to other owners

- **Shared contract (facilitator):** `BenchmarkCondition` has 3 values; the plan needs
  `single_agent`, `retrieval_only`, `full_minus_pruning` (and later `oracle_relevance`).
  Until then `run_benchmark` returns canonical results for B/C/E only and
  `run_experiment` exports every configuration.
- **Engine:** the evaluator call-shape decision for item 1, Cognee credentials for item 2,
  and the agent policy interface for item 3.
- **Main:** `requirements.txt` lists `httpx2` but tests import `httpx`; `pytest-asyncio`
  is used but not listed. A fresh checkout fails test collection until both are added.
