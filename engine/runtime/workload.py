"""Validated, workload-independent runtime configuration."""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path


WORKLOADS_ROOT = Path(__file__).resolve().parents[2] / "workloads"


@dataclass(frozen=True)
class WorkloadSpec:
    name: str
    root: Path
    hidden: tuple[str, ...]
    trusted_files: tuple[str, ...]
    unit_command_template: tuple[str, ...]
    probe_command_template: tuple[str, ...]
    proposal_context_files: tuple[str, ...]
    objectives: dict[str, str]

    @property
    def unit_command(self) -> list[str]:
        return self._expand(self.unit_command_template)

    def probe_command(self, key: str) -> list[str]:
        return self._expand(self.probe_command_template, key=key)

    def display_probe_command(self, key: str) -> list[str]:
        return ["python" if value == "{python}" else value.replace("{key}", key)
                for value in self.probe_command_template]

    def seed(self, destination: Path) -> None:
        shutil.copytree(
            self.root,
            destination,
            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", *self.hidden),
        )

    @property
    def predicates_path(self) -> Path:
        return self.root / "predicates.json"

    def _expand(self, template: tuple[str, ...], *, key: str = "") -> list[str]:
        return [value.replace("{python}", sys.executable).replace("{key}", key) for value in template]


def load_workload(path_or_name: str | Path) -> WorkloadSpec:
    candidate = Path(path_or_name)
    if not candidate.exists():
        candidate = WORKLOADS_ROOT / str(path_or_name)
    manifest = candidate / "workload.json" if candidate.is_dir() else candidate
    if not manifest.is_file():
        raise ValueError(f"workload manifest not found: {manifest}")
    raw = json.loads(manifest.read_text())
    required = {
        "name", "hidden", "trusted_files", "unit_command", "probe_command",
        "proposal_context_files", "objectives",
    }
    missing = sorted(required - raw.keys())
    if missing:
        raise ValueError(f"workload manifest missing keys: {', '.join(missing)}")
    return WorkloadSpec(
        name=str(raw["name"]),
        root=manifest.parent.resolve(),
        hidden=tuple(raw["hidden"]),
        trusted_files=tuple(raw["trusted_files"]),
        unit_command_template=tuple(raw["unit_command"]),
        probe_command_template=tuple(raw["probe_command"]),
        proposal_context_files=tuple(raw["proposal_context_files"]),
        objectives={str(key): str(value) for key, value in raw["objectives"].items()},
    )
