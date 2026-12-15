import json

from starlette.testclient import TestClient

from apps.server.main import create_app


client = TestClient(create_app(store=None))


def test_health_explicitly_reports_synthetic_fixture_mode() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "mode": "synthetic_fixture",
        "synthetic": True,
        "schema_version": 1,
        "controller_attached": False,
        "memory_attached": False,
        "fixture_run_id": "fixture",
    }


def test_graph_returns_ordered_validated_events() -> None:
    response = client.get("/runs/fixture/graph")

    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == "fixture"
    assert body["synthetic"] is True
    assert [event["sequence"] for event in body["events"]] == list(
        range(1, len(body["events"]) + 1)
    )


def test_sse_replay_uses_typed_events_in_sequence_order() -> None:
    response = client.get("/runs/fixture/events")

    assert response.status_code == 200
    frames = [frame for frame in response.text.split("\n\n") if frame]
    events = [json.loads(frame.removeprefix("data: ")) for frame in frames]
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert all(event["synthetic"] is True for event in events)


def test_unknown_run_is_not_found() -> None:
    assert client.get("/runs/missing/graph").status_code == 404
    assert client.get("/runs/missing/events").status_code == 404


def test_fixture_graph_includes_synthetic_snapshot() -> None:
    body = client.get("/runs/fixture/graph").json()
    assert body["snapshot"]["synthetic"] is True
    assert body["snapshot"]["last_sequence"] == 20
    summary = client.get("/runs/fixture").json()
    assert summary["status"] == "completed" and summary["synthetic"] is True


def test_fixture_mode_rejects_mutations_without_controller() -> None:
    assert client.post("/runs", json={"objective": "x"}).status_code == 503
