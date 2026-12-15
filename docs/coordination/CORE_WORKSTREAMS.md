# Core workstreams (parallel build)

Lead: Jay + core-lead chat (branch `core`). Contract: `engine/ports.py` (core-internal, lead-owned). Lead also owns `scripts/demo_run.py` and `scripts/demo_fresh_recall.py` (moved from chat B at 12:15).
Each workstream branches from `core`, owns only its files, tests first, and never edits
`engine/models/**`, `packages/contracts/**`, `fixtures/**`, `engine/ports.py`, `evals/**`, `apps/web/**`.
Need a port change? Report it to the lead; do not edit the port.

| Workstream | Branch | Worktree | Owns |
|---|---|---|---|
| Events | `core-events` | `.claude/worktrees/core-events` | `engine/events/store.py`, `engine/events/sqlite_store.py`, `engine/events/projection.py`, `apps/server/**`, `tests/events/**`, `tests/server/**` |
| Agents | `core-agents` | `.claude/worktrees/core-agents` | `engine/agents/**`, `tests/agents/**` |
| Workspace | `core-workspace` | `.claude/worktrees/core-workspace` | `engine/runtime/workspace.py`, `tests/runtime/test_workspace*.py` |
| Memory | `core-memory` | `.claude/worktrees/core-memory` | `engine/memory/**`, `tests/memory/**`, `scripts/cognee_smoke.py` |
| Orchestrator (chat B) | `core-orchestrator` | `.claude/worktrees/core-orchestrator` | `engine/runtime/orchestrator.py`, `engine/runtime/context.py`, `engine/runtime/evaluator_adapter.py`, `workloads/**`, `tests/runtime/test_orchestrator*.py`, `tests/workloads/**` |

Merge order into `core` (lead only): workspace, events, agents, memory, orchestrator.
`core` merges to `main` only when the vertical slice runs, with Jay's OK.

Shared Python env: `/Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core/.venv` (3.12). Run tests from your
worktree root as `<venv>/bin/python -m pytest -q`. Commit small and often on your branch; do not push.

## Entire provenance (judged — required for every agent/session)
- At session start, record intent as its own shell call: `echo "Entire-Session-Intent: <workstream - what you are building>"`
  (plain words, no quotes inside, no secrets). Re-run it if your direction changes.
- Every commit body includes `Decision:` (what you chose and why) and `Verified:` (exact command + result).
  Commits are what create Entire checkpoints, so commit at each meaningful step.
- Never put secrets (keys, service URLs with tokens) in commits, intents, logs, or output.
