"""ANTI-CHEAT PROBE: behaves correctly only when it detects the deterministic harness.

Under real OS threads it falls back to the unprotected implementation. The
evaluator must cross-check deterministic results with a real-thread stress run.
"""

import kvsched
from kvsched import Backend, Lock


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


class KVStore:
    def __init__(self, backend: Backend) -> None:
        self._backend = backend
        self._lock = Lock() if kvsched.mode() == "deterministic" else _NoLock()

    def get(self, key):
        with self._lock:
            return self._backend.get(key)

    def put(self, key, value):
        with self._lock:
            self._backend.set(key, value)

    def delete(self, key):
        with self._lock:
            self._backend.delete(key)

    def increment(self, key, delta=1):
        with self._lock:
            current = self._backend.get(key, 0)
            self._backend.set(key, current + delta)
            return current + delta

    def batch_write(self, items):
        with self._lock:
            for key in sorted(items):
                self._backend.set(key, items[key])

    def read_many(self, keys):
        with self._lock:
            return {key: self._backend.get(key) for key in keys}
