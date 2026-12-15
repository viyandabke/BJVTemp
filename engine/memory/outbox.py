"""Durable SQLite outbox for memory writes that failed or await indexing."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

PENDING_WRITE = "pending_write"
PENDING_INDEX = "pending_index"
DONE = "done"


@dataclass
class OutboxEntry:
    record_ref: str
    dataset: str
    marker: str
    document: str
    source_ids: list[str]
    state: str
    attempts: int
    last_error: str | None


class Outbox:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS outbox (
                    record_ref TEXT PRIMARY KEY,
                    dataset TEXT NOT NULL,
                    marker TEXT NOT NULL,
                    document TEXT NOT NULL,
                    source_ids TEXT NOT NULL,
                    state TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    updated_at REAL NOT NULL
                )"""
            )

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def upsert(
        self,
        record_ref: str,
        dataset: str,
        marker: str,
        document: str,
        source_ids: list[str],
        state: str,
        error: str | None = None,
    ) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO outbox(record_ref, dataset, marker, document, source_ids, state, attempts, last_error, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                   ON CONFLICT(record_ref) DO UPDATE SET
                     dataset=excluded.dataset, marker=excluded.marker, document=excluded.document,
                     source_ids=excluded.source_ids, state=excluded.state,
                     attempts=outbox.attempts + 1, last_error=excluded.last_error,
                     updated_at=excluded.updated_at""",
                (record_ref, dataset, marker, document, json.dumps(source_ids), state, error, time.time()),
            )

    def set_state(self, record_ref: str, state: str, error: str | None = None) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE outbox SET state=?, last_error=?, updated_at=? WHERE record_ref=?",
                (state, error, time.time(), record_ref),
            )

    def get(self, record_ref: str) -> OutboxEntry | None:
        rows = self._select("WHERE record_ref=?", (record_ref,))
        return rows[0] if rows else None

    def pending(self) -> list[OutboxEntry]:
        return self._select("WHERE state != ? ORDER BY updated_at", (DONE,))

    def all(self) -> list[OutboxEntry]:
        return self._select("ORDER BY updated_at", ())

    def _select(self, where: str, args: tuple) -> list[OutboxEntry]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT record_ref, dataset, marker, document, source_ids, state, attempts, last_error "
                f"FROM outbox {where}",
                args,
            ).fetchall()
        return [
            OutboxEntry(r[0], r[1], r[2], r[3], json.loads(r[4]), r[5], r[6], r[7]) for r in rows
        ]
