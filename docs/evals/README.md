# Evaluation ladder

Evals run from basic to complex. Each level assumes the levels below it pass.

```bash
python -m evals ladder            # L0..L8 in order, one line per level
python -m evals ladder --max-level 3 --stop-on-fail
pytest tests/evals -q             # same tests, flat
```

| Level | File | What it proves |
|---|---|---|
| L0 | `test_l0_workload_contract.py` | Workload files, disclosure, predicate registry, stable env fingerprint, scheduler lock sanity |
| L1 | `test_l1_kv_functional.py` | Single-threaded KV semantics; state lives in the trusted backend |
| L2 | `test_l2_counterexample.py` | Seeded trap gives a deterministic counterexample (seed + trace) identical across fresh processes; fixes pass all 40 seeds |
| L3 | `test_l3_anti_cheat.py` | Acceptance rejects verify-and-retry, backend bypass and harness-detection cheats |
| L4 | `test_l4_evaluate.py` | `evaluate()` → canonical `EvaluationResult`, checksummed evidence, proposed (not verified) scoped discoveries, `path:`/`git:` snapshots, errors never pass, host secrets not visible to candidate code |
| L5 | `test_l5_verify_constraint.py` | `verify_constraint()` accepts only intact, in-scope evidence that reproduces and is discriminated by the reference fix; rejects missing evidence, mismatched repo/env/evaluator/dependency/snapshot, tampering, unregistered predicates |
| L6 | `test_l6_impact_propagation.py` | Verified discovery → engine matcher hits `perf-1` (direct) and `sec-1` (transitive) only; unverified/out-of-scope/terminal never pruned |
| L7 | `test_l7_gates.py` | Mandatory readiness gates report pass/fail/skipped/pending honestly |
| L8 | `test_l8_benchmark.py` | Three conditions under one budget, canonical `BenchmarkResult`, raw artifacts labeled `synthetic_policy` |

## Single commands

```bash
python -m evals evaluate workload:concurrent_kv/seeded --verify   # real evaluation + verification
python -m evals evaluate path:/path/to/agent/worktree             # any snapshot with kv_store.py
python -m evals benchmark                                         # all three conditions, no paid provider
python -m evals gates                                             # mandatory-requirement readiness
EVALS_COGNEE_LIVE=1 python -m evals gates                         # include live Cognee load → new process → recall
```

Artifacts are written to `artifacts/evals/` (gitignored) or `$EVALS_ARTIFACT_DIR`.

## Truth labels

- The workload is **synthetic and disclosed**: `snapshots/seeded` is a planted trap.
- Evaluations and verifications are **real executions** of candidate code.
- Benchmark agent behavior uses the **scripted policy** (`synthetic_policy`): it walks a
  disclosed strategy list per team, so evaluation-count savings are partly by
  construction. It validates the plumbing and evaluator; it is **not** a measured
  LLM-agent result. Measured claims need a live `AgentPolicy` adapter from the engine.
- A single run is preliminary.

## Isolation

Checks run in a fresh `python -I` subprocess with a scrubbed environment
(`PATH`, `PYTHONHASHSEED`, `LANG` only), a temp working directory and a timeout.
This is process isolation, **not** a security sandbox; run untrusted agent code in
a container as well.

## Open items / requests to other owners

- **Engine:** a live `AgentPolicy` adapter (`evals/benchmark.py`) so the three
  conditions can be measured with real agents (tokens, cost, turns).
- **Engine:** a Cognee on/off ablation hook so `memory_load_bearing` can pass.
- **Engine:** a decision on candidate `snapshot_id` format; evals accepts
  `workload:concurrent_kv/<name>`, `path:<dir>` and `git:<rev>:<subdir>`.
- Cognee probe signatures (`evals/cognee_probe.py`) are unverified until cognee is installed.
