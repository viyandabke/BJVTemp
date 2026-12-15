"""Live demo launcher: real event store, workspaces, Cognee memory, Claude agents.

Starts the FastAPI server with the orchestrator attached as the RunController.
Every event it serves comes from real runtime activity (``synthetic=False``);
there is no fixture or fake-provider mode here on purpose.

Default mode is ``frontier`` (since 13:30, after live smoke run-c01aaddcdae7). ``--mode reactive`` is the
``demo-safe`` behavior. ``Orchestrator(...)`` itself still defaults to reactive for library callers and tests.

    .venv/bin/python scripts/demo_run.py                 # serve; start runs via POST /runs
    .venv/bin/python scripts/demo_run.py --start         # also start one run on boot
    .venv/bin/python scripts/demo_run.py --start --no-memory   # comparison run without recall
    .venv/bin/python scripts/demo_run.py --start --mode frontier --teams team-infra,team-performance,team-security
    .venv/bin/python scripts/demo_run.py --start --mode frontier --proposals workloads/kvstore/example_proposals.json

``--mode frontier``: per-team proposal agents declare strategies and the predicates they rely on;
candidates are queued and a bounded scheduler leases them; verified contradictions prune queued
candidates before they start. ``--proposals FILE`` replaces ONLY the propose step with a scripted
file (disclosed in events as "scripted proposals, live execution"); execution, evaluation,
verification and pruning stay live.

``--no-memory`` swaps Cognee for ``FakeMemory`` (always ``degraded=True``, recalls
nothing); events it produces still describe real agent activity, and the memory
events honestly report the degraded backend.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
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
    "Improve the kvstore service for production use. Each team follows its own team task; "
    "verified constraints override team tasks."
)


def build_memory(no_memory: bool, artifacts: Path):
    if no_memory:
        from engine.memory.fake import FakeMemory

        log.warning("--no-memory: using FakeMemory (degraded, recalls nothing)")
        return FakeMemory()
    from engine.memory.cognee_memory import CogneeMemory

    return CogneeMemory.from_env(outbox_path=artifacts / "memory_outbox.sqlite")


def build_runtime(
    artifacts: Path,
    *,
    no_memory: bool = False,
    max_concurrency: int = 3,
    db: Path | None = None,
    mode: str = "reactive",
    proposals: Path | None = None,
    workload: str | Path = "kvstore",
    project_id: str = "local-project",
):
    """Compose the live runtime. Returns (store, memory, controller).

    ``project_id`` must match the runs' ``--project``: the evaluator scopes each discovery to it and
    impact analysis only matches candidates in the same project. run-2108a8931a90 pruned nothing
    because its discoveries were scoped to ``local-project`` while its candidates were not.
    """
    from evals.runtime_adapter import EvalsKVEvaluator
    from engine.runtime.evaluator_adapter import WorkloadEvaluator
    from engine.runtime.orchestrator import Orchestrator, load_proposals
    from engine.runtime.workload import load_workload

    artifacts.mkdir(parents=True, exist_ok=True)
    # Agents inherit PATH (env allowlist). Put this interpreter's bin first so their `python -m pytest`
    # finds the venv's pytest instead of a system Python without it (run-8190996fd3c3).
    bin_dir = str(Path(sys.executable).parent)
    if os.environ.get("PATH", "").split(os.pathsep)[0] != bin_dir:
        os.environ["PATH"] = os.pathsep.join([bin_dir, os.environ.get("PATH", "")])
    workload_spec = load_workload(workload)
    store = SQLiteEventStore(db or artifacts / "events.sqlite")
    memory = build_memory(no_memory, artifacts)
    controller = Orchestrator(
        event_store=store,
        workspace_manager=GitWorktreeManager(artifacts / "workspaces", artifacts / "workspace-artifacts"),
        memory=memory,
        agent_provider=ClaudeCodeProvider(),
        evaluator=(
            EvalsKVEvaluator(timeout_seconds=30, project_id=project_id)
            if workload_spec.name == "kvstore"
            else WorkloadEvaluator(timeout_seconds=30, workload=workload_spec, project_id=project_id)
        ),
        artifacts_root=artifacts / "runs",
        workload_source=workload_spec.root,
        max_concurrency=max_concurrency,
        mode=mode,
        proposals=load_proposals(proposals) if proposals else None,
    )
    return store, memory, controller


def build_request(args: argparse.Namespace) -> StartRunRequest:
    return StartRunRequest(
        objective=args.objective,
        team_ids=[t.strip() for t in args.teams.split(",") if t.strip()],
        project_id=args.project,
        workload=args.workload,
        budget=Budget(
            turn_limit=args.turn_limit,
            wall_clock_seconds=args.wall_clock,
            monetary_limit_usd=args.usd_limit,
        ),
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    p.add_argument("--db", type=Path, default=None, help="event DB (default: <artifacts>/events.sqlite)")
    p.add_argument("--start", action="store_true", help="start one run when the server boots")
    p.add_argument("--objective", default=None)
    p.add_argument("--teams", default=None, help="comma-separated team IDs (default: workload objectives)")
    p.add_argument("--project", default="local-project")
    p.add_argument("--workload", default="kvstore", help="workload name or path (default: kvstore)")
    p.add_argument("--no-memory", action="store_true")
    p.add_argument("--max-concurrency", type=int, default=None, help="default 3 (reactive) / 2 (frontier)")
    p.add_argument("--mode", choices=["reactive", "frontier"], default="frontier",
                   help="frontier (default since 13:30) or reactive (= demo-safe behavior)")
    p.add_argument("--proposals", type=Path, default=None, help="frontier only: scripted proposals file")
    p.add_argument("--turn-limit", type=int, default=10)
    p.add_argument("--wall-clock", type=float, default=240.0, help="per-agent seconds")
    p.add_argument("--usd-limit", type=float, default=0.50, help="per-agent USD")
    args = p.parse_args(argv)
    from engine.runtime.workload import load_workload

    workload_spec = load_workload(args.workload)
    if args.objective is None:
        args.objective = (
            DEFAULT_OBJECTIVE
            if workload_spec.name == "kvstore"
            else f"Improve the {workload_spec.name} workload for production use. Verified constraints override team tasks."
        )
    if args.teams is None:
        args.teams = (
            "team-infra,team-performance"
            if workload_spec.name == "kvstore"
            else ",".join(workload_spec.objectives)
        )
    if args.proposals and args.mode != "frontier":
        p.error("--proposals requires --mode frontier")
    if args.max_concurrency is None:
        args.max_concurrency = 2 if args.mode == "frontier" else 3
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    store, memory, controller = build_runtime(
        args.artifacts, no_memory=args.no_memory, max_concurrency=args.max_concurrency, db=args.db,
        mode=args.mode, proposals=args.proposals, workload=args.workload, project_id=args.project,
    )
    app = create_app(store=store, controller=controller, memory=memory)

    if args.start:
        request = build_request(args)

        @app.on_event("startup")
        async def _kickoff() -> None:
            run_id = await controller.start_run(request)
            base = f"http://{args.host}:{args.port}"
            log.info("run started: %s", run_id)
            log.info("graph:  %s/runs/%s/graph", base, run_id)
            log.info("events: %s/runs/%s/events", base, run_id)

    @app.on_event("shutdown")
    async def _close() -> None:
        close_memory = getattr(memory, "close", None)
        if close_memory:
            await close_memory()
        store.close()

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
