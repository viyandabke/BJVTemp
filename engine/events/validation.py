from __future__ import annotations

import json
from pathlib import Path

from pydantic import TypeAdapter

from engine.models import RuntimeEvent

EVENT_ADAPTER = TypeAdapter(RuntimeEvent)


class FixtureValidationError(ValueError):
    pass


def load_event_fixture(path: Path) -> list[RuntimeEvent]:
    events: list[RuntimeEvent] = []
    event_ids: set[str] = set()
    last_sequence_by_run: dict[str, int] = {}

    for line_number, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as error:
            raise FixtureValidationError(f"line {line_number}: invalid JSON") from error

        if not isinstance(raw, dict):
            raise FixtureValidationError(f"line {line_number}: event must be a JSON object")

        if raw.get("synthetic") is not True:
            raise FixtureValidationError(
                f"line {line_number}: fixture events require explicit synthetic: true"
            )

        event = EVENT_ADAPTER.validate_python(raw)
        if event.event_id in event_ids:
            raise FixtureValidationError(f"line {line_number}: duplicate event_id {event.event_id}")

        previous_sequence = last_sequence_by_run.get(event.run_id)
        if previous_sequence is not None and event.sequence <= previous_sequence:
            raise FixtureValidationError(
                f"line {line_number}: per-run sequence must be strictly increasing"
            )

        event_ids.add(event.event_id)
        last_sequence_by_run[event.run_id] = event.sequence
        events.append(event)

    return events
