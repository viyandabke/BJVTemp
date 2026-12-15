"""Deterministic, scriptable fake agent provider for tests and offline demos.

Every result it produces is identifiable as fake: provider name ``"fake"``,
``session_id`` prefixed ``fake-``, and final_text prefixed ``[fake]``. It must
never be presented as real execution.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from engine.models import Usage
from engine.ports import (
    AgentHandle,
    AgentRunRequest,
    AgentRunResult,
    AgentStreamItem,
    ArtifactRef,
    StopResult,
)

FailureMode = Literal["none", "failed", "crash", "budget_exhausted", "rate_limited"]


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class FakeScript:
    """What the fake agent does for one run."""

    items: list[tuple[str, str]] = field(
        default_factory=lambda: [
            ("system", "init (fake)"),
            ("text", "Planning the change."),
            ("tool_use", "Write impl.py"),
            ("tool_result", "ok"),
            ("text", "Done."),
        ]
    )
    """(kind, preview) pairs emitted in order."""
    files: dict[str, str] = field(default_factory=dict)
    """Relative path -> content written into the workspace."""
    result_json: dict[str, Any] | None = field(
        default_factory=lambda: {
            "summary": "fake agent result",
            "plan": ["fake step"],
            "assumptions": [],
            "files_changed": [],
            "used_memory": [],
        }
    )
    """Written to request.result_relpath unless None."""
    delay_seconds: float = 0.0
    """Delay before each stream item (lets tests stop mid-run)."""
    failure: FailureMode = "none"
    ignore_stop: bool = False
    """Simulate an agent that does not stop cooperatively (forced stop)."""
    final_text: str = "Done."
    usage: Usage = field(default_factory=lambda: Usage(input_tokens=100, output_tokens=20, turns=2))


ScriptFactory = Callable[[AgentRunRequest], FakeScript]


@dataclass
class _FakeSession:
    request: AgentRunRequest
    script: FakeScript
    items: list[AgentStreamItem] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    done: bool = False
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    stop_reason: str | None = None
    task: asyncio.Task[AgentRunResult] | None = None


class FakeAgentProvider:
    name = "fake"

    def __init__(self, script: FakeScript | ScriptFactory | None = None) -> None:
        self._script = script or FakeScript()
        self._sessions: dict[str, _FakeSession] = {}
        self.requests: list[AgentRunRequest] = []
        """Every request received, for assertions in tests."""

    def _script_for(self, request: AgentRunRequest) -> FakeScript:
        return self._script(request) if callable(self._script) else self._script

    async def start(self, request: AgentRunRequest) -> AgentHandle:
        self.requests.append(request)
        session = _FakeSession(request=request, script=self._script_for(request))
        self._sessions[request.agent_id] = session
        session.task = asyncio.create_task(self._run(session))
        return AgentHandle(
            agent_id=request.agent_id,
            provider=self.name,
            started_at=_now(),
            pid=None,
            session_id=f"fake-{request.agent_id}",
        )

    def _push(self, session: _FakeSession, kind: str, preview: str) -> None:
        session.items.append(
            AgentStreamItem(kind=kind, preview=preview, timestamp=_now(), raw={"fake": True})  # type: ignore[arg-type]
        )
        session.changed.set()

    async def _run(self, session: _FakeSession) -> AgentRunResult:
        try:
            return await self._execute(session)
        finally:
            session.done = True
            session.changed.set()

    async def _execute(self, session: _FakeSession) -> AgentRunResult:
        req, script = session.request, session.script
        loop = asyncio.get_running_loop()
        started = loop.time()
        ws = req.workspace_path
        transcript = ws / ".swarm" / "transcript.jsonl"
        transcript_ref: ArtifactRef | None = None
        tool_calls = 0

        def result(status: str, stop_reason: str | None = None, structured: dict[str, Any] | None = None) -> AgentRunResult:
            usage = script.usage.model_copy(
                update={"wall_clock_seconds": loop.time() - started, "tool_calls": tool_calls}
            )
            return AgentRunResult(
                exit_status=status,  # type: ignore[arg-type]
                stop_reason=stop_reason,
                final_text=f"[fake] {script.final_text}" if status == "completed" else "[fake]",
                structured_output=structured,
                usage=usage,
                session_id=f"fake-{req.agent_id}",
                transcript_ref=transcript_ref,
            )

        if ws.is_dir():
            transcript.parent.mkdir(parents=True, exist_ok=True)
            transcript.write_text("", encoding="utf-8")
            transcript_ref = ArtifactRef(uri=transcript.resolve().as_uri(), media_type="application/x-ndjson")

        for kind, preview in script.items:
            if script.delay_seconds:
                try:
                    await asyncio.wait_for(session.stop_event.wait(), timeout=script.delay_seconds)
                except TimeoutError:
                    pass
            elif not script.ignore_stop:
                await asyncio.sleep(0)
            if session.stop_event.is_set() and not script.ignore_stop:
                self._push(session, "system", f"stopped: {session.stop_reason}")
                return result("stopped", session.stop_reason)
            if kind == "tool_use":
                tool_calls += 1
            self._push(session, kind, preview)
            if transcript_ref is not None:
                with transcript.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"fake": True, "kind": kind, "preview": preview}) + "\n")

        if session.stop_event.is_set():
            # ignore_stop: the agent ran to the end; the stop was forced.
            return result("stopped", session.stop_reason)

        if script.failure == "crash":
            self._push(session, "error", "fake agent crashed")
            return result("failed", "fake crash: process exited with code 1")
        if script.failure == "rate_limited":
            self._push(session, "error", "fake rate limit")
            return result("failed", "rate_limited")
        if script.failure == "budget_exhausted":
            self._push(session, "error", "error_max_turns")
            return result("budget_exhausted", "error_max_turns")

        for rel, content in script.files.items():
            path = ws / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        structured = None
        if script.result_json is not None:
            out = ws / req.result_relpath
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(script.result_json), encoding="utf-8")
            structured = dict(script.result_json)

        self._push(session, "usage", f"turns={script.usage.turns} (fake)")
        if script.failure == "failed":
            self._push(session, "error", "fake failure")
            return result("failed", "fake failure", structured)
        return result("completed", None, structured)

    def stream(self, handle: AgentHandle) -> AsyncIterator[AgentStreamItem]:
        return self._stream(self._get(handle))

    async def _stream(self, session: _FakeSession) -> AsyncIterator[AgentStreamItem]:
        index = 0
        while True:
            while index < len(session.items):
                yield session.items[index]
                index += 1
            if session.done:
                return
            session.changed.clear()
            if index < len(session.items) or session.done:
                continue
            await session.changed.wait()

    async def request_stop(self, handle: AgentHandle, reason: str) -> StopResult:
        session = self._get(handle)
        assert session.task is not None
        if session.done:
            return StopResult(graceful=True, reason=f"{reason}; already finished")
        session.stop_reason = reason
        session.stop_event.set()
        await asyncio.shield(session.task)
        if session.script.ignore_stop:
            return StopResult(graceful=False, reason=f"{reason}; fake forced kill")
        return StopResult(graceful=True, reason=f"{reason}; fake stopped cooperatively")

    async def wait(self, handle: AgentHandle) -> AgentRunResult:
        session = self._get(handle)
        assert session.task is not None
        return await asyncio.shield(session.task)

    def _get(self, handle: AgentHandle) -> _FakeSession:
        try:
            return self._sessions[handle.agent_id]
        except KeyError:
            raise KeyError(f"unknown agent {handle.agent_id}") from None
