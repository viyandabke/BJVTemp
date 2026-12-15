import asyncio
from pathlib import Path

import pytest

from engine.agents.fake import FakeAgentProvider, FakeScript
from engine.ports import AgentProvider, AgentRunRequest


def _req(tmp_path, **kw):
    base = dict(agent_id="a1", run_id="r1", team_id="t1", candidate_id="c1",
                objective="x", workspace_path=tmp_path)
    base.update(kw)
    return AgentRunRequest(**base)


def test_satisfies_protocol():
    assert isinstance(FakeAgentProvider(), AgentProvider)


@pytest.mark.asyncio
async def test_fake_lifecycle_writes_files_and_result(tmp_path):
    prov = FakeAgentProvider(FakeScript(files={"impl.py": "x = 1\n"}, result_json={"summary": "ok", "plan": [], "assumptions": [], "files_changed": ["impl.py"], "used_memory": ["d-1"]}))
    h = await prov.start(_req(tmp_path))
    assert h.provider == "fake" and h.session_id.startswith("fake-")
    items = [i async for i in prov.stream(h)]
    res = await prov.wait(h)
    assert [i.kind for i in items][:2] == ["system", "text"]
    assert res.exit_status == "completed" and res.final_text.startswith("[fake]")
    assert res.structured_output["used_memory"] == ["d-1"]
    assert (tmp_path / "impl.py").read_text() == "x = 1\n"
    assert (tmp_path / ".swarm" / "result.json").exists()
    assert res.usage.tool_calls == 1
    assert prov.requests[0].agent_id == "a1"


@pytest.mark.asyncio
async def test_fake_cooperative_stop(tmp_path):
    prov = FakeAgentProvider(FakeScript(delay_seconds=5))
    h = await prov.start(_req(tmp_path))
    await asyncio.sleep(0.01)
    stop = await asyncio.wait_for(prov.request_stop(h, "replan"), 1)
    assert stop.graceful
    res = await prov.wait(h)
    assert res.exit_status == "stopped" and res.stop_reason == "replan" and res.structured_output is None


@pytest.mark.asyncio
async def test_fake_forced_stop(tmp_path):
    prov = FakeAgentProvider(FakeScript(delay_seconds=0.01, ignore_stop=True))
    h = await prov.start(_req(tmp_path))
    stop = await prov.request_stop(h, "replan")
    assert not stop.graceful
    assert (await prov.wait(h)).exit_status == "stopped"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,status", [("crash", "failed"), ("rate_limited", "failed"), ("budget_exhausted", "budget_exhausted"), ("failed", "failed")])
async def test_fake_failure_modes(tmp_path, mode, status):
    prov = FakeAgentProvider(FakeScript(failure=mode))
    h = await prov.start(_req(tmp_path))
    res = await prov.wait(h)
    assert res.exit_status == status and res.stop_reason
    assert any(i.kind == "error" for i in [i async for i in prov.stream(h)])


@pytest.mark.asyncio
async def test_fake_script_factory(tmp_path):
    prov = FakeAgentProvider(lambda r: FakeScript(final_text=f"hello {r.team_id}"))
    h = await prov.start(_req(tmp_path, team_id="team-x"))
    assert (await prov.wait(h)).final_text == "[fake] hello team-x"
