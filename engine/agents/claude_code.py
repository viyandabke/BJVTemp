"""Claude Code CLI adapter (headless ``claude -p`` with stream-json output).

Process model: one subprocess per agent, started with
``asyncio.create_subprocess_exec`` (never a shell) in its own process group,
cwd = workspace. The prompt is sent on stdin (keeps it out of ``ps`` and argv
limits). stdout is read line by line, written verbatim to a transcript
artifact, parsed into ``AgentStreamItem``s and buffered, so ``stream()`` can be
consumed once (or replayed) while ``wait()`` still works.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import signal
import time
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from engine.agents.prompt import build_prompt
from engine.models import Usage
from engine.ports import (
    AgentHandle,
    AgentRunRequest,
    AgentRunResult,
    AgentStreamItem,
    ArtifactRef,
    StopResult,
)

DEFAULT_MAX_TURNS = 12
PREVIEW_CHARS = 200
TRANSCRIPT_RELPATH = ".swarm/transcript.jsonl"

# Vars the CLI strictly needs to reuse the host user's existing login.
# On macOS the OAuth token lives in the login keychain, which is looked up by
# USER; without it the CLI reports "Not logged in". No API keys are passed.
LOGIN_ENV_VARS = ("HOME", "USER", "LOGNAME")


def _now() -> datetime:
    return datetime.now(UTC)


def _preview(text: Any, limit: int = PREVIEW_CHARS) -> str:
    if not isinstance(text, str):
        text = json.dumps(text, default=str)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------
# argv / env
# --------------------------------------------------------------------------


# Cognee MCP tools an agent may call when a Cognee MCP server URL is configured.
COGNEE_MCP_TOOLS = ("mcp__cognee__recall", "mcp__cognee__remember")


def cognee_mcp_config(url: str) -> str:
    """MCP config naming only the local Cognee MCP server's URL.

    The server process (``scripts/cognee_mcp.py serve``) holds the Cognee API key;
    the agent never sees it, keeping the env allowlist intact.
    """
    return json.dumps({"mcpServers": {"cognee": {"type": "http", "url": url}}})


def build_argv(
    request: AgentRunRequest, executable: str = "claude", cognee_mcp_url: str | None = None
) -> list[str]:
    turns = request.budget.turn_limit or DEFAULT_MAX_TURNS
    allowed = [*request.allowed_tools, *(COGNEE_MCP_TOOLS if cognee_mcp_url else ())]
    tools = ",".join(allowed)
    # Base tool names (e.g. "Bash" from "Bash(pytest*)") restrict the
    # available tool set; patterns stay in --allowedTools.
    base_tools = sorted({t.split("(", 1)[0] for t in request.allowed_tools})
    argv = [
        executable,
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        request.model,
        "--max-turns",
        str(turns),
        "--tools",
        ",".join(base_tools),
        "--allowedTools",
        tools,
        "--permission-mode",
        "acceptEdits",
        "--permission-prompts",
        "none",
        # Isolation from the host user's personal config/plugins/MCP servers.
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--no-session-persistence",
    ]
    if cognee_mcp_url:
        argv += ["--mcp-config", cognee_mcp_config(cognee_mcp_url)]
    if request.budget.monetary_limit_usd is not None:
        argv += ["--max-budget-usd", f"{request.budget.monetary_limit_usd:.4f}"]
    return argv


def build_env(request: AgentRunRequest, host_env: Mapping[str, str] | None = None) -> dict[str, str]:
    host = os.environ if host_env is None else host_env
    keys = list(dict.fromkeys([*request.env_allowlist, *LOGIN_ENV_VARS]))
    return {k: host[k] for k in keys if k in host}


# --------------------------------------------------------------------------
# stream-json parsing
# --------------------------------------------------------------------------


def parse_stream_line(obj: dict[str, Any]) -> list[AgentStreamItem]:
    """Map one stream-json message to zero or more display items."""
    ts = _now()
    mtype = obj.get("type")
    items: list[AgentStreamItem] = []

    if mtype == "system":
        sub = obj.get("subtype", "")
        detail = f"model={obj.get('model')} session={obj.get('session_id')}" if sub == "init" else ""
        items.append(AgentStreamItem(kind="system", preview=_preview(f"{sub} {detail}".strip()), timestamp=ts, raw=obj))
    elif mtype == "assistant":
        for block in (obj.get("message") or {}).get("content") or []:
            btype = block.get("type")
            if btype == "text":
                items.append(AgentStreamItem(kind="text", preview=_preview(block.get("text", "")), timestamp=ts, raw=obj))
            elif btype == "tool_use":
                prev = f"{block.get('name')} {_preview(block.get('input', {}), 160)}"
                items.append(AgentStreamItem(kind="tool_use", preview=_preview(prev), timestamp=ts, raw=obj))
            elif btype == "thinking":
                continue
    elif mtype == "user":
        content = (obj.get("message") or {}).get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    c = block.get("content")
                    if isinstance(c, list):
                        c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
                    prefix = "ERROR " if block.get("is_error") else ""
                    items.append(AgentStreamItem(kind="tool_result", preview=_preview(f"{prefix}{c or ''}"), timestamp=ts, raw=obj))
    elif mtype == "result":
        if obj.get("is_error") or str(obj.get("subtype", "")).startswith("error"):
            items.append(
                AgentStreamItem(
                    kind="error",
                    preview=_preview(f"{obj.get('subtype')}: {obj.get('result') or obj.get('terminal_reason') or ''}"),
                    timestamp=ts,
                    raw=obj,
                )
            )
        u = obj.get("usage") or {}
        items.append(
            AgentStreamItem(
                kind="usage",
                preview=_preview(
                    f"turns={obj.get('num_turns')} in={u.get('input_tokens', 0)} "
                    f"out={u.get('output_tokens', 0)} cost_usd={obj.get('total_cost_usd')}"
                ),
                timestamp=ts,
                raw=obj,
            )
        )
    elif mtype == "rate_limit_event":
        info = obj.get("rate_limit_info") or {}
        items.append(AgentStreamItem(kind="system", preview=_preview(f"rate_limit {info.get('status')}"), timestamp=ts, raw=obj))
    return items


def usage_from_result(result: dict[str, Any] | None, wall_clock: float, tool_calls: int) -> Usage:
    if not result:
        return Usage(wall_clock_seconds=wall_clock, tool_calls=tool_calls)
    u = result.get("usage") or {}
    input_tokens = int(u.get("input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0)) + int(
        u.get("cache_read_input_tokens", 0)
    )
    return Usage(
        wall_clock_seconds=wall_clock,
        input_tokens=input_tokens,
        output_tokens=int(u.get("output_tokens", 0)),
        turns=int(result.get("num_turns") or 0),
        tool_calls=tool_calls,
        monetary_cost_usd=float(result.get("total_cost_usd") or 0),
    )


def read_structured_output(workspace: Path, relpath: str) -> dict[str, Any] | None:
    path = (workspace / relpath).resolve()
    try:
        path.relative_to(workspace.resolve())
    except ValueError:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# --------------------------------------------------------------------------
# Provider
# --------------------------------------------------------------------------


@dataclass
class _Session:
    request: AgentRunRequest
    proc: asyncio.subprocess.Process
    started: float
    transcript_path: Path
    items: list[AgentStreamItem] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    done: bool = False
    result_msg: dict[str, Any] | None = None
    final_text: str = ""
    session_id: str | None = None
    tool_calls: int = 0
    stderr_tail: list[str] = field(default_factory=list)
    stop_reason: str | None = None
    stopped: bool = False
    timed_out: bool = False
    stop_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    stop_result: StopResult | None = None
    tasks: list[asyncio.Task[Any]] = field(default_factory=list)
    final_task: asyncio.Task[AgentRunResult] | None = None


ArgvBuilder = Callable[[AgentRunRequest], list[str]]


class ClaudeCodeProvider:
    name = "claude-code"

    def __init__(
        self,
        executable: str = "claude",
        *,
        argv_builder: ArgvBuilder | None = None,
        stop_grace_seconds: float = 5.0,
        term_grace_seconds: float = 3.0,
        host_env: Mapping[str, str] | None = None,
    ) -> None:
        self._executable = executable
        mcp_url = os.environ.get("SWARM_COGNEE_MCP_URL") or None
        self._argv_builder = argv_builder or (lambda r: build_argv(r, executable, mcp_url))
        self._stop_grace = stop_grace_seconds
        self._term_grace = term_grace_seconds
        self._host_env = host_env
        self._sessions: dict[str, _Session] = {}

    # -- lifecycle ---------------------------------------------------------

    async def start(self, request: AgentRunRequest) -> AgentHandle:
        if request.agent_id in self._sessions and not self._sessions[request.agent_id].done:
            raise RuntimeError(f"agent {request.agent_id} is already running")
        workspace = request.workspace_path
        if not workspace.is_dir():
            raise FileNotFoundError(f"workspace does not exist: {workspace}")
        transcript_path = workspace / TRANSCRIPT_RELPATH
        transcript_path.parent.mkdir(parents=True, exist_ok=True)
        transcript_path.write_text("", encoding="utf-8")

        argv = self._argv_builder(request)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(workspace),
            env=build_env(request, self._host_env),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            limit=16 * 1024 * 1024,
        )
        session = _Session(request=request, proc=proc, started=time.monotonic(), transcript_path=transcript_path)
        self._sessions[request.agent_id] = session

        prompt = build_prompt(request)
        assert proc.stdin is not None
        try:
            proc.stdin.write(prompt.encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

        session.tasks.append(asyncio.create_task(self._read_stdout(session)))
        session.tasks.append(asyncio.create_task(self._read_stderr(session)))
        if request.budget.wall_clock_seconds is not None:
            session.tasks.append(asyncio.create_task(self._watchdog(session, request.budget.wall_clock_seconds)))
        session.final_task = asyncio.create_task(self._finalize(session))

        return AgentHandle(agent_id=request.agent_id, provider=self.name, started_at=_now(), pid=proc.pid)

    def _push(self, session: _Session, item: AgentStreamItem) -> None:
        session.items.append(item)
        session.changed.set()

    async def _read_stdout(self, session: _Session) -> None:
        assert session.proc.stdout is not None
        with session.transcript_path.open("a", encoding="utf-8") as transcript:
            while True:
                try:
                    line = await session.proc.stdout.readline()
                except (ValueError, asyncio.LimitOverrunError):
                    self._push(session, AgentStreamItem(kind="error", preview="stdout line too long", timestamp=_now()))
                    continue
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                transcript.write(text + "\n")
                transcript.flush()
                try:
                    obj = json.loads(text)
                except ValueError:
                    self._push(session, AgentStreamItem(kind="system", preview=_preview(text), timestamp=_now()))
                    continue
                if not isinstance(obj, dict):
                    continue
                if obj.get("session_id") and not session.session_id:
                    session.session_id = obj["session_id"]
                if obj.get("type") == "result":
                    session.result_msg = obj
                    if isinstance(obj.get("result"), str):
                        session.final_text = obj["result"]
                for item in parse_stream_line(obj):
                    if item.kind == "tool_use":
                        session.tool_calls += 1
                    elif item.kind == "text" and session.result_msg is None:
                        session.final_text = _assistant_text(obj) or session.final_text
                    self._push(session, item)

    async def _read_stderr(self, session: _Session) -> None:
        assert session.proc.stderr is not None
        while True:
            line = await session.proc.stderr.readline()
            if not line:
                break
            session.stderr_tail.append(line.decode("utf-8", errors="replace").rstrip())
            del session.stderr_tail[:-50]

    async def _watchdog(self, session: _Session, seconds: float) -> None:
        try:
            await asyncio.wait_for(asyncio.shield(session.proc.wait()), timeout=seconds)
        except TimeoutError:
            if session.proc.returncode is None and not session.stopped:
                session.timed_out = True
                session.stop_reason = f"wall clock budget exceeded ({seconds}s)"
                await self._escalate(session)

    # -- signals -----------------------------------------------------------

    def _signal(self, session: _Session, sig: int) -> None:
        if session.proc.returncode is not None:
            return
        try:
            os.killpg(session.proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            with contextlib.suppress(ProcessLookupError):
                session.proc.send_signal(sig)

    async def _wait_exit(self, session: _Session, timeout: float) -> bool:
        try:
            await asyncio.wait_for(asyncio.shield(session.proc.wait()), timeout=timeout)
            return True
        except TimeoutError:
            return False

    async def _escalate(self, session: _Session) -> StopResult:
        """SIGINT -> grace -> SIGTERM -> grace -> SIGKILL."""
        async with session.stop_lock:
            if session.stop_result is not None:
                return session.stop_result
            reason = session.stop_reason or "stop requested"
            if session.proc.returncode is not None:
                result = StopResult(graceful=True, reason=f"{reason}; process had already exited")
            else:
                self._signal(session, signal.SIGINT)
                if await self._wait_exit(session, self._stop_grace):
                    result = StopResult(graceful=True, reason=f"{reason}; exited after SIGINT")
                else:
                    self._signal(session, signal.SIGTERM)
                    if await self._wait_exit(session, self._term_grace):
                        result = StopResult(graceful=False, reason=f"{reason}; exited after SIGTERM")
                    else:
                        self._signal(session, signal.SIGKILL)
                        await session.proc.wait()
                        result = StopResult(graceful=False, reason=f"{reason}; killed with SIGKILL")
            # Reap any orphaned children left in the process group.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(session.proc.pid, signal.SIGKILL)
            session.stop_result = result
            self._push(session, AgentStreamItem(kind="system", preview=_preview(result.reason), timestamp=_now()))
            return result

    async def request_stop(self, handle: AgentHandle, reason: str) -> StopResult:
        session = self._get(handle)
        if session.proc.returncode is None and not session.timed_out:
            session.stopped = True
            session.stop_reason = reason
        return await self._escalate(session)

    # -- consumption -------------------------------------------------------

    async def stream(self, handle: AgentHandle) -> AsyncIterator[AgentStreamItem]:
        session = self._get(handle)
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

    async def wait(self, handle: AgentHandle) -> AgentRunResult:
        session = self._get(handle)
        assert session.final_task is not None
        return await asyncio.shield(session.final_task)

    async def _finalize(self, session: _Session) -> AgentRunResult:
        try:
            return await self._build_result(session)
        finally:
            session.done = True
            session.changed.set()

    async def _build_result(self, session: _Session) -> AgentRunResult:
        returncode = await session.proc.wait()
        # Readers end at EOF; the watchdog returns once the process has exited.
        for task in session.tasks:
            with contextlib.suppress(Exception):
                await task
        wall_clock = time.monotonic() - session.started
        req = session.request

        result_msg = session.result_msg
        status: str
        stop_reason = session.stop_reason
        if session.stopped:
            status = "stopped"
        elif session.timed_out:
            status = "timeout"
        elif result_msg is not None and _is_budget_exhausted(result_msg):
            status = "budget_exhausted"
            stop_reason = stop_reason or str(result_msg.get("subtype") or result_msg.get("terminal_reason"))
        elif returncode == 0 and result_msg is not None and not result_msg.get("is_error"):
            status = "completed"
        else:
            status = "failed"
            if result_msg is not None:
                stop_reason = stop_reason or _preview(
                    f"{result_msg.get('subtype')}: {result_msg.get('result') or result_msg.get('terminal_reason')}"
                )
            else:
                tail = " | ".join(session.stderr_tail[-3:])
                stop_reason = stop_reason or _preview(f"exit code {returncode}; {tail}")
            self._push(session, AgentStreamItem(kind="error", preview=_preview(stop_reason or "failed"), timestamp=_now()))

        transcript_ref = ArtifactRef(
            uri=session.transcript_path.resolve().as_uri(),
            media_type="application/x-ndjson",
            sha256=_sha256(session.transcript_path),
        )
        return AgentRunResult(
            exit_status=status,  # type: ignore[arg-type]
            stop_reason=stop_reason,
            final_text=session.final_text,
            structured_output=read_structured_output(req.workspace_path, req.result_relpath),
            usage=usage_from_result(result_msg, wall_clock, session.tool_calls),
            session_id=session.session_id,
            transcript_ref=transcript_ref,
        )

    def _get(self, handle: AgentHandle) -> _Session:
        try:
            return self._sessions[handle.agent_id]
        except KeyError:
            raise KeyError(f"unknown agent {handle.agent_id}") from None


def _assistant_text(obj: dict[str, Any]) -> str:
    blocks = (obj.get("message") or {}).get("content") or []
    return "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")


def _is_budget_exhausted(result_msg: dict[str, Any]) -> bool:
    marker = f"{result_msg.get('subtype', '')} {result_msg.get('terminal_reason', '')}".lower()
    return "max_turns" in marker or "budget" in marker


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None
