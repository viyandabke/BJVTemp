"""Content-addressed evidence artifacts written outside agent-generated prose."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]


def artifact_root() -> Path:
    root = Path(os.environ.get("EVALS_ARTIFACT_DIR", REPO_ROOT / "artifacts" / "evals"))
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def write_artifact(kind: str, payload: dict[str, Any]) -> tuple[str, str]:
    """Persist JSON evidence; returns (source_ref, checksum)."""

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    relative = Path(kind) / f"{stamp}-{uuid.uuid4().hex[:10]}.json"
    path = artifact_root() / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, sort_keys=True, indent=2, default=str).encode()
    path.write_bytes(data)
    return f"artifact:{relative.as_posix()}", sha256_bytes(data)


def resolve_artifact(source_ref: str) -> Path | None:
    """Map an artifact ref to a path inside the artifact root (rejects traversal)."""

    if not source_ref.startswith("artifact:"):
        return None
    root = artifact_root()
    path = (root / source_ref.removeprefix("artifact:")).resolve()
    if root not in path.parents or not path.is_file():
        return None
    return path


def load_verified_artifact(source_ref: str, checksum: str | None) -> dict[str, Any] | None:
    """Return artifact JSON only if it exists and its checksum matches."""

    path = resolve_artifact(source_ref)
    if path is None or not checksum:
        return None
    data = path.read_bytes()
    if sha256_bytes(data) != checksum:
        return None
    return json.loads(data)
