import json
from pathlib import Path

from engine.agents.claude_code import COGNEE_MCP_TOOLS, build_argv, build_env
from engine.ports import AgentRunRequest


def _request() -> AgentRunRequest:
    return AgentRunRequest(
        agent_id="a", run_id="r", team_id="t", candidate_id="c",
        objective="o", workspace_path=Path("/tmp/ws"),
    )


def _flag(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def test_no_mcp_by_default():
    argv = build_argv(_request())
    assert "--mcp-config" not in argv
    assert "--strict-mcp-config" in argv
    assert not any(t in _flag(argv, "--allowedTools") for t in COGNEE_MCP_TOOLS)


def test_cognee_mcp_url_adds_only_url_and_tools():
    argv = build_argv(_request(), cognee_mcp_url="http://127.0.0.1:8790/mcp")
    config = json.loads(_flag(argv, "--mcp-config"))
    assert config == {"mcpServers": {"cognee": {"type": "http", "url": "http://127.0.0.1:8790/mcp"}}}
    assert "--strict-mcp-config" in argv
    allowed = _flag(argv, "--allowedTools").split(",")
    assert set(COGNEE_MCP_TOOLS) <= set(allowed)
    assert "mcp__cognee__forget" not in allowed


def test_agent_env_never_carries_cognee_key():
    env = build_env(_request(), host_env={"COGNEE_API_KEY": "secret", "HOME": "/h", "PATH": "/bin"})
    assert "COGNEE_API_KEY" not in env and "secret" not in env.values()
