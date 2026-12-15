"""Readiness gates for the hackathon's mandatory requirements.

Each gate reports pass / fail / skipped / pending with a reason. A gate never
reports pass without observing the real thing: skipped means the dependency or
explicit opt-in is missing, pending means another owner's hook does not exist yet.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES = [REPO_ROOT / "fixtures" / "architecture_contract.md", REPO_ROOT / "fixtures" / "historical_failure.md"]
SECRET_PATTERNS = {
    "anthropic_or_openai_key": re.compile(r"sk-(?:ant-)?[A-Za-z0-9_-]{24,}"),
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "github_token": re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


@dataclass
class Gate:
    name: str
    status: str  # pass | fail | skipped | pending
    detail: str


def gate_two_sources() -> Gate:
    missing = [p.name for p in SOURCES if not p.is_file()]
    if missing:
        return Gate("two_distinct_sources", "fail", f"missing: {missing}")
    digests = {hashlib.sha256(p.read_bytes()).hexdigest() for p in SOURCES}
    if len(digests) != len(SOURCES):
        return Gate("two_distinct_sources", "fail", "sources are identical")
    return Gate("two_distinct_sources", "pass", ", ".join(p.name for p in SOURCES))


def _fresh_recall_phase(*args: str, timeout: int = 600) -> tuple[subprocess.CompletedProcess[str], dict]:
    """Run one fresh-recall phase in its own process; returns (process, parsed JSON or {})."""

    proc = subprocess.run([sys.executable, "-m", "evals", "fresh-recall", *args], cwd=REPO_ROOT,
                          capture_output=True, text=True, timeout=timeout, check=False)
    start = proc.stdout.find("{")
    try:
        return proc, json.loads(proc.stdout[start:]) if start >= 0 else {}
    except json.JSONDecodeError:
        return proc, {}


def gate_cognee_fresh_process_recall() -> Gate:
    """Persist a verified discovery through the engine's CogneeMemory in one process, exit,
    then recall that exact discovery id from Cognee Cloud in a brand-new process."""

    name = "cognee_fresh_process_recall"
    if os.environ.get("EVALS_COGNEE_LIVE") != "1":
        return Gate(name, "skipped", "set EVALS_COGNEE_LIVE=1 with COGNEE_SERVICE_URL/COGNEE_API_KEY configured")
    learn, learned = _fresh_recall_phase("learn")
    if learn.returncode != 0 or learned.get("status") != "pass":
        return Gate(name, "fail", f"learn phase did not persist: {(learn.stdout + learn.stderr)[-300:]}")
    fresh, recalled = _fresh_recall_phase("fresh")
    ids = (recalled.get("recall") or {}).get("discovery_ids") or []
    if learned["discovery_id"] in ids:
        latency = recalled["recall"].get("latency_ms")
        return Gate(name, "pass", f"fresh process recalled {learned['discovery_id']} from Cognee in {latency} ms")
    return Gate(name, "fail", f"fresh process did not recall {learned['discovery_id']}: {str(recalled)[-300:]}")


def gate_memory_load_bearing() -> Gate:
    """Same fresh planner, memory on vs off: the first action must differ (evals/experiments/fresh_recall.py)."""

    name = "memory_load_bearing"
    if os.environ.get("EVALS_COGNEE_LIVE") != "1":
        return Gate(name, "skipped", "set EVALS_COGNEE_LIVE=1 with COGNEE_SERVICE_URL/COGNEE_API_KEY configured")

    def phase(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-m", "evals", "fresh-recall", *args], cwd=REPO_ROOT,
                              capture_output=True, text=True, timeout=600, check=False)

    learn = phase("learn")
    if learn.returncode != 0 or '"status": "skipped"' in learn.stdout:
        return Gate(name, "fail", f"learn phase did not persist: {(learn.stdout + learn.stderr)[-300:]}")
    on, off = phase("fresh"), phase("fresh", "--no-memory")
    if '"candidate_id": "perf-2"' in on.stdout and '"candidate_id": "perf-1"' in off.stdout:
        return Gate(name, "pass", "fresh process with Cognee avoided perf-1; without memory it chose perf-1")
    return Gate(name, "fail", f"first action unchanged by memory: on={on.stdout[-200:]} off={off.stdout[-200:]}")


def gate_entire_checkpoints() -> Gate:
    name = "entire_checkpoints"
    if shutil.which("entire") is None:
        return Gate(name, "skipped", "entire CLI not on PATH")
    proc = subprocess.run(
        ["entire", "checkpoint", "list"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False
    )
    if proc.returncode != 0:
        return Gate(name, "fail", proc.stderr.strip()[-300:])
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        return Gate(name, "fail", "no checkpoints listed")
    return Gate(name, "pass", f"{len(lines)} lines of checkpoint output (verify decision checkpoint is pushed)")


def gate_no_tracked_secrets() -> Gate:
    files = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True
    ).stdout.decode().split("\0")
    hits: list[str] = []
    for relative in filter(None, files):
        if re.fullmatch(r"(.*/)?\.env(\..*)?", relative) and not relative.endswith(".env.example"):
            hits.append(f"{relative}: tracked env file")
            continue
        path = REPO_ROOT / relative
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        text = path.read_text(errors="ignore")
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                hits.append(f"{relative}: {label}")
    return Gate("no_tracked_secrets", "fail" if hits else "pass", "; ".join(hits) or f"{len(files)} tracked files scanned")


def gate_fixture_events_synthetic() -> Gate:
    path = REPO_ROOT / "fixtures" / "events.jsonl"
    events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    unlabeled = [e.get("event_id") for e in events if e.get("synthetic") is not True]
    if unlabeled:
        return Gate("fixture_events_synthetic", "fail", f"unlabeled fixture events: {unlabeled[:5]}")
    return Gate("fixture_events_synthetic", "pass", f"{len(events)} fixture events all synthetic=true")


ALL_GATES = [
    gate_two_sources,
    gate_cognee_fresh_process_recall,
    gate_memory_load_bearing,
    gate_entire_checkpoints,
    gate_no_tracked_secrets,
    gate_fixture_events_synthetic,
]


def run_gates() -> list[dict[str, str]]:
    return [asdict(gate()) for gate in ALL_GATES]
