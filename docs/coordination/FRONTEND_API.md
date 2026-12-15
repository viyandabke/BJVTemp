# Frontend ↔ runtime API (live, from core lead, 12:25 PST)

Everything below is implemented in `apps/server/main.py` and merged to `main`.
Schema source of truth: `packages/contracts/runtime-event.schema.json` (TS types can be generated from it).

## Run the server locally

```bash
.venv/bin/python -m uvicorn apps.server.main:app --port 8000   # fixture run + any live runs already in the DB
.venv/bin/python scripts/demo_run.py --start                   # live: real agents + Cognee (after orchestrator merge)
```

Base URL `http://127.0.0.1:8000`. CORS allows `http://localhost:3000` and `http://localhost:5173` only;
tell the core lead if you serve from another origin.

## Endpoints

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | `{ok, mode: "live"\|"synthetic_fixture", synthetic, controller_attached, fixture_run_id: "fixture"}` |
| GET | `/runs/{id}` | `{run_id, status, goal_id, team_ids, last_sequence, event_count, candidate_count, agent_count, discovery_count, synthetic}` |
| GET | `/runs/{id}/graph` | `{run_id, synthetic, snapshot}` (fixture run also includes `events`) |
| GET | `/runs/{id}/events?after_sequence=N&follow=true` | SSE stream of `RuntimeEvent` |
| POST | `/runs` | body `StartRunRequest` → `{run_id}` (503 if no controller attached) |
| POST | `/runs/{id}/pause` | body `{reason}` → `{run_id, paused}` |
| POST | `/agents/{agent_id}/pause` | body `{reason}` → `{agent_id, paused}` |

`StartRunRequest`: `{objective: string, team_ids?: string[], workload?: "kvstore", tenant_id?, project_id?, budget?: {turn_limit?, wall_clock_seconds?, monetary_limit_usd?, token_limit?, tool_call_limit?}}`.
`POST /runs` also accepts an `Idempotency-Key` header. Unknown live run → 404.

## SSE

- Each live frame: `id: <sequence>\ndata: <RuntimeEvent JSON>\n\n`. Sequences are per run, strictly increasing.
- Comment frames `: connected` and `: keepalive` (every 15 s), which you can ignore.
- Reconnect: `EventSource` sends `Last-Event-ID` automatically and the server resumes after it; you can also pass `?after_sequence=N`.
- `follow=false` replays what exists and closes.
- The fixture run (`/runs/fixture/events`) has no `id:` lines and closes after replay. **It is synthetic**: every event has
  `synthetic: true`, so show the fixture banner. Live events are always `synthetic: false`.

Recommended client flow: `GET /runs/{id}/graph` → render `snapshot` → open SSE with
`after_sequence = snapshot.last_sequence` → apply events idempotently by `event_id`.

## `snapshot` shape (`/runs/{id}/graph`)

```jsonc
{
  "run":   {"id", "status", "goal_id", "team_ids": []},
  "nodes": [{"id", "team_id", "status", "parent_ids": [], "snapshot_id"}],          // candidates
  "edges": [{"id", "kind": "ancestry"|"causal", "relation", "source", "target", "discovery_id"}],
  "discoveries": [{"id", "kind", "status", "summary", "verified"?}],
  "agents": [{"id", "candidate_id", "status": "running"|"leased"|"paused"|"replanned", "provider", "model"}],
  "last_sequence": 0, "event_count": 0, "synthetic": false
}
```

Edge relations: `ancestry/parent` (candidate → child candidate); `causal` with relation
`direct_impact`, `downstream_impact`, `pruned` or `replanned`. **For causal edges `source` is a discovery id, not
a candidate**, so render discoveries as their own nodes (or as badges) for those edges to resolve.

## Event types (the `type` field)

`run.started`, `run.completed`, `goal.updated`, `candidate.created`, `candidate.status_changed`, `candidate.fused`,
`agent.leased`, `agent.started`, `agent.output` (previews only), `agent.paused`, `agent.replanned`,
`evaluation.completed`, `discovery.learned`, `discovery.status_changed`, `constraint.verified`, `impact.analyzed`,
`frontier.pruned`, `knowledge.transferred`, `memory.recalled`, `memory.persisted`, `budget.changed`, `checkpoint.linked`.

The demo story to highlight is: two teams start → infra's evaluation reproduces lost updates in `batch_write` →
`discovery.learned` → `memory.persisted` (Cognee) → `constraint.verified` → `impact.analyzed` → the performance
agent gets `agent.paused` → a child candidate plus `agent.replanned`. In a fresh run, `memory.recalled` surfaces
that discovery before agents start.

Live scope: 2 teams (`team-infra`, `team-performance`). Security/fusion/transfer events may not appear live.
