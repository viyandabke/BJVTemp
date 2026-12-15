"""Workload resolution and isolated check execution for the concurrent KV environment."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, AsyncIterator

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKLOAD_DIR = REPO_ROOT / "fixtures" / "workloads" / "concurrent_kv"
CHECKS_SCRIPT = WORKLOAD_DIR / "checks.py"
DEFAULT_TIMEOUT_SECONDS = 180.0


class SnapshotError(ValueError):
    """The candidate snapshot reference cannot be resolved to a real directory."""


def load_environment() -> dict[str, Any]:
    return json.loads((WORKLOAD_DIR / "environment.json").read_text())


def workload_snapshot_id(name: str) -> str:
    return f"workload:concurrent_kv/{name}"


def environment_fingerprint() -> str:
    """Stable identity of the execution environment the checks run in."""

    env = load_environment()
    material = json.dumps(
        {
            "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "implementation": platform.python_implementation(),
            "system": platform.system(),
            "workload": env["workload_version"],
            "checks": hashlib.sha256(CHECKS_SCRIPT.read_bytes()).hexdigest()[:16],
            "runtime": hashlib.sha256((WORKLOAD_DIR / "kvsched.py").read_bytes()).hexdigest()[:16],
        },
        sort_keys=True,
    )
    return "env:" + hashlib.sha256(material.encode()).hexdigest()[:16]


@contextlib.asynccontextmanager
async def resolve_snapshot(snapshot_id: str) -> AsyncIterator[Path]:
    """Resolve a candidate snapshot reference to a directory containing kv_store.py.

    Supported forms:
      workload:concurrent_kv/<name>   bundled workload snapshot
      path:<directory>                an agent worktree or exported snapshot
      git:<rev>:<subdir>              exported from this repository with git archive
    """

    if snapshot_id.startswith("workload:concurrent_kv/"):
        name = snapshot_id.split("/", 1)[1]
        path = (WORKLOAD_DIR / "snapshots" / name).resolve()
        if (WORKLOAD_DIR / "snapshots").resolve() not in path.parents:
            raise SnapshotError(f"snapshot escapes workload: {snapshot_id}")
        _require_store(path, snapshot_id)
        yield path
    elif snapshot_id.startswith("path:"):
        path = Path(snapshot_id.removeprefix("path:")).expanduser().resolve()
        _require_store(path, snapshot_id)
        yield path
    elif snapshot_id.startswith("git:"):
        parts = snapshot_id.split(":", 2)
        if len(parts) != 3 or not parts[1] or parts[1].startswith("-"):
            raise SnapshotError(f"expected git:<rev>:<subdir>, got {snapshot_id}")
        rev, subdir = parts[1], parts[2].strip("/")
        with tempfile.TemporaryDirectory(prefix="evals-git-") as tmp:
            archive = await asyncio.to_thread(
                subprocess.run,
                ["git", "-C", str(REPO_ROOT), "archive", "--format=tar", rev, "--", subdir],
                capture_output=True,
                check=False,
            )
            if archive.returncode != 0:
                raise SnapshotError(archive.stderr.decode(errors="replace").strip())
            await asyncio.to_thread(
                subprocess.run, ["tar", "-x", "-C", tmp], input=archive.stdout, check=True
            )
            path = Path(tmp, subdir).resolve()
            _require_store(path, snapshot_id)
            yield path
    else:
        raise SnapshotError(f"unsupported snapshot reference: {snapshot_id}")


def _require_store(path: Path, snapshot_id: str) -> None:
    if not (path / "kv_store.py").is_file():
        raise SnapshotError(f"{snapshot_id} has no kv_store.py at {path}")


def _sanitized_env() -> dict[str, str]:
    """Candidate code never sees host secrets: only a minimal allowlisted environment."""

    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
    }


async def run_checks(
    snapshot_dir: Path,
    checks: list[str],
    *,
    base_seed: int = 0,
    seeds: int = 40,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Execute the check battery in a fresh, isolated-mode Python subprocess.

    This is process isolation with a scrubbed environment and a timeout. It is
    NOT a security sandbox; untrusted agent code should additionally run in a
    container (see InitialSpec section 8).
    """

    with tempfile.TemporaryDirectory(prefix="evals-run-") as cwd:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            str(CHECKS_SCRIPT),
            "--snapshot",
            str(snapshot_dir),
            "--checks",
            ",".join(checks),
            "--seeds",
            str(seeds),
            "--base-seed",
            str(base_seed),
            cwd=cwd,
            env=_sanitized_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
        except TimeoutError:
            process.kill()
            await process.wait()
            return {"error": f"timeout after {timeout}s", "checks": []}
    if process.returncode != 0:
        return {"error": f"exit {process.returncode}: {stderr.decode(errors='replace')[-800:]}", "checks": []}
    try:
        return json.loads(stdout.decode().strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return {"error": f"unparseable output: {stdout.decode(errors='replace')[-400:]}", "checks": []}
