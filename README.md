# Project name undecided

A collaborative runtime where coding-agent swarms explore a shared solution space, persist discoveries, and dynamically redirect relevant active agents based on newly acquired knowledge.

> Traditional parallel computing shares memory. This project makes parallel intelligence share discoveries.

> **Developer preview:** the runtime and workload extension interface work, but the public API is not yet stable.

The runtime uses deterministic workload evaluators to turn verified discoveries into scheduling decisions. Frontier mode is domain-independent: workloads provide their seed, predicates, trusted checks, agent context, and team objectives through `workload.json`. The included `kvstore` and unrelated `slug` workloads exercise the same runtime path.

## Define a workload

Copy [`workloads/workload.example.json`](workloads/workload.example.json) into `workloads/<name>/workload.json`, add the referenced files, and follow [`workloads/README.md`](workloads/README.md). A probe exits `0` when its predicate holds, or exits `1` and prints a final JSON object containing `{"predicate": "<key>", "holds": false}` for a reproduced counterexample.

```bash
python scripts/demo_run.py --mode frontier --workload slug --no-memory
```

The runtime hides workload-owned answer keys from agent seeds and restores trusted evaluator files before checking candidate snapshots. Reactive mode remains the legacy kvstore-only path.

## Start here

- [Project context](docs/PROJECT_CONTEXT.md)
- [Current coordination status](docs/coordination/STATUS.md)
- [Agent operating guide](AGENTS.md)
- [Exhaustive specification](InitialSpec.md)
- [Hackathon requirements](docs/HACKATHON.md)

## Repository layout

```text
apps/server/          FastAPI control plane and event streaming
apps/web/             React/TypeScript multiplayer workspace
engine/               Domain models, scheduler, runtime, memory, graph
evals/                Workloads, deterministic verification, benchmarks
fixtures/             Explicitly synthetic integration fixtures and seed data
workloads/             Domain workload manifests, seeds, and trusted checks
packages/contracts/   Generated JSON Schema and downstream shared types
scripts/              Schema generation and development utilities
tests/                Contract, scheduler, fixture, server, and integration tests
docs/coordination/    Status, decisions, workstream briefs, integration gates
```

## Development

Python 3.11+ is recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest -q
uvicorn apps.server.main:app --reload
```

Before agent work, run `entire status`. Use a dedicated branch/worktree, keep secrets in an ignored `.env`, and never report synthetic fixtures as real executions or benchmarks.

## License

Licensed under the [Apache License 2.0](LICENSE).
