import pytest

from engine.memory import FakeMemory
from engine.ports import MemoryPort, MemoryQuery


@pytest.mark.asyncio
async def test_fake_recall_is_degraded_and_scoped(discovery, source):
    mem = FakeMemory()
    assert isinstance(mem, MemoryPort)
    assert (await mem.ingest_source(source)).status == "persisted"
    assert (await mem.persist_discovery(discovery, "t1", "p1")).status == "persisted"
    res = await mem.recall(MemoryQuery(text="is batch_write atomic?", tenant_id="t1", project_id="p1"))
    assert res.degraded is True
    assert res.items[0].discovery_id == "disc-1"
    other = await mem.recall(MemoryQuery(text="batch_write atomic", tenant_id="t2", project_id="p1"))
    assert other.items == [] and other.degraded is True


@pytest.mark.asyncio
async def test_fake_is_deterministic(discovery, source):
    a, b = FakeMemory(), FakeMemory()
    for m in (a, b):
        await m.ingest_source(source)
        await m.persist_discovery(discovery, "t1", "p1")
    q = MemoryQuery(text="increments kv store", tenant_id="t1", project_id="p1")
    assert (await a.recall(q)).model_dump() == (await b.recall(q)).model_dump()
