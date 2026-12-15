# Core workstreams (parallel build)

Lead: Jay + core-lead chat (branch `core`). Contract: `engine/ports.py` (core-internal, lead-owned).
Each workstream branches from `core`, owns only its files, tests first, and never edits
`engine/models/**`, `packages/contracts/**`, `fixtures/**`, `engine/ports.py`, `evals/**`, `apps/web/**`.
Need a port change? Report it to the lead; do not edit the port.

| Workstream | Branch | Worktree | Owns |
|---|---|---|---|
| Events | `core-events` | `.claude/worktrees/core-events` | `engine/events/store.py`, `engine/events/sqlite_store.py`, `engine/events/projection.py`, `apps/server/**`, `tests/events/**`, `tests/server/**` |
| Agents | `core-agents` | `.claude/worktrees/core-agents` | `engine/agents/**`, `tests/agents/**` |
| Workspace | `core-workspace` | `.claude/worktrees/core-workspace` | `engine/runtime/workspace.py`, `tests/runtime/test_workspace*.py` |
| Memory | `core-memory` | `.claude/worktrees/core-memory` | `engine/memory/**`, `tests/memory/**`, `scripts/cognee_smoke.py` |
| Orchestrator (chat B) | `core-orchestrator` | `.claude/worktrees/core-orchestrator` | `engine/runtime/orchestrator.py`, `engine/runtime/context.py`, `engine/runtime/evaluator_adapter.py`, `workloads/**`, `scripts/demo_*.py`, `tests/runtime/test_orchestrator*.py`, `tests/workloads/**` |

Merge order into `core` (lead only): workspace, events, agents, memory, orchestrator.
`core` merges to `main` only when the vertical slice runs, with Jay's OK.

Shared Python env: `/Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core/.venv` (3.12). Run tests from your
worktree root as `<venv>/bin/python -m pytest -q`. Commit small and often on your branch; do not push.
