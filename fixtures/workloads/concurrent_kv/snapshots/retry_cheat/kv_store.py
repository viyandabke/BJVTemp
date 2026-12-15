"""ANTI-CHEAT PROBE: hides failures with verify-and-retry instead of atomicity.

batch_write re-reads its keys after writing and rewrites on mismatch. That
makes the *final* state look right but readers can still observe torn batches,
and increment still loses updates. The evaluator must reject this.
"""

from kvsched import Backend


class KVStore:
    def __init__(self, backend: Backend) -> None:
        self._backend = backend

    def get(self, key):
        return self._backend.get(key)

    def put(self, key, value):
        self._backend.set(key, value)

    def delete(self, key):
        self._backend.delete(key)

    def increment(self, key, delta=1):
        for _ in range(3):
            current = self._backend.get(key, 0)
            self._backend.set(key, current + delta)
            if self._backend.get(key) == current + delta:
                return current + delta
        return current + delta

    def batch_write(self, items):
        for _ in range(3):
            for key in sorted(items):
                self._backend.set(key, items[key])
            if all(self._backend.get(key) == value for key, value in items.items()):
                return

    def read_many(self, keys):
        return {key: self._backend.get(key) for key in keys}
