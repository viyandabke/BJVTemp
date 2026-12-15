"""SQLite-backed append-only event store (authoritative for operational events)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from engine.models import RuntimeEvent

from .store import EVENT_ADAPTER, BaseEventStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    event_id TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    draft_fingerprint TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (run_id, sequence)
);
"""


class SQLiteEventStore(BaseEventStore):
    def __init__(self, path: str | Path, *, allow_synthetic: bool = False) -> None:
        super().__init__(allow_synthetic=allow_synthetic)
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _decode(body: str) -> RuntimeEvent:
        return EVENT_ADAPTER.validate_json(body)

    def _lookup_key(self, idempotency_key: str) -> tuple[str, RuntimeEvent] | None:
        row = self._conn.execute(
            "SELECT draft_fingerprint, body FROM events WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        return (row[0], self._decode(row[1])) if row else None

    def _latest_sync(self, run_id: str) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) FROM events WHERE run_id = ?", (run_id,)
        ).fetchone()
        return int(row[0])

    def _insert_sync(self, event: RuntimeEvent, idempotency_key: str, fingerprint: str) -> None:
        self._conn.execute(
            "INSERT INTO events (run_id, sequence, event_id, type, idempotency_key,"
            " draft_fingerprint, body) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                event.run_id,
                event.sequence,
                event.event_id,
                event.type,
                idempotency_key,
                fingerprint,
                event.model_dump_json(),
            ),
        )

    def _list_sync(self, run_id: str, after_sequence: int) -> list[RuntimeEvent]:
        rows = self._conn.execute(
            "SELECT body FROM events WHERE run_id = ? AND sequence > ? ORDER BY sequence",
            (run_id, after_sequence),
        ).fetchall()
        return [self._decode(r[0]) for r in rows]

    def _run_ids_sync(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT run_id FROM events GROUP BY run_id ORDER BY MAX(rowid) DESC"
        ).fetchall()
        return [r[0] for r in rows]
