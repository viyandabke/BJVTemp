"""HTTP API for the swarm runtime.

Fixture mode: run_id ``fixture`` always serves the synthetic, validated
fixture log (``synthetic: true``). Every other run_id is served from the live
EventStore; live events are never synthetic and fixture events are never mixed
into live runs.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import Body, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from engine.events import load_event_fixture
from engine.events.projection import project_graph
from engine.models import RuntimeEvent
from engine.ports import (
    EventStore,
    MemoryFeedback,
    MemoryPort,
    MemoryQuery,
    RunController,
    StartRunRequest,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = REPO_ROOT / "fixtures" / "events.jsonl"
FIXTURE_RUN_ID = "fixture"
DEFAULT_DB = REPO_ROOT / "artifacts" / "runtime.db"
CORS_ORIGINS = [
    f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (3000, 5173)
]
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class PauseRequest(BaseModel):
    reason: str = "paused by operator"


def _frame(event: RuntimeEvent) -> str:
    return f"id: {event.sequence}\ndata: {event.model_dump_json()}\n\n"


def _summary(run_id: str, snapshot: dict, synthetic: bool) -> dict:
    return {
        "run_id": run_id,
        "status": snapshot["run"]["status"],
        "goal_id": snapshot["run"]["goal_id"],
        "team_ids": snapshot["run"]["team_ids"],
        "last_sequence": snapshot["last_sequence"],
        "event_count": snapshot["event_count"],
        "candidate_count": len(snapshot["nodes"]),
        "agent_count": len(snapshot["agents"]),
        "discovery_count": len(snapshot["discoveries"]),
        "synthetic": synthetic,
    }


def create_app(
    store: EventStore | None = None,
    controller: RunController | None = None,
    fixture_path: Path = FIXTURE,
    memory: MemoryPort | None = None,
    keepalive_seconds: float = 15.0,
) -> FastAPI:
    fixture_events = load_event_fixture(fixture_path)
    mode = "live" if store is not None else "synthetic_fixture"
    app = FastAPI(title=f"Swarm runtime ({mode})")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )
    app.state.store = store
    app.state.controller = controller
    app.state.memory = memory
    start_run_keys: dict[str, str] = {}

    def require_store() -> EventStore:
        if store is None:
            raise HTTPException(404, "Live runtime not configured; only run 'fixture' is available")
        return store

    def require_memory() -> MemoryPort:
        if memory is None:
            raise HTTPException(503, "No memory backend attached")
        return memory

    def require_controller() -> RunController:
        if controller is None:
            raise HTTPException(503, "No run controller attached")
        return controller

    async def live_events(run_id: str) -> list[RuntimeEvent]:
        events = await require_store().list(run_id)
        if not events:
            raise HTTPException(404, f"Unknown run {run_id!r}")
        return events

    @app.get("/health")
    def health() -> dict:
        return {
            "ok": True,
            "mode": mode,
            "synthetic": store is None,
            "schema_version": 1,
            "controller_attached": controller is not None,
            "memory_attached": memory is not None,
            "fixture_run_id": FIXTURE_RUN_ID,
        }

    @app.get("/runs/{run_id}/events")
    async def events(
        run_id: str,
        after_sequence: int = Query(0, ge=0),
        follow: bool = True,
        last_event_id: str | None = Header(None),
    ):
        if last_event_id and last_event_id.strip().isdigit():
            after_sequence = max(after_sequence, int(last_event_id.strip()))

        if run_id == FIXTURE_RUN_ID:
            replay = [e for e in fixture_events if e.sequence > after_sequence]
            return StreamingResponse(
                (f"data: {event.model_dump_json()}\n\n" for event in replay),
                media_type="text/event-stream",
                headers=SSE_HEADERS,
            )

        live = require_store()
        if await live.latest_sequence(run_id) == 0:
            raise HTTPException(404, f"Unknown run {run_id!r}")

        if not follow:
            replay = await live.list(run_id, after_sequence)
            return StreamingResponse(
                (_frame(e) for e in replay), media_type="text/event-stream", headers=SSE_HEADERS
            )

        async def stream() -> AsyncIterator[str]:
            queue: asyncio.Queue[RuntimeEvent] = asyncio.Queue()

            async def pump() -> None:
                async for event in live.subscribe(run_id, after_sequence):
                    await queue.put(event)

            task = asyncio.create_task(pump())
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), keepalive_seconds)
                    except TimeoutError:
                        if task.done():
                            return
                        yield ": keepalive\n\n"
                        continue
                    yield _frame(event)
            finally:
                task.cancel()

        return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)

    @app.get("/runs/{run_id}/graph")
    async def graph(run_id: str) -> dict:
        if run_id == FIXTURE_RUN_ID:
            return {
                "run_id": run_id,
                "synthetic": True,
                "snapshot": project_graph(fixture_events),
                "events": [event.model_dump(mode="json") for event in fixture_events],
            }
        return {
            "run_id": run_id,
            "snapshot": project_graph(await live_events(run_id)),
            "synthetic": False,
        }

    @app.get("/runs")
    async def list_runs() -> dict:
        """Live runs in the event store, newest first, for the workspace run picker."""
        live = require_store()
        return {
            "runs": [
                _summary(run_id, project_graph(await live.list(run_id)), False)
                for run_id in await live.run_ids()
            ]
        }

    @app.get("/runs/{run_id}")
    async def run_summary(run_id: str) -> dict:
        if run_id == FIXTURE_RUN_ID:
            return _summary(run_id, project_graph(fixture_events), True)
        return _summary(run_id, project_graph(await live_events(run_id)), False)

    @app.post("/runs")
    async def start_run(
        request: StartRunRequest, idempotency_key: str | None = Header(None)
    ) -> dict:
        ctl = require_controller()
        if idempotency_key and idempotency_key in start_run_keys:
            return {"run_id": start_run_keys[idempotency_key]}
        run_id = await ctl.start_run(request)
        if idempotency_key:
            start_run_keys[idempotency_key] = run_id
        return {"run_id": run_id}

    @app.post("/runs/{run_id}/pause")
    async def pause_run(
        run_id: str,
        body: PauseRequest | None = Body(None),
        idempotency_key: str | None = Header(None),
    ) -> dict:
        ctl = require_controller()
        reason = (body or PauseRequest()).reason
        return {"run_id": run_id, "paused": await ctl.pause_run(run_id, reason)}

    @app.post("/agents/{agent_id}/pause")
    async def pause_agent(
        agent_id: str,
        body: PauseRequest | None = Body(None),
        idempotency_key: str | None = Header(None),
    ) -> dict:
        ctl = require_controller()
        reason = (body or PauseRequest()).reason
        return {"agent_id": agent_id, "paused": await ctl.pause_agent(agent_id, reason)}

    @app.post("/memory/feedback")
    async def memory_feedback(feedback: MemoryFeedback) -> dict:
        """Write a confirm/correct/retract verdict on a discovery into Cognee.

        The correction becomes its own record in the tenant/project dataset, so
        later recalls (including after a restart) return it next to the discovery.
        """
        receipt = await require_memory().record_feedback(feedback)
        if receipt.status == "failed":
            raise HTTPException(502, receipt.error or "memory write failed")
        return receipt.model_dump(mode="json")

    @app.get("/memory/recall")
    async def memory_recall(
        q: str = Query(..., min_length=1, max_length=2000),
        tenant_id: str = "local-tenant",
        project_id: str = "local-project",
        top_k: int = Query(5, ge=1, le=20),
    ) -> dict:
        """Runtime recall from Cognee; items are untrusted reference data."""
        result = await require_memory().recall(
            MemoryQuery(text=q, tenant_id=tenant_id, project_id=project_id, top_k=top_k)
        )
        return result.model_dump(mode="json")

    return app


def _default_store() -> EventStore:
    from engine.events.sqlite_store import SQLiteEventStore

    return SQLiteEventStore(os.environ.get("SWARM_DB", str(DEFAULT_DB)))


app = create_app(store=_default_store())
