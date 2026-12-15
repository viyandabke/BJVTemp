# Evaluation and Benchmarking Workstream

Forward this document unchanged to the evaluation owner and their coding agent.

## Mission

Build the independent proof layer for the product. The evaluation system must determine whether candidate snapshots satisfy a goal, verify whether proposed negative discoveries are reproducible in their declared scope, and compare three orchestration conditions under equal budgets. It must not depend on the live scheduler or frontend.

The first workload is a small concurrent key-value store. It is a benchmark environment, not product logic. The core runtime must remain able to evaluate other repositories through the same interfaces.

## Required reading

1. `InitialSpec.md`, especially sections 3.1, 8, 11, 12, and 14.
2. `docs/PROJECT_CONTEXT.md` when present.
3. `AGENTS.md` when present.
4. `engine/contracts.py` and generated schemas in `packages/contracts/`.
5. `fixtures/architecture_contract.md` and `fixtures/historical_failure.md`.

## Ownership

You own:

- `evals/**`
- `tests/evals/**`
- `fixtures/workloads/**`
- Evaluation-specific documentation under `docs/evals/**`
- Snyk scan commands and sanitized result summaries under `docs/security/**`

Do not edit without coordination:

- `engine/models/**`
- `engine/contracts.py`
- `engine/scheduler/**`
- `engine/events/**`
- `apps/server/**`
- `apps/web/**`
- `packages/contracts/**` (generated only)
- `.entire/**` or `.codex/**`

If a shared contract is insufficient, document the exact missing field, consumer, producer, and compatibility impact. Send that request to the integration owner rather than changing the model directly.

## Interfaces to implement

Keep these public imports stable in `evals/api.py`:

```python
async def evaluate(candidate: Candidate, goal: Goal) -> EvaluationResult: ...
async def verify_constraint(discovery: Discovery) -> bool: ...
async def run_benchmark(config: BenchmarkConfig) -> BenchmarkResult: ...
```

If `BenchmarkConfig` is not yet in the canonical contracts, define it inside `evals/` and do not add it to `engine/models/` without approval.

`evaluate` receives a candidate that references a real snapshot/worktree. It must return deterministic correctness results plus measured metrics and evidence references. It must never infer success from agent prose.

`verify_constraint` returns `True` only when:

- the discovery is negative and contains evidence references;
- the declared repository, snapshot ancestry, dependency version, and execution environment match the evaluated target;
- the deterministic reproducer fails before the proposed fix or constraint and behaves as expected under the discriminating condition;
- captured output and environment metadata are saved as artifacts.

A failed test is a scoped counterexample, not universal proof.

## Initial workload

Create `fixtures/workloads/concurrent_kv/` containing:

- a minimal, deterministic key-value-store contract;
- a seeded implementation where `kv.batch_write.atomic = true` is false under a reproducible concurrent schedule;
- a deterministic concurrency test that captures the lost-update or partial-write trace;
- explicit environment metadata and seed;
- acceptance tests for a corrected implementation;
- performance and robustness checks that can consume the same interface.

The three logical teams are infrastructure, performance, and security/robustness. The performance candidate directly assumes atomic batching. The security candidate depends on the performance abstraction, creating a transitive reassessment path.

## Benchmark conditions

Run the same initial snapshot, goals, model/provider configuration, concurrency, and total budget under:

1. `independent`: no cross-agent shared memory.
2. `shared_memory_dump`: indiscriminate shared memory injected into agents.
3. `targeted_propagation`: verified, scoped discovery propagation and targeted recall.

The primary metric is accepted correctness under equal computational budget. Record, when available:

- wall-clock duration;
- input/output/total tokens;
- monetary cost;
- agent turns and tool calls;
- tests and verification calls;
- distinct candidates and exact duplicates;
- obsolete work performed after the discovery timestamp;
- useful discoveries reused across candidates;
- Cognee ingestion and recall latency/overhead;
- final acceptance result.

Record the model identifier, provider, task seed, environment, budget, sample size, failures, and limitations. Never combine synthetic fixture values with measured benchmark results. A single run is labeled preliminary.

## Staged tasks

### Stage 1: Deterministic workload

- Add tests for the KV contract and seeded counterexample.
- Watch the counterexample test fail for the expected atomicity reason.
- Add acceptance checks that distinguish an actual fix from a hidden retry or disabled concurrency.
- Make the workload runnable independently of the server.

### Stage 2: Evaluation adapter

- Implement `evaluate` against a real snapshot path.
- Persist evidence and environment metadata outside agent-generated prose.
- Implement scoped `verify_constraint` with positive, negative, and mismatched-scope tests.

### Stage 3: Baselines and metrics

- Add the three benchmark modes behind one configuration surface.
- Use equal budgets and stable seeds where possible.
- Emit canonical `BenchmarkResult` objects and machine-readable raw results.

### Stage 4: Security

- Run first-party and dependency scans after dependency lockfiles exist.
- Fix actionable findings in owned code; route cross-owner findings to integration.
- Save sanitized commands, tool versions, and result summaries. Never commit credentials or private reports.

## Verification

Minimum commands from repository root:

```bash
pytest tests/evals -q
pytest -q
python -m compileall -q evals fixtures/workloads
git diff --check
```

Add a documented single-command benchmark smoke test that uses no paid provider by default. Live-provider runs must require explicit environment configuration.

## Definition of done

- The seeded counterexample is deterministic and openly disclosed.
- `evaluate` accepts a real candidate snapshot and returns canonical typed results.
- `verify_constraint` rejects missing evidence and mismatched scope.
- All three benchmark conditions use comparable inputs and budgets.
- Raw results and summaries clearly distinguish measured, preliminary, and synthetic data.
- The workload runs without the frontend or live scheduler.
- Owned tests and the full suite pass.
- No shared-contract files were edited without an approved coordination decision.

## Handoff report template

```markdown
Evaluation handoff
- Branch/commit:
- Owned files changed:
- Commands run and exact results:
- Workload seed/environment:
- Interfaces implemented:
- Measured runs completed (condition × sample count):
- Result artifact paths:
- Contract change requests:
- Known limitations/blockers:
- Snyk status:
```

