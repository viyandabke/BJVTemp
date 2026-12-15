"""Reference fix: one store-wide lock serializes multi-key operations."""

from kvsched import Backend, Lock


class KVStore:
    def __init__(self, backend: Backend) -> None:
        self._backend = backend
        self._lock = Lock()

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
