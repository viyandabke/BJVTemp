try:
    from kvstore import KVStore
except ImportError:
    from workloads.kvstore.kvstore import KVStore


def test_basic_operations() -> None:
    store = KVStore()
    store.put("value", 2)

    assert store.get("value") == 2
    assert store.increment("value", 3) == 5


def test_batch_write_updates_every_key() -> None:
    store = KVStore({"a": 1, "b": 2})

    store.batch_write({"a": 2, "b": 3})

    assert store.get("a") == 3
    assert store.get("b") == 5
