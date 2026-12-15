# Project name undecided

A collaborative runtime where coding-agent swarms explore a shared solution space, persist discoveries, and dynamically redirect relevant active agents based on newly acquired knowledge.

> Traditional parallel computing shares memory. This project makes parallel intelligence share discoveries.

This repository is under active hackathon development. The current server begins in explicitly labeled synthetic-fixture mode; it is not yet the real agent engine.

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
