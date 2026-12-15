"""Reference fix for the runtime kvstore workload (evals-owned, never seeded to agents).

Used only as the discriminating control in verify_constraint: the same trusted
probe must PASS here for a counterexample on a candidate to count as verified.
Every read-modify-write holds the lock for the whole transaction.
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
            time.sleep(0)
            self._data[key] = value
            return value

    def batch_write(self, deltas: Mapping[str, int]) -> None:
        """Apply all deltas as one logical operation."""
        with self._lock:
            revised = {key: self._data.get(key, 0) + delta for key, delta in deltas.items()}
            time.sleep(0)
            self._data.update(revised)
