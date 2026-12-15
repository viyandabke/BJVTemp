from starlette.testclient import TestClient

from apps.server.main import create_app
from engine.memory.fake import FakeMemory


def test_feedback_is_written_and_recalled():
    memory = FakeMemory()
    client = TestClient(create_app(memory=memory))
    assert client.get("/health").json()["memory_attached"] is True

    body = {
        "discovery_id": "disc-1",
        "verdict": "correct",
        "note": "The fsync contract only applies to the WAL path, not snapshots.",
        "tenant_id": "local-tenant",
        "project_id": "local-project",
    }
    receipt = client.post("/memory/feedback", json=body)
    assert receipt.status_code == 200
    assert receipt.json()["status"] == "persisted"

    items = client.get("/memory/recall", params={"q": "fsync contract WAL"}).json()["items"]
    assert any("verdict=correct" in i["text"] and "disc-1" in i["text"] for i in items)


def test_feedback_rejects_unknown_verdict():
    client = TestClient(create_app(memory=FakeMemory()))
    r = client.post("/memory/feedback", json={
        "discovery_id": "d", "verdict": "maybe", "tenant_id": "t", "project_id": "p",
    })
    assert r.status_code == 422


def test_memory_routes_need_a_backend():
    client = TestClient(create_app())
    assert client.get("/memory/recall", params={"q": "x"}).status_code == 503
