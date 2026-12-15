"""Start the live API with real Claude Code, Cognee, SQLite, and one run."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.ports import StartRunRequest
from engine.runtime.evaluator_adapter import InterimKVEvaluator
from engine.runtime.orchestrator import Orchestrator
from engine.runtime.workspace import GitWorktreeManager


def build_runtime(artifacts: Path, *, no_memory: bool = False) -> tuple[Any, Any, Any]:
    """Compose adapters after the core lead has merged their workstreams."""
    try:
        from engine.agents import ClaudeCodeProvider
        from engine.events.sqlite_store import SQLiteEventStore
        from engine.memory import CogneeMemory, FakeMemory
    except ImportError as exc:
        raise RuntimeError(
            "Real core adapters are not merged into this branch yet; merge core-events, "
            "core-agents, and core-memory before running the demo."
        ) from exc

    artifacts.mkdir(parents=True, exist_ok=True)
    store = SQLiteEventStore(artifacts / "runtime.db")
    memory = FakeMemory() if no_memory else CogneeMemory.from_env(outbox_path=artifacts / "memory-outbox.db")
    controller = Orchestrator(
        event_store=store,
        workspace_manager=GitWorktreeManager(artifacts / "workspaces", artifacts / "workspace-artifacts"),
        memory=memory,
        agent_provider=ClaudeCodeProvider(),
        evaluator=InterimKVEvaluator(timeout_seconds=30),
        artifacts_root=artifacts / "runs",
    )
    return store, memory, controller


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--artifacts", type=Path, default=Path("artifacts/demo"))
    parser.add_argument("--objective", default="Repair the seeded KV store without assuming batch_write is atomic")
    args = parser.parse_args(argv)

    try:
        from apps.server.main import create_app
        import uvicorn
    except ImportError as exc:
        raise RuntimeError("Merge the live server workstream and install uvicorn before running the demo.") from exc

    store, memory, controller = build_runtime(args.artifacts)
    app = create_app(store, controller)

    @app.on_event("startup")
    async def start_demo_run() -> None:
        run_id = await controller.start_run(StartRunRequest(objective=args.objective))
        app.state.demo_run_id = run_id
        print(f"live run_id={run_id} synthetic=false")

    @app.on_event("shutdown")
    async def close_demo_runtime() -> None:
        close_memory = getattr(memory, "close", None)
        if close_memory:
            await close_memory()
        store.close()

    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
