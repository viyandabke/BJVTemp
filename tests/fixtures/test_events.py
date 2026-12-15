import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from engine.events import FixtureValidationError, load_event_fixture


def candidate_event(*, event_id: str = "event-1", sequence: int = 1) -> dict:
    return {
        "event_id": event_id,
        "schema_version": 1,
        "sequence": sequence,
        "timestamp": datetime.now(UTC).isoformat(),
        "tenant_id": "fixture-tenant",
        "project_id": "fixture-project",
        "run_id": "fixture",
        "actor": {"kind": "system", "id": "fixture-scheduler"},
        "synthetic": True,
        "type": "candidate.created",
        "payload": {
            "candidate_id": f"candidate-{sequence}",
            "team_id": "team-infra",
            "parent_ids": [],
            "snapshot_id": f"fixture:{sequence}",
            "status": "queued",
        },
    }


def write_events(path: Path, events: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(event) for event in events) + "\n")


def test_load_event_fixture_returns_typed_ordered_events(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    write_events(path, [candidate_event(sequence=1), candidate_event(event_id="event-2", sequence=2)])

    events = load_event_fixture(path)

    assert [event.sequence for event in events] == [1, 2]
    assert all(event.synthetic is True for event in events)


def test_fixture_rejects_unknown_event_type(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    event = candidate_event()
    event["type"] = "unknown.event"
    write_events(path, [event])

    with pytest.raises(ValidationError):
        load_event_fixture(path)


def test_fixture_rejects_duplicate_event_ids(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    write_events(path, [candidate_event(sequence=1), candidate_event(sequence=2)])

    with pytest.raises(FixtureValidationError, match="duplicate event_id"):
        load_event_fixture(path)


def test_fixture_rejects_non_monotonic_run_sequence(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    write_events(path, [candidate_event(sequence=2), candidate_event(event_id="event-2", sequence=1)])

    with pytest.raises(FixtureValidationError, match="strictly increasing"):
        load_event_fixture(path)


def test_fixture_requires_explicit_synthetic_true(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    event = candidate_event()
    del event["synthetic"]
    write_events(path, [event])

    with pytest.raises(FixtureValidationError, match="synthetic: true"):
        load_event_fixture(path)


def test_fixture_rejects_invalid_typed_payload(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    event = candidate_event()
    del event["payload"]["candidate_id"]
    write_events(path, [event])

    with pytest.raises(ValidationError):
        load_event_fixture(path)


def test_fixture_rejects_non_object_json(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text("[]\n")

    with pytest.raises(FixtureValidationError, match="JSON object"):
        load_event_fixture(path)
