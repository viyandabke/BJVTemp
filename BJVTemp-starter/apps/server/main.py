"""Explicit fixture-only API for frontend development. Replace with real runtime."""
import json
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
app = FastAPI(title='Unnamed swarm runtime (fixture mode)')
FIXTURE = Path(__file__).resolve().parents[2] / 'fixtures' / 'events.jsonl'
@app.get('/health')
def health(): return {'ok':True,'mode':'synthetic_fixture'}
@app.get('/runs/{run_id}/events')
def events(run_id: str):
    if run_id != 'fixture': raise HTTPException(404, 'Real runtime not implemented')
    return StreamingResponse((f'data: {line}\n\n' for line in FIXTURE.read_text().splitlines()),media_type='text/event-stream')
@app.get('/runs/{run_id}/graph')
def graph(run_id: str):
    if run_id != 'fixture': raise HTTPException(404, 'Real runtime not implemented')
    return {'synthetic':True,'events':[json.loads(l) for l in FIXTURE.read_text().splitlines()]}
