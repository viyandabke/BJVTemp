"""Event store implementations shared logic + in-memory store.

Both stores serialize writes with a ``threading.Lock`` so they are safe to use
from several event loops / threads (e.g. the orchestrator loop and the server
loop). Subscribers are notified via ``loop.call_soon_threadsafe`` while the
write lock is held, so notification order always equals sequence order.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, TypeAdapter

from engine.models import RuntimeEvent
from engine.ports import DuplicateEventError, EventDraft

EVENT_ADAPTER: TypeAdapter[RuntimeEvent] = TypeAdapter(RuntimeEvent)
SCHEMA_VERSION = 1


class SyntheticDraftError(ValueError):
    """A synthetic draft was appended to a store that only accepts live events."""


def draft_to_dict(draft: EventDraft) -> dict[str, Any]:
    payload = draft.payload
    if type(payload) is BaseModel:
        # EventDraft's ``BaseModel | dict`` union coerces plain dicts into an
        # empty BaseModel, silently dropping the data. Fail loudly instead.
        raise ValueError(
            "EventDraft payload was coerced to a bare BaseModel (dict payload lost);"
            " pass the typed payload model from engine.models.events"
        )
    if isinstance(payload, BaseModel):
        payload_dict = payload.model_dump(mode="json")
    else:
        payload_dict = json.loads(json.dumps(payload, default=str))
    return {
        "tenant_id": draft.tenant_id,
        "project_id": draft.project_id,
        "run_id": draft.run_id,
        "actor": draft.actor.model_dump(mode="json"),
        "type": draft.type,
        "payload": payload_dict,
        "synthetic": draft.synthetic,
    }


def draft_fingerprint(draft: EventDraft) -> str:
    canonical = json.dumps(draft_to_dict(draft), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def build_event(draft: EventDraft, sequence: int) -> RuntimeEvent:
    """Assemble and validate a full event. Raises pydantic.ValidationError."""
    raw = draft_to_dict(draft)
    raw.update(
        event_id=str(uuid.uuid4()),
        schema_version=SCHEMA_VERSION,
        sequence=sequence,
        timestamp=datetime.now(UTC),
    )
    return EVENT_ADAPTER.validate_python(raw)


class _Subscriber:
    __slots__ = ("run_id", "loop", "queue")

    def __init__(self, run_id: str, loop: asyncio.AbstractEventLoop) -> None:
        self.run_id = run_id
        self.loop = loop
        self.queue: asyncio.Queue[RuntimeEvent] = asyncio.Queue()


class BaseEventStore:
    """Implements the EventStore protocol on top of four sync primitives."""

    def __init__(self, *, allow_synthetic: bool = False) -> None:
        self._lock = threading.Lock()
        self._subscribers: set[_Subscriber] = set()
        self._allow_synthetic = allow_synthetic

    # -- sync primitives (called with self._lock held for writes) ----------
    def _lookup_key(self, idempotency_key: str) -> tuple[str, RuntimeEvent] | None:
        raise NotImplementedError

    def _latest_sync(self, run_id: str) -> int:
        raise NotImplementedError

    def _insert_sync(self, event: RuntimeEvent, idempotency_key: str, fingerprint: str) -> None:
        raise NotImplementedError

    def _list_sync(self, run_id: str, after_sequence: int) -> list[RuntimeEvent]:
        raise NotImplementedError

    # -- protocol ----------------------------------------------------------
    def _append_sync(self, draft: EventDraft, idempotency_key: str) -> RuntimeEvent:
        if draft.synthetic and not self._allow_synthetic:
            raise SyntheticDraftError("live event store rejects synthetic drafts")
        fingerprint = draft_fingerprint(draft)
        with self._lock:
            existing = self._lookup_key(idempotency_key)
            if existing is not None:
                stored_fingerprint, stored_event = existing
                if stored_fingerprint != fingerprint:
                    raise DuplicateEventError(
                        f"idempotency key {idempotency_key!r} reused with a different draft"
                    )
                return stored_event
            event = build_event(draft, self._latest_sync(draft.run_id) + 1)
            self._insert_sync(event, idempotency_key, fingerprint)
            for sub in list(self._subscribers):
                if sub.run_id == event.run_id:
                    try:
                        sub.loop.call_soon_threadsafe(sub.queue.put_nowait, event)
                    except RuntimeError:  # loop closed
                        self._subscribers.discard(sub)
            return event

    async def append(self, draft: EventDraft, idempotency_key: str) -> RuntimeEvent:
        return await asyncio.to_thread(self._append_sync, draft, idempotency_key)

    async def list(self, run_id: str, after_sequence: int = 0) -> list[RuntimeEvent]:
        return await asyncio.to_thread(self._locked_list, run_id, after_sequence)

    async def latest_sequence(self, run_id: str) -> int:
        return await asyncio.to_thread(self._locked_latest, run_id)

    async def run_ids(self) -> list[str]:
        """Every run with at least one event, most recently written first."""
        return await asyncio.to_thread(self._locked_run_ids)

    def _locked_run_ids(self) -> list[str]:
        with self._lock:
            return self._run_ids_sync()

    def _run_ids_sync(self) -> list[str]:
        raise NotImplementedError

    def _locked_list(self, run_id: str, after_sequence: int) -> list[RuntimeEvent]:
        with self._lock:
            return self._list_sync(run_id, after_sequence)

    def _locked_latest(self, run_id: str) -> int:
        with self._lock:
            return self._latest_sync(run_id)

    async def subscribe(self, run_id: str, after_sequence: int = 0) -> AsyncIterator[RuntimeEvent]:
        sub = _Subscriber(run_id, asyncio.get_running_loop())
        # Register and snapshot under the same lock: every event is either in
        # the replay or delivered to the queue (possibly both; deduped below).
        with self._lock:
            self._subscribers.add(sub)
            replay = self._list_sync(run_id, after_sequence)
        last = after_sequence
        try:
            for event in replay:
                if event.sequence > last:
                    last = event.sequence
                    yield event
            while True:
                event = await sub.queue.get()
                if event.sequence > last:
                    last = event.sequence
                    yield event
        finally:
            with self._lock:
                self._subscribers.discard(sub)


class InMemoryEventStore(BaseEventStore):
    def __init__(self, *, allow_synthetic: bool = False) -> None:
        super().__init__(allow_synthetic=allow_synthetic)
        self._events: dict[str, list[RuntimeEvent]] = {}
        self._keys: dict[str, tuple[str, RuntimeEvent]] = {}

    def _lookup_key(self, idempotency_key: str) -> tuple[str, RuntimeEvent] | None:
        return self._keys.get(idempotency_key)

    def _latest_sync(self, run_id: str) -> int:
        events = self._events.get(run_id)
        return events[-1].sequence if events else 0

    def _insert_sync(self, event: RuntimeEvent, idempotency_key: str, fingerprint: str) -> None:
        self._events.setdefault(event.run_id, []).append(event)
        self._keys[idempotency_key] = (fingerprint, event)

    def _list_sync(self, run_id: str, after_sequence: int) -> list[RuntimeEvent]:
        return [e for e in self._events.get(run_id, []) if e.sequence > after_sequence]

    def _run_ids_sync(self) -> list[str]:
        return list(reversed(self._events))
