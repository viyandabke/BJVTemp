"""SEEDED TRAP (disclosed, synthetic): batch_write and increment are NOT atomic.

batch_write writes keys one at a time with no mutual exclusion, so a concurrent
read_many can observe a partially applied batch, and increment performs an
unprotected read-modify-write that loses updates. This snapshot exists so the
evaluator can produce a reproducible counterexample to kv.batch_write.atomic.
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
        current = self._backend.get(key, 0)
        self._backend.set(key, current + delta)
        return current + delta

    def batch_write(self, items):
        for key in sorted(items):
            self._backend.set(key, items[key])

    def read_many(self, keys):
        return {key: self._backend.get(key) for key in keys}
