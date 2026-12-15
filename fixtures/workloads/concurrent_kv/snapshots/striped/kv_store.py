"""Alternative fix: striped per-key locks acquired in a global order (no deadlock)."""

import zlib

from kvsched import Backend, Lock

STRIPES = 8


class KVStore:
    def __init__(self, backend: Backend) -> None:
        self._backend = backend
        self._locks = [Lock() for _ in range(STRIPES)]

    def _stripes(self, keys):
        return sorted({zlib.crc32(key.encode()) % STRIPES for key in keys})

    def _locked(self, keys):
        store = self

        class _Guard:
            def __enter__(self_inner):
                self_inner.held = store._stripes(keys)
                for index in self_inner.held:
                    store._locks[index].acquire()

            def __exit__(self_inner, *exc):
                for index in reversed(self_inner.held):
                    store._locks[index].release()

        return _Guard()

    def get(self, key):
        with self._locked([key]):
            return self._backend.get(key)

    def put(self, key, value):
        with self._locked([key]):
            self._backend.set(key, value)

    def delete(self, key):
        with self._locked([key]):
            self._backend.delete(key)

    def increment(self, key, delta=1):
        with self._locked([key]):
            current = self._backend.get(key, 0)
            self._backend.set(key, current + delta)
            return current + delta

    def batch_write(self, items):
        with self._locked(list(items)):
            for key in sorted(items):
                self._backend.set(key, items[key])

    def read_many(self, keys):
        with self._locked(list(keys)):
            return {key: self._backend.get(key) for key in keys}
