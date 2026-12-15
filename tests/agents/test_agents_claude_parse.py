import json
from pathlib import Path

from engine.agents.claude_code import (
    build_argv, build_env, parse_stream_line, read_structured_output, usage_from_result,
)
from engine.models import Budget
from engine.ports import AgentRunRequest

SAMPLE = Path(__file__).parent / "data" / "sample_stream.jsonl"


def _req(tmp_path, **kw):
    base = dict(agent_id="a1", run_id="r1", team_id="t1", candidate_id="c1",
                objective="x", workspace_path=tmp_path)
    base.update(kw)
    return AgentRunRequest(**base)


def test_parse_recorded_sample():
    lines = [json.loads(l) for l in SAMPLE.read_text().splitlines() if l.strip()]
    items = [i for obj in lines for i in parse_stream_line(obj)]
    kinds = [i.kind for i in items]
    assert kinds[0] == "system" and "init" in items[0].preview
    assert "tool_use" in kinds and "tool_result" in kinds and "text" in kinds
    assert kinds[-1] == "usage"
    tool = next(i for i in items if i.kind == "tool_use")
    assert tool.preview.startswith("Write ")
    assert all(len(i.preview) <= 200 for i in items)
    assert all(i.raw is not None for i in items)
    result = lines[-1]
    u = usage_from_result(result, 1.5, 1)
    assert u.turns == 2 and u.output_tokens == 107 and u.monetary_cost_usd > 0 and u.tool_calls == 1


def test_error_result_emits_error_item():
    items = parse_stream_line({"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 3, "usage": {}})
    assert [i.kind for i in items] == ["error", "usage"]


def test_argv_shape(tmp_path):
    argv = build_argv(_req(tmp_path, model="claude-haiku-5-5", budget=Budget(turn_limit=3, monetary_limit_usd=0.5)))
    assert argv[:2] == ["claude", "-p"]
    assert argv[argv.index("--max-turns") + 1] == "3"
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert "Bash(pytest*)" in argv[argv.index("--allowedTools") + 1]
    assert argv[argv.index("--tools") + 1] == "Bash,Edit,Glob,Grep,Read,Write"
    assert "--strict-mcp-config" in argv and argv[argv.index("--setting-sources") + 1] == "project"
    assert argv[argv.index("--max-budget-usd") + 1] == "0.5000"
    assert build_argv(_req(tmp_path))[build_argv(_req(tmp_path)).index("--max-turns") + 1] == "12"


def test_env_filtering(tmp_path):
    host = {"PATH": "/bin", "HOME": "/h", "USER": "u", "ANTHROPIC_API_KEY": "sk-secret", "AWS_SECRET_ACCESS_KEY": "x"}
    env = build_env(_req(tmp_path), host)
    assert env == {"PATH": "/bin", "HOME": "/h", "USER": "u"}


def test_structured_output_rejects_escape_and_bad_json(tmp_path):
    (tmp_path / ".swarm").mkdir()
    (tmp_path / ".swarm" / "result.json").write_text('{"summary": "s"}')
    assert read_structured_output(tmp_path, ".swarm/result.json") == {"summary": "s"}
    (tmp_path / ".swarm" / "bad.json").write_text("not json")
    assert read_structured_output(tmp_path, ".swarm/bad.json") is None
    assert read_structured_output(tmp_path, "../outside.json") is None
