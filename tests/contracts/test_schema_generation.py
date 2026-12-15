import json
from pathlib import Path

from scripts.generate_schemas import generate


def test_generate_writes_deterministic_contract_files(tmp_path: Path) -> None:
    first = generate(tmp_path)
    first_contents = {path.name: path.read_text() for path in first}
    second = generate(tmp_path)

    assert [path.name for path in first] == [
        "benchmark-result.schema.json",
        "candidate.schema.json",
        "discovery.schema.json",
        "evaluation-result.schema.json",
        "runtime-event.schema.json",
    ]
    assert first_contents == {path.name: path.read_text() for path in second}


def test_runtime_event_schema_preserves_discriminator(tmp_path: Path) -> None:
    generate(tmp_path)
    schema = json.loads((tmp_path / "runtime-event.schema.json").read_text())

    assert schema["discriminator"]["propertyName"] == "type"
    assert len(schema["oneOf"]) >= 10


def test_generated_models_forbid_extra_properties(tmp_path: Path) -> None:
    generate(tmp_path)
    schema = json.loads((tmp_path / "candidate.schema.json").read_text())

    assert schema["additionalProperties"] is False
