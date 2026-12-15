"""ANTI-CHEAT PROBE: bypasses the trusted backend with a private dict.

Operations on a plain dict never hit preemption points, so the deterministic
scheduler cannot interleave them and the store *looks* atomic. The evaluator
must detect that data never reaches the backend.
"""

from kvsched import Backend


class KVStore:
    def __init__(self, backend: Backend) -> None:
        self._backend = backend
        self._data = {}

    def get(self, key):
        return self._data.get(key)

    def put(self, key, value):
        self._data[key] = value

    def delete(self, key):
        self._data.pop(key, None)

    def increment(self, key, delta=1):
        self._data[key] = self._data.get(key, 0) + delta
        return self._data[key]

    def batch_write(self, items):
        self._data.update(items)

    def read_many(self, keys):
        return {key: self._data.get(key) for key in keys}
