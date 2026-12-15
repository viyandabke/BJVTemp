"""Opt-in live smoke test against the installed `claude` CLI.

Run with: RUN_LIVE_CLAUDE=1 python -m pytest -q tests/agents/test_claude_live.py -s
Uses the host user's existing Claude Code login (no API key is passed).
"""

import os
import shutil

import pytest

from engine.agents.claude_code import ClaudeCodeProvider, build_argv
from engine.models import Budget
from engine.ports import AgentProvider, AgentRunRequest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_CLAUDE") != "1" or shutil.which("claude") is None,
    reason="live Claude smoke test is opt-in: set RUN_LIVE_CLAUDE=1 (requires installed, logged-in `claude`)",
)


@pytest.mark.asyncio
async def test_live_claude_creates_file_and_result(tmp_path):
    req = AgentRunRequest(
        agent_id="live-smoke", run_id="r-live", team_id="t-live", candidate_id="c-live",
        objective="Create a file named hello.txt containing exactly the text: hello. Do not run tests; there are none.",
        workspace_path=tmp_path,
        model="claude-haiku-5-5",
        budget=Budget(turn_limit=3, wall_clock_seconds=120),
        allowed_tools=["Read", "Write", "Edit"],
    )
    prov = ClaudeCodeProvider()
    assert isinstance(prov, AgentProvider)
    print("ARGV:", build_argv(req))
    handle = await prov.start(req)
    items = [i async for i in prov.stream(handle)]
    res = await prov.wait(handle)
    for i in items:
        print(f"  [{i.kind}] {i.preview}")
    print("RESULT:", res.model_dump_json(indent=2))
    assert res.exit_status == "completed", res.stop_reason
    assert (tmp_path / "hello.txt").read_text().strip() == "hello"
    assert res.structured_output is not None and "summary" in res.structured_output
    assert res.usage.turns >= 1 and res.session_id
