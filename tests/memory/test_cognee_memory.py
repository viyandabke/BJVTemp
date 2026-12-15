import os

import pytest

from engine.memory import CogneeMemory, MemoryConfigError
from engine.memory.records import discovery_to_document, source_to_document
from engine.ports import MemoryFeedback, MemoryPort, MemoryQuery

SECRET = "sk-test-SECRET-value"


class MockClient:
    def __init__(self, remember_status="running", fail_remember=0, recall_results=None, fail_recall=False):
        self.remember_status = remember_status
        self.fail_remember = fail_remember
        self.recall_results = recall_results or []
        self.fail_recall = fail_recall
        self.remembered: list[tuple[str, str]] = []
        self.recall_calls: list[dict] = []
        self.indexed = False

    async def remember(self, data, dataset_name="main_dataset", **kw):
        if self.fail_remember:
            self.fail_remember -= 1
            raise RuntimeError(f"Remote remember failed (503): key={SECRET}")
        self.remembered.append((dataset_name, data))
        return {"status": self.remember_status, "dataset_name": dataset_name}

    async def recall(self, query_text, query_type=None, **kw):
        self.recall_calls.append({"q": query_text, "type": query_type, **kw})
        if self.fail_recall:
            raise RuntimeError("Remote recall failed (500): boom")
        if self.indexed:
            return [{"text": d, "dataset_name": ds, "score": 0.5} for ds, d in self.remembered]
        return self.recall_results

    async def close(self):
        pass


def make(tmp_path, client):
    return CogneeMemory("https://example.invalid", SECRET, tmp_path / "outbox.sqlite", client=client)


def test_implements_port(tmp_path):
    assert isinstance(make(tmp_path, MockClient()), MemoryPort)


def test_requires_credentials(tmp_path):
    with pytest.raises(MemoryConfigError):
        CogneeMemory("", "k", tmp_path / "o.sqlite", client=MockClient())


def test_from_env_missing_url_does_not_leak(tmp_path, monkeypatch):
    monkeypatch.delenv("COGNEE_SERVICE_URL", raising=False)
    monkeypatch.delenv("COGNEE_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text(f"COGNEE_API_KEY={SECRET}\n")
    with pytest.raises(MemoryConfigError) as ei:
        CogneeMemory.from_env(env_file=env, outbox_path=tmp_path / "o.sqlite", client=MockClient())
    assert "COGNEE_SERVICE_URL" in str(ei.value) and SECRET not in str(ei.value)


def test_from_env_reads_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("COGNEE_SERVICE_URL", raising=False)
    monkeypatch.delenv("COGNEE_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text(f'COGNEE_SERVICE_URL="https://x.invalid"\nexport COGNEE_API_KEY={SECRET}\n')
    mem = CogneeMemory.from_env(env_file=env, outbox_path=tmp_path / "o.sqlite", client=MockClient())
    assert mem.service_url == "https://x.invalid"


@pytest.mark.asyncio
async def test_running_write_is_queued_then_flush_confirms_index(tmp_path, discovery, source):
    client = MockClient(remember_status="running")
    mem = make(tmp_path, client)
    r = await mem.ingest_source(source)
    assert r.status == "queued" and r.dataset == "swarm_t1_p1" and r.source_ids == ["src-arch"]
    assert client.remembered == [("swarm_t1_p1", source_to_document(source))]
    d = await mem.persist_discovery(discovery, "t1", "p1")
    assert d.status == "queued" and d.record_ref == "discovery:disc-1"
    assert client.remembered[1][1] == discovery_to_document(discovery, "t1", "p1")
    assert await mem.flush() == {"pending_index": 2}
    client.indexed = True
    assert await mem.flush() == {"done": 2}


@pytest.mark.asyncio
async def test_completed_write_is_persisted(tmp_path, source):
    mem = make(tmp_path, MockClient(remember_status="completed"))
    assert (await mem.ingest_source(source)).status == "persisted"


@pytest.mark.asyncio
async def test_failed_write_explicit_receipt_redacted_and_retried(tmp_path, discovery):
    client = MockClient(remember_status="completed", fail_remember=1)
    mem = make(tmp_path, client)
    r = await mem.persist_discovery(discovery, "t1", "p1")
    assert r.status == "failed" and "503" in r.error and SECRET not in r.error
    entry = mem.outbox.get("discovery:disc-1")
    assert entry.state == "pending_write" and "disc-1" in entry.document
    # durable: a fresh instance over the same outbox retries it
    mem2 = make(tmp_path, client)
    assert await mem2.flush() == {"done": 1}
    assert len(client.remembered) == 1


@pytest.mark.asyncio
async def test_server_failed_status_is_failure(tmp_path, source):
    mem = make(tmp_path, MockClient(remember_status="errored"))
    r = await mem.ingest_source(source)
    assert r.status == "failed" and "errored" in r.error


@pytest.mark.asyncio
async def test_recall_maps_ids_and_filters_foreign_datasets(tmp_path, discovery, source):
    results = [
        {"text": discovery_to_document(discovery, "t1", "p1"), "dataset_name": "swarm_t1_p1", "score": 0.9,
         "metadata": {"chunk_id": "c1"}},
        {"text": source_to_document(source), "dataset_name": "swarm_t1_p1", "score": 0.5},
        {"text": "discovery_id: leaked", "dataset_name": "swarm_other_p1", "score": 0.99},
    ]
    client = MockClient(recall_results=results)
    mem = make(tmp_path, client)
    res = await mem.recall(MemoryQuery(text="is batch_write atomic?", tenant_id="t1", project_id="p1", top_k=3))
    assert res.degraded is False and res.error is None
    assert [(i.discovery_id, i.source_id) for i in res.items] == [("disc-1", None), (None, "src-arch")]
    assert res.items[0].record_ref == "cognee:swarm_t1_p1:c1"
    assert client.recall_calls[0]["datasets"] == ["swarm_t1_p1"]
    assert client.recall_calls[0]["type"] == "CHUNKS"


@pytest.mark.asyncio
async def test_recall_failure_is_degraded(tmp_path):
    mem = make(tmp_path, MockClient(fail_recall=True))
    res = await mem.recall(MemoryQuery(text="x", tenant_id="t1", project_id="p1"))
    assert res.degraded is True and res.items == [] and "boom" in res.error


@pytest.mark.asyncio
async def test_record_feedback(tmp_path):
    client = MockClient(remember_status="completed")
    mem = make(tmp_path, client)
    r = await mem.record_feedback(MemoryFeedback(discovery_id="disc-1", verdict="retract", note="flaky",
                                                 tenant_id="t1", project_id="p1"))
    assert r.status == "persisted"
    assert "verdict: retract" in client.remembered[0][1]


@pytest.mark.skipif(os.environ.get("RUN_LIVE_COGNEE") != "1", reason="set RUN_LIVE_COGNEE=1 for live Cognee Cloud")
@pytest.mark.asyncio
async def test_live_roundtrip(tmp_path, source):
    mem = CogneeMemory.from_env(outbox_path=tmp_path / "o.sqlite")
    try:
        r = await mem.ingest_source(source.model_copy(update={"project_id": "live-test"}))
        assert r.status in ("queued", "persisted")
        counts = await mem.wait_indexed(timeout_s=240)
        assert counts == {"done": 1}
        res = await mem.recall(MemoryQuery(text="must preserve increments", tenant_id="t1", project_id="live-test"))
        assert not res.degraded and any(i.source_id == "src-arch" for i in res.items)
    finally:
        await mem.close()
