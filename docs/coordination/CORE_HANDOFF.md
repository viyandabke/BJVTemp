# Core lead handoff (written 12:15 PST by the previous core-lead session)

> **UPDATE 13:31 PST: read `docs/coordination/LEAD_HANDOFF_1330.md` first.** NEXT_PHASE steps A–D are done and on `main`; frontier is the launcher default.

You are the new **core lead** for Jay. You coordinate; you do not build the orchestrator yourself.
Submission deadline: **3:30 PM PST** (presentations 4:15). Check `date` first.

> **UPDATE 12:58 PST — read `docs/coordination/NEXT_PHASE.md` first.** The vertical slice and fresh
> recall are live and on `main` (`a511b2d`, tag `demo-safe`); Chat B (Codex orchestrator) is finished
> and merged, so the "check in on Chat B" section below is history. Agreed direction:
> `docs/DIRECTION.md`. Decisions D-013…D-016. Environment, rules and the secret scan below still apply.
> This phase there is no separate orchestrator chat: the lead builds the NEXT_PHASE work directly.

## Where things are
- Lead worktree: `/Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core` (branch `core`, pushed to origin).
  Python 3.12 env: `.venv/bin/python` in that worktree (shared by all core worktrees). `.env` there is a symlink
  to the gitignored main-checkout `.env` (`COGNEE_API_KEY`, `COGNEE_SERVICE_URL`). Never print those values.
- `main` (origin): foundation + teammate Entire setup (`f294f95`). `core` merges to `main` only with Jay's OK.
- Merged into `core`, all green (`.venv/bin/python -m pytest -q` → 134 passed, 2 skipped):
  - `engine/runtime/workspace.py` — GitWorktreeManager (branch `cand/<id>` per candidate; snapshot/diff/fork).
  - `engine/events/{store,sqlite_store,projection}.py`, `apps/server/main.py` — event store, SSE, graph, `create_app(store, controller)`.
  - `engine/agents/{claude_code,fake,prompt}.py` — headless `claude` provider (live haiku smoke passed) + fake.
  - `engine/memory/{cognee_memory,records,outbox,fake}.py`, `scripts/cognee_smoke.py` — Cognee Cloud (live load→quit→recall passed).
- Contracts: `engine/ports.py` (core-internal, YOU own it), `engine/models/**` + `packages/contracts/**` (shared, frozen).
- Decisions D-009…D-012 in `docs/coordination/DECISIONS.md`. Ownership map: `docs/coordination/CORE_WORKSTREAMS.md`.

## Critical path: Chat B (orchestrator) — check in on it
Chat B is a **Codex** session (you cannot message it; Jay relays) working in
`/Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core-orchestrator` on branch `core-orchestrator`.
Its brief + integration notes: `docs/coordination/CHAT_B_ORCHESTRATOR.md`.

How to check progress without disturbing it (read-only):
```bash
cd /Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core-orchestrator
git log --oneline core..core-orchestrator      # its commits (Decision:/Verified: bodies)
git status -s                                   # uncommitted work
/Users/jt/Desktop/Projects/BJVTemp/.claude/worktrees/core/.venv/bin/python -m pytest -q tests/runtime tests/workloads
entire session list                             # is the Codex session active?
```
Expected deliverables (check each): `workloads/kvstore/` with planted non-atomic `batch_write` + deterministic
probe; `engine/runtime/evaluator_adapter.py`; `engine/runtime/orchestrator.py` implementing `RunController`
and the full negative-discovery sequence (CORE_BRIEF steps 1–11) emitting typed events; `scripts/demo_run.py`;
`scripts/demo_fresh_recall.py`. Gotchas it must handle (tell Jay if missing): `.swarm/` in the workload
`.gitignore`; `wait_indexed()` before relying on a fresh Cognee write; Cognee score lower = closer; the
orchestrator emits `memory.*` events itself; `agent.replanned` only after the new agent actually starts.

When it has a working slice: review the diff (stay inside its owned files), run full `pytest -q`, merge
`core-orchestrator` into `core` with `--no-ff`, push `core` (Jay already approved pushing `core`).

## Timeline (aggressive)
- 1:45 real vertical slice: live agents, verified counterexample, pause + real replan, Cognee write.
- 2:30 demo-ready: fresh-start recall (new process changes its plan), frontend on live SSE, backup recording.
- 3:00 freeze: Snyk scan (Code + deps) and fix, Entire decision checkpoint, submission claims audited.
- 3:15 submit.
Scope cuts in order if behind: positive transfer/fusion (already cut) → 2 teams instead of 3 → skip
`--no-memory` comparison run.

## Lead work you can do in parallel (ask Jay which)
1. Wire `scripts/demo_run.py`-style launcher if Chat B hasn't: uvicorn + `SQLiteEventStore` + real
   `CogneeMemory.from_env()` + `ClaudeCodeProvider` + orchestrator as controller.
2. Seed Cognee for the demo: `.venv/bin/python scripts/cognee_smoke.py load --project local-project`
   (note: smoke writes a SMOKE TEST discovery; don't present it as a runtime discovery).
3. Snyk: `snyk test` / `snyk code test` (or the Snyk plugin) on the repo; fix and rerun.
4. Tell the frontend teammate: SSE `GET /runs/{id}/events?after_sequence=N` (frames `id: <sequence>`),
   `GET /runs/{id}/graph` → `{snapshot: {nodes, edges(kind: ancestry|causal), discoveries, agents, last_sequence}}`.

## Rules (non-negotiable)
- LLMs propose; deterministic checks enforce. Only verified, scoped contradictions pause work.
- Never present fakes/fixtures as live. Live events `synthetic=False`.
- Entire provenance is judged: record a session intent line at start; every commit body has `Decision:` and
  `Verified:`; commits create checkpoints. Before any push, scan outgoing checkpoints for secrets:
  ```bash
  bash -c 'set -a; . ./.env; set +a; for id in $(git log --format="%(trailers:key=Entire-Checkpoint,valueonly,separator=)" origin/core..core | sort -u | grep .); do echo "$id $(entire checkpoint explain "$id" --raw-transcript 2>/dev/null | grep -cF "$COGNEE_API_KEY")"; done'
  ```
  (all counts must be 0; the 12:15 push was verified clean).
- No push to `main`, merge to `main`, or submission without Jay's explicit OK.
