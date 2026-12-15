from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, TypeAdapter

from engine.models import RuntimeEvent, Usage
from engine.ports import (
    AgentHandle,
    AgentRunRequest,
    AgentRunResult,
    AgentStreamItem,
    EventDraft,
    MemoryQuery,
    MemoryRecallResult,
    MemorySource,
    MemoryWriteReceipt,
    RecalledItem,
    StopResult,
)


class RecordingEventStore:
    def __init__(self) -> None:
        self.events: list[RuntimeEvent] = []
        self._keys: dict[str, RuntimeEvent] = {}
        self._adapter = TypeAdapter(RuntimeEvent)

    async def append(self, draft: EventDraft, idempotency_key: str) -> RuntimeEvent:
        if idempotency_key in self._keys:
            return self._keys[idempotency_key]
        draft_data = draft.model_dump(exclude={"payload"})
        payload = draft.payload.model_dump() if isinstance(draft.payload, BaseModel) else draft.payload
        data = {
            "event_id": f"event-{len(self.events) + 1}",
            "schema_version": 1,
            "sequence": len(self.events) + 1,
            "timestamp": datetime.now(UTC),
            **draft_data,
            "payload": payload,
        }
        event = self._adapter.validate_python(data)
        self.events.append(event)
        self._keys[idempotency_key] = event
        return event

    async def list(self, run_id: str, after_sequence: int = 0) -> list[RuntimeEvent]:
        return [event for event in self.events if event.run_id == run_id and event.sequence > after_sequence]

    async def latest_sequence(self, run_id: str) -> int:
        events = await self.list(run_id)
        return events[-1].sequence if events else 0

    async def subscribe(self, run_id: str, after_sequence: int = 0):
        for event in await self.list(run_id, after_sequence):
            yield event


class RecordingMemory:
    def __init__(self) -> None:
        self.sources: list[MemorySource] = []
        self.items: list[RecalledItem] = []
        self.persisted = []

    async def ingest_source(self, source: MemorySource) -> MemoryWriteReceipt:
        self.sources.append(source)
        return MemoryWriteReceipt(status="persisted", record_ref=f"memory:{source.id}", dataset="test", source_ids=[source.id])

    async def persist_discovery(self, discovery, tenant_id: str, project_id: str) -> MemoryWriteReceipt:
        self.persisted.append(discovery)
        self.items.append(RecalledItem(text=discovery.summary, discovery_id=discovery.id, record_ref=f"memory:{discovery.id}"))
        return MemoryWriteReceipt(status="persisted", record_ref=f"memory:{discovery.id}", dataset="test", source_ids=[])

    async def recall(self, query: MemoryQuery) -> MemoryRecallResult:
        return MemoryRecallResult(items=list(self.items), latency_ms=1.0)

    async def record_feedback(self, feedback) -> MemoryWriteReceipt:
        return MemoryWriteReceipt(status="persisted", record_ref="feedback:1", dataset="test")


class CoordinatedAgentProvider:
    name = "coordinated-fake"

    def __init__(self, expected_initial_agents: int = 3) -> None:
        self.requests: dict[str, AgentRunRequest] = {}
        self._all_started = asyncio.Event()
        self._stops: dict[str, asyncio.Event] = {}
        self.expected_initial_agents = expected_initial_agents

    async def start(self, request: AgentRunRequest) -> AgentHandle:
        self.requests[request.agent_id] = request
        self._stops[request.agent_id] = asyncio.Event()
        initial = [item for item in self.requests.values() if not item.revised_constraints]
        if len(initial) >= self.expected_initial_agents:
            self._all_started.set()
        if request.revised_constraints:
            path = request.workspace_path / "kvstore.py"
            source = path.read_text()
            source = source.replace(
                "with self._lock:\n            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}\n        time.sleep(0)\n        with self._lock:\n            self._data.update(revised)",
                "with self._lock:\n            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}\n            self._data.update(revised)",
            )
            path.write_text(source)
        return AgentHandle(agent_id=request.agent_id, provider=self.name, started_at=datetime.now(UTC))

    async def stream(self, handle: AgentHandle):
        yield AgentStreamItem(kind="text", preview=f"working:{handle.agent_id}", timestamp=datetime.now(UTC))

    async def request_stop(self, handle: AgentHandle, reason: str) -> StopResult:
        self._stops[handle.agent_id].set()
        return StopResult(graceful=True, reason=reason)

    async def wait(self, handle: AgentHandle) -> AgentRunResult:
        request = self.requests[handle.agent_id]
        if request.revised_constraints:
            return AgentRunResult(exit_status="completed", usage=Usage(turns=1))
        await self._all_started.wait()
        if request.team_id == "team-infra":
            return AgentRunResult(exit_status="completed", usage=Usage(turns=1))
        try:
            await asyncio.wait_for(self._stops[handle.agent_id].wait(), timeout=2.0)
            return AgentRunResult(exit_status="stopped", stop_reason="verified contradiction", usage=Usage(turns=1))
        except TimeoutError:
            return AgentRunResult(exit_status="completed", usage=Usage(turns=1))
