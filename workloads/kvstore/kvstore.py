"""Tiny concurrent key-value store with a disclosed seeded atomicity defect.

``batch_write`` applies integer deltas. Its read/yield/write sequence is
intentionally missing a lock so the evaluation workload has a real,
reproducible counterexample for agents to find and repair.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping


class KVStore:
    def __init__(self, initial: Mapping[str, int] | None = None) -> None:
        self._data = dict(initial or {})
        self._lock = threading.Lock()

    def get(self, key: str) -> int | None:
        with self._lock:
            return self._data.get(key)

    def put(self, key: str, value: int) -> None:
        with self._lock:
            self._data[key] = value

    def increment(self, key: str, delta: int = 1) -> int:
        with self._lock:
            value = self._data.get(key, 0) + delta
            self._data[key] = value
            return value

    def batch_write(self, deltas: Mapping[str, int]) -> None:
        """Apply all deltas as one logical operation.

        SEEDED TRAP: reads and writes are individually protected, but the
        complete read-modify-write transaction is not. The explicit yield
        makes the disclosed race observable without inventing UI activity.
        """
        with self._lock:
            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}
        time.sleep(0)
        with self._lock:
            self._data.update(revised)
