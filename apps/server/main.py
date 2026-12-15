"""Explicit fixture-only API for frontend development. Replace with real runtime."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from engine.events import load_event_fixture

app = FastAPI(title="Unnamed swarm runtime (fixture mode)")
FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "events.jsonl"
FIXTURE_EVENTS = load_event_fixture(FIXTURE)


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "mode": "synthetic_fixture",
        "synthetic": True,
        "schema_version": 1,
    }


@app.get("/runs/{run_id}/events")
def events(run_id: str):
    if run_id != "fixture":
        raise HTTPException(404, "Real runtime not implemented")
    return StreamingResponse(
        (f"data: {event.model_dump_json()}\n\n" for event in FIXTURE_EVENTS),
        media_type="text/event-stream",
    )


@app.get("/runs/{run_id}/graph")
def graph(run_id: str) -> dict:
    if run_id != "fixture":
        raise HTTPException(404, "Real runtime not implemented")
    return {
        "run_id": run_id,
        "synthetic": True,
        "events": [event.model_dump(mode="json") for event in FIXTURE_EVENTS],
    }
