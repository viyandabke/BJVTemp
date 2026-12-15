"""Live demo launcher: real event store, workspaces, Cognee memory, Claude agents.

Starts the FastAPI server with the orchestrator attached as the RunController.
Every event it serves comes from real runtime activity (``synthetic=False``);
there is no fixture or fake-provider mode here on purpose.

    .venv/bin/python scripts/demo_run.py                 # serve; start runs via POST /runs
    .venv/bin/python scripts/demo_run.py --start         # also start one run on boot
    .venv/bin/python scripts/demo_run.py --start --no-memory   # comparison run without recall

``--no-memory`` swaps Cognee for ``FakeMemory`` (always ``degraded=True``, recalls
nothing); events it produces still describe real agent activity, and the memory
events honestly report the degraded backend.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from apps.server.main import create_app  # noqa: E402
from engine.agents.claude_code import ClaudeCodeProvider  # noqa: E402
from engine.events.sqlite_store import SQLiteEventStore  # noqa: E402
from engine.ports import Budget, StartRunRequest  # noqa: E402
from engine.runtime.workspace import GitWorktreeManager  # noqa: E402

log = logging.getLogger("demo_run")

DEFAULT_OBJECTIVE = (
    "Make the kvstore safe for concurrent batch_write callers without regressing "
    "get/put/increment behavior."
)


def build_memory(no_memory: bool, artifacts: Path):
    if no_memory:
        from engine.memory.fake import FakeMemory

        log.warning("--no-memory: using FakeMemory (degraded, recalls nothing)")
        return FakeMemory()
    from engine.memory.cognee_memory import CogneeMemory

    return CogneeMemory.from_env(outbox_path=artifacts / "memory_outbox.sqlite")


def build_controller(store, artifacts: Path, no_memory: bool, max_concurrency: int):
    try:
        from engine.runtime.evaluator_adapter import InterimKVEvaluator
        from engine.runtime.orchestrator import Orchestrator
    except ImportError as exc:  # orchestrator branch not merged yet
        raise SystemExit(
            f"Orchestrator not available yet ({exc}). Merge core-orchestrator into core first."
        ) from exc

    return Orchestrator(
        store=store,
        workspaces=GitWorktreeManager(artifacts / "workspaces", artifacts),
        memory=build_memory(no_memory, artifacts),
        agents=ClaudeCodeProvider(),
        evaluator=InterimKVEvaluator(),
        artifacts_root=artifacts,
        max_concurrency=max_concurrency,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    p.add_argument("--db", type=Path, default=None, help="event DB (default: <artifacts>/events.sqlite)")
    p.add_argument("--start", action="store_true", help="start one run when the server boots")
    p.add_argument("--objective", default=DEFAULT_OBJECTIVE)
    p.add_argument("--teams", default="team-infra,team-performance")
    p.add_argument("--project", default="local-project")
    p.add_argument("--no-memory", action="store_true")
    p.add_argument("--max-concurrency", type=int, default=3)
    p.add_argument("--turn-limit", type=int, default=6)
    p.add_argument("--wall-clock", type=float, default=240.0, help="per-agent seconds")
    p.add_argument("--usd-limit", type=float, default=0.50, help="per-agent USD")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    args.artifacts.mkdir(parents=True, exist_ok=True)

    store = SQLiteEventStore(args.db or args.artifacts / "events.sqlite")
    controller = build_controller(store, args.artifacts, args.no_memory, args.max_concurrency)
    app = create_app(store=store, controller=controller)

    if args.start:
        request = StartRunRequest(
            objective=args.objective,
            team_ids=[t.strip() for t in args.teams.split(",") if t.strip()],
            project_id=args.project,
            budget=Budget(
                turn_limit=args.turn_limit,
                wall_clock_seconds=args.wall_clock,
                monetary_limit_usd=args.usd_limit,
            ),
        )

        @app.on_event("startup")
        async def _kickoff() -> None:
            run_id = await controller.start_run(request)
            base = f"http://{args.host}:{args.port}"
            log.info("run started: %s", run_id)
            log.info("graph:  %s/runs/%s/graph", base, run_id)
            log.info("events: %s/runs/%s/events", base, run_id)

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
