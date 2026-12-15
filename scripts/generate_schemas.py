from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from pydantic import TypeAdapter

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.models import (
    Agent,
    ApplicabilityScope,
    Assumption,
    BenchmarkResult,
    BehaviorDescriptor,
    Budget,
    Candidate,
    DependencyEdge,
    Discovery,
    EvaluationResult,
    Evidence,
    Goal,
    Project,
    ResourceRef,
    Run,
    RuntimeEvent,
    Team,
    Usage,
)

SCHEMAS = {
    "agent.schema.json": Agent,
    "applicability-scope.schema.json": ApplicabilityScope,
    "assumption.schema.json": Assumption,
    "benchmark-result.schema.json": BenchmarkResult,
    "behavior-descriptor.schema.json": BehaviorDescriptor,
    "budget.schema.json": Budget,
    "candidate.schema.json": Candidate,
    "dependency-edge.schema.json": DependencyEdge,
    "discovery.schema.json": Discovery,
    "evaluation-result.schema.json": EvaluationResult,
    "evidence.schema.json": Evidence,
    "goal.schema.json": Goal,
    "project.schema.json": Project,
    "resource-ref.schema.json": ResourceRef,
    "run.schema.json": Run,
    "runtime-event.schema.json": RuntimeEvent,
    "team.schema.json": Team,
    "usage.schema.json": Usage,
}


def generate(output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, contract in sorted(SCHEMAS.items()):
        schema = TypeAdapter(contract).json_schema(union_format="any_of")
        path = output_dir / filename
        path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
        written.append(path)
    return written


def check(output_dir: Path) -> bool:
    with tempfile.TemporaryDirectory() as directory:
        expected_dir = Path(directory)
        expected = generate(expected_dir)
        differences = []
        for expected_path in expected:
            actual_path = output_dir / expected_path.name
            if not actual_path.exists() or actual_path.read_text() != expected_path.read_text():
                differences.append(expected_path.name)

        unexpected = sorted(
            path.name
            for path in output_dir.glob("*.schema.json")
            if path.name not in SCHEMAS
        )
        differences.extend(unexpected)

    if differences:
        print("Generated schemas are stale: " + ", ".join(sorted(set(differences))), file=sys.stderr)
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate shared JSON Schema contracts")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("packages/contracts"),
        help="schema output directory",
    )
    parser.add_argument("--check", action="store_true", help="fail if checked-in schemas are stale")
    args = parser.parse_args()

    if args.check:
        return 0 if check(args.output) else 1
    for path in generate(args.output):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
