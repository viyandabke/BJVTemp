"""Run the official Cognee MCP server against our Cognee Cloud tenant, and check it end to end.

    # one-time: separate venv, because cognee-mcp pulls torch/neo4j/postgres extras
    uv venv --python cpython-3.12-macos-aarch64 .mcp-venv   # any native Python 3.10-3.13 elsewhere
    uv pip install --python .mcp-venv/bin/python cognee-mcp==0.5.13

    .mcp-venv/bin/python -m scripts.cognee_mcp serve          # http://127.0.0.1:8790/mcp
    .mcp-venv/bin/python -m scripts.cognee_mcp check          # real recall + remember over MCP
    SWARM_COGNEE_MCP_URL=http://127.0.0.1:8790/mcp python -m scripts.demo_run ...   # agents get the tools

cognee-mcp runs in API mode: its remember/recall tools forward to the same Cognee Cloud
tenant and dataset the runtime uses. The server process holds COGNEE_API_KEY; agents get only
the URL (see engine/agents/claude_code.py:cognee_mcp_config), so no key enters their env.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = "swarm_local_tenant_local_project"
DEFAULT_URL = "http://127.0.0.1:8790/mcp"


def _cognee_env() -> dict[str, str]:
    from engine.memory.cognee_memory import _find_dotenv, _load_dotenv

    path = _find_dotenv(Path.cwd()) or _find_dotenv(ROOT)
    vals = _load_dotenv(path) if path else {}
    url = os.environ.get("COGNEE_SERVICE_URL") or vals.get("COGNEE_SERVICE_URL")
    key = os.environ.get("COGNEE_API_KEY") or vals.get("COGNEE_API_KEY")
    if not url or not key:
        raise SystemExit("COGNEE_SERVICE_URL and COGNEE_API_KEY must be set (env or .env)")
    return {"COGNEE_BASE_URL": url, "COGNEE_API_KEY": key}


def serve(port: int) -> None:
    exe = shutil.which("cognee-mcp", path=str(Path(sys.executable).parent)) or shutil.which("cognee-mcp")
    if not exe:
        raise SystemExit("cognee-mcp not found; install it in .mcp-venv (see module docstring)")
    env = {**os.environ, **_cognee_env()}
    os.execve(exe, [exe, "--transport", "http", "--host", "127.0.0.1", "--port", str(port),
                    "--tool-mode", "minimal", "--no-migration"], env)


async def check(url: str, question: str) -> None:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async with streamablehttp_client(url) as (read, write, _), ClientSession(read, write) as session:
        await session.initialize()
        names = sorted(t.name for t in (await session.list_tools()).tools)
        print("tools:", names)
        result = await session.call_tool("recall", {
            "query": question, "datasets": DATASET, "search_type": "CHUNKS", "top_k": 3,
        })
        text = "\n".join(getattr(c, "text", "") for c in result.content)
        print("recall via MCP:", "error" if result.isError else "ok")
        print(text[:1500])
        wrote = await session.call_tool("remember", {
            "data": "MCP check: the swarm runtime's agents can reach Cognee through the Cognee MCP server.",
            "dataset_name": DATASET, "self_improvement": False, "background": True,
        })
        print("remember via MCP:", "error" if wrote.isError else "ok",
              " ".join(getattr(c, "text", "") for c in wrote.content)[:300])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8790)
    c = sub.add_parser("check")
    c.add_argument("--url", default=DEFAULT_URL)
    c.add_argument("--question", default="Which Entire checkpoint records that a claimed repair must hold on the candidate's own snapshot?")
    a = p.parse_args()
    if a.command == "serve":
        serve(a.port)
    else:
        asyncio.run(check(a.url, a.question))


if __name__ == "__main__":
    main()
