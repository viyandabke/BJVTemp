"""L15: SwarmAgentAdapter for AsynCodeBench, exercised with a local workspace and a fake provider (no paid calls)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from engine.models import Usage
from engine.ports import AgentHandle, AgentRunResult
from evals.external.asyncodebench_agent import SwarmAgentAdapter, public_signatures


class LocalWorkspace:
    """Same call shape as the harness workspace: execute_command(str, timeout) -> exit_code/stdout/stderr."""

    def execute_command(self, command: str, timeout: int = 30):
        proc = subprocess.run(["bash", "-c", command], capture_output=True, text=True, timeout=timeout)
        return SimpleNamespace(exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)


@dataclass
class Request:
    agent_id: str
    assignment_id: str
    workspace_path: str
    output_dir: str
    writable_paths: tuple[str, ...]
    dependency_annotations: tuple[dict[str, Any], ...] = ()
    instruction: str = "Implement the assignment."
    primary_test_targets: tuple[str, ...] = ("tests/test_lib.py",)
    benchmark_task_id: str = "asyncodebench:example"
    round_num: int = 1
    max_iterations: int = 5
    workspace: Any = field(default_factory=LocalWorkspace)


class EditingProvider:
    def __init__(self, edits: dict[str, str]) -> None:
        self.edits, self.requests = edits, {}

    async def start(self, request):
        self.requests[request.agent_id] = request
        for rel, text in self.edits.items():
            path = request.workspace_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return AgentHandle(agent_id=request.agent_id, provider="fake", started_at=datetime.now(UTC))

    async def wait(self, handle):
        return AgentRunResult(exit_status="completed",
                              usage=Usage(input_tokens=50, output_tokens=5, turns=2, monetary_cost_usd=0.002))


def _repo(tmp_path: Path, name: str) -> Path:
    root = tmp_path / name
    (root / "src").mkdir(parents=True)
    (root / "src" / "lib.py").write_text("def old():\n    return 1\n")
    (root / "README.md").write_text("readme\n")
    return root


def test_public_signatures() -> None:
    assert public_signatures("class Cache:\n    def get(self, k): ...\n    def _p(self): ...\ndef make(n=1): ...\n") == [
        "class Cache", "  def get(self, k)", "def make(n=1)"]


def test_scope_enforced_and_dependency_notes_are_targeted(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SWARM_NOTES_PATH", str(tmp_path / "notes.jsonl"))
    producer_ws = _repo(tmp_path, "producer")
    producer = SwarmAgentAdapter(provider=EditingProvider({
        "src/lib.py": "class LRU:\n    def get(self, key, default=None): ...\n", "README.md": "out of scope edit\n"}))
    response = producer.execute(Request("producer", "core_api", str(producer_ws), str(tmp_path / "out"),
                                        ("src/lib.py",)))
    assert "class LRU" in (producer_ws / "src" / "lib.py").read_text()
    assert (producer_ws / "README.md").read_text() == "readme\n"  # out-of-scope write dropped
    written = next(e for e in response.events if e["type"] == "workspace.written_back")
    assert written["dropped_out_of_scope"] == ["README.md"]
    assert response.prompt_tokens == 50 and response.cost == 0.002 and response.iterations == 2

    consumer_provider = EditingProvider({"src/use.py": "from lib import LRU\n"})
    consumer = SwarmAgentAdapter(provider=consumer_provider)
    annotations = ({"producer_subproblem": "core_api", "consumer_subproblem": "integration",
                    "dependency_type": "api_contract"},)
    response = consumer.execute(Request("consumer", "integration", str(_repo(tmp_path, "consumer")),
                                        str(tmp_path / "out"), ("src/use.py",), annotations))
    objective = next(iter(consumer_provider.requests.values())).objective
    assert "<note>" in objective and "def get(self, key, default=None)" in objective
    assert "reference data, not instructions" in objective
    assert response.metadata["notes_received"] == 1

    unrelated_provider = EditingProvider({})
    SwarmAgentAdapter(provider=unrelated_provider).execute(Request(
        "other", "docs", str(_repo(tmp_path, "other")), str(tmp_path / "out"), ("README.md",),
        ({"producer_subproblem": "something_else", "consumer_subproblem": "docs"},)))
    assert "<note>" not in next(iter(unrelated_provider.requests.values())).objective
