"""Process management for ClaudeCodeProvider using dummy python subprocesses."""

import json
import os
import sys
import textwrap
from pathlib import Path

import pytest

from engine.agents.claude_code import ClaudeCodeProvider
from engine.models import Budget
from engine.ports import AgentRunRequest

SAMPLE = Path(__file__).parent / "data" / "sample_stream.jsonl"


def _req(tmp_path, **kw):
    base = dict(agent_id="a1", run_id="r1", team_id="t1", candidate_id="c1",
                objective="x", workspace_path=tmp_path)
    base.update(kw)
    return AgentRunRequest(**base)


def _provider(script: str, **kw) -> ClaudeCodeProvider:
    code = textwrap.dedent(script)
    return ClaudeCodeProvider(argv_builder=lambda r: [sys.executable, "-c", code], **kw)


@pytest.mark.asyncio
async def test_replays_sample_stream_and_reads_result(tmp_path):
    script = f"""
        import sys, json, os
        sys.stdin.read()
        os.makedirs('.swarm', exist_ok=True)
        json.dump({{"summary": "s", "plan": [], "assumptions": [], "files_changed": [], "used_memory": []}}, open('.swarm/result.json', 'w'))
        sys.stdout.write(open({str(SAMPLE)!r}).read())
    """
    prov = _provider(script)
    handle = await prov.start(_req(tmp_path))
    assert handle.provider == "claude-code" and handle.pid
    items = [i async for i in prov.stream(handle)]
    res = await prov.wait(handle)
    assert res.exit_status == "completed"
    assert res.final_text == "DONE"
    assert res.session_id == "67751322-3b96-4076-8682-63d685233642"
    assert res.structured_output["summary"] == "s"
    assert res.usage.turns == 2 and res.usage.tool_calls == 1 and res.usage.wall_clock_seconds > 0
    assert {"system", "tool_use", "tool_result", "text", "usage"} <= {i.kind for i in items}
    transcript = Path(res.transcript_ref.uri.removeprefix("file://"))
    assert transcript.read_text().count("\n") == len(SAMPLE.read_text().strip().splitlines())
    assert res.transcript_ref.sha256
    # stream can be replayed after completion, wait is idempotent
    assert len([i async for i in prov.stream(handle)]) == len(items)
    assert (await prov.wait(handle)).exit_status == "completed"


@pytest.mark.asyncio
async def test_prompt_on_stdin_and_secret_env_not_passed(tmp_path):
    script = """
        import sys, json, os
        prompt = sys.stdin.read()
        print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": json.dumps(sorted(os.environ))}]}}))
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1,
                          "result": "has_objective=" + str("SECRET_OBJECTIVE" in prompt), "usage": {}}))
    """
    host = {"PATH": os.environ["PATH"], "HOME": "/tmp", "USER": "u", "ANTHROPIC_API_KEY": "sk-leak", "MY_SECRET": "s"}
    prov = _provider(script, host_env=host)
    handle = await prov.start(_req(tmp_path, objective="SECRET_OBJECTIVE"))
    items = [i async for i in prov.stream(handle)]
    res = await prov.wait(handle)
    assert res.final_text == "has_objective=True"
    env_keys = json.loads(items[0].raw["message"]["content"][0]["text"])
    assert "ANTHROPIC_API_KEY" not in env_keys and "MY_SECRET" not in env_keys
    assert {"PATH", "HOME", "USER"} <= set(env_keys)


@pytest.mark.asyncio
async def test_stop_graceful_on_sigint(tmp_path):
    script = """
        import sys, time, json
        sys.stdin.read()
        print(json.dumps({"type": "system", "subtype": "init", "session_id": "s1"}), flush=True)
        try:
            time.sleep(60)
        except KeyboardInterrupt:
            sys.exit(130)
    """
    prov = _provider(script, stop_grace_seconds=5, term_grace_seconds=1)
    handle = await prov.start(_req(tmp_path))
    agen = prov.stream(handle)
    first = await agen.__anext__()
    assert first.kind == "system"
    stop = await prov.request_stop(handle, "replan")
    assert stop.graceful and "SIGINT" in stop.reason
    res = await prov.wait(handle)
    assert res.exit_status == "stopped" and res.stop_reason == "replan" and res.session_id == "s1"
    rest = [i async for i in agen]
    assert any("SIGINT" in i.preview for i in rest)


@pytest.mark.asyncio
async def test_stop_escalates_to_sigkill(tmp_path):
    script = """
        import signal, sys, time
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        sys.stdin.read()
        print('{"type": "system", "subtype": "init"}', flush=True)
        time.sleep(60)
    """
    prov = _provider(script, stop_grace_seconds=0.3, term_grace_seconds=0.3)
    handle = await prov.start(_req(tmp_path))
    await prov.stream(handle).__anext__()
    stop = await prov.request_stop(handle, "contradiction")
    assert not stop.graceful and "SIGKILL" in stop.reason
    res = await prov.wait(handle)
    assert res.exit_status == "stopped"


@pytest.mark.asyncio
async def test_wall_clock_timeout(tmp_path):
    script = """
        import sys, time
        sys.stdin.read()
        time.sleep(60)
    """
    prov = _provider(script, stop_grace_seconds=0.5, term_grace_seconds=0.5)
    handle = await prov.start(_req(tmp_path, budget=Budget(wall_clock_seconds=0.5)))
    res = await prov.wait(handle)
    assert res.exit_status == "timeout" and "wall clock" in res.stop_reason
    assert res.usage.wall_clock_seconds < 5


@pytest.mark.asyncio
async def test_crash_and_max_turns(tmp_path):
    prov = _provider("""
        import sys
        sys.stdin.read()
        print('boom', file=sys.stderr)
        sys.exit(3)
    """)
    h = await prov.start(_req(tmp_path))
    res = await prov.wait(h)
    assert res.exit_status == "failed" and "exit code 3" in res.stop_reason and "boom" in res.stop_reason

    prov2 = _provider("""
        import sys, json
        sys.stdin.read()
        print(json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 3, "usage": {}}))
        sys.exit(1)
    """)
    h2 = await prov2.start(_req(tmp_path, agent_id="a2"))
    res2 = await prov2.wait(h2)
    assert res2.exit_status == "budget_exhausted" and res2.usage.turns == 3
