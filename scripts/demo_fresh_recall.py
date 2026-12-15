"""Fresh-start recall demo: a NEW process runs a NEW run that recalls prior discoveries.

Run after a first ``scripts/demo_run.py --start`` run has persisted its verified
discovery. It waits until Cognee has indexed pending writes (a fresh write is only
searchable ~15s later), prints what recall returns before the run, then runs to
completion headless and prints each agent's first output so you can see whether the
plan changed. Events go to the same event DB as ``demo_run.py`` (default
``artifacts/events.sqlite``), so ``GET /runs/{id}/graph`` on a running server shows it.

    .venv/bin/python scripts/demo_fresh_recall.py               # Cognee recall
    .venv/bin/python scripts/demo_fresh_recall.py --no-memory   # comparison (degraded FakeMemory)

Accepts the same flags as ``demo_run.py`` (``--teams``, ``--turn-limit``, ...) plus ``--timeout``.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.models import ResourceKind, ResourceRef  # noqa: E402
from engine.ports import MemoryQuery  # noqa: E402
from scripts import demo_run  # noqa: E402

async def run(args, timeout: float) -> int:
    store, memory, controller = demo_run.build_runtime(
        args.artifacts, no_memory=args.no_memory, max_concurrency=args.max_concurrency, db=args.db,
        mode=args.mode, proposals=args.proposals, workload=args.workload, project_id=args.project,
    )
    try:
        if args.no_memory:
            print("mode=NO MEMORY (explicit degraded FakeMemory comparison)")
        else:
            print("mode=COGNEE FRESH RECALL; waiting for pending writes to index...", flush=True)
            print("index status:", await memory.wait_indexed(timeout_s=120), flush=True)
        recall = await memory.recall(
            MemoryQuery(
                text="atomic batch_write lost update concurrency",
                tenant_id="local-tenant",
                project_id=args.project,
                component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id="kvstore.batch_write")],
            )
        )
        print(f"pre-run recalled_items={len(recall.items)} degraded={recall.degraded}")
        for item in recall.items:
            print(f"  recalled discovery={item.discovery_id or 'none'} score={item.score} (lower = closer)")

        run_id = await controller.start_run(demo_run.build_request(args))
        print(f"run_id={run_id} started; waiting up to {timeout:.0f}s", flush=True)
        await controller.wait_for_run(run_id, timeout=timeout)
        events = await store.list(run_id)
        seen: set[str] = set()
        for event in events:
            if event.type in {"memory.recalled", "constraint.verified", "knowledge.transferred", "agent.paused",
                              "agent.replanned", "evaluation.completed", "run.completed",
                              "candidate.created", "frontier.pruned", "impact.analyzed"}:
                print(f"{event.sequence:>4} {event.type} {event.payload.model_dump_json()[:220]}")
            if (
                event.type == "agent.output"
                and event.payload.agent_id not in seen
                and not event.payload.redacted_preview.startswith("init ")
            ):
                seen.add(event.payload.agent_id)
                print(f"first_output agent={event.payload.agent_id} preview={event.payload.redacted_preview}")
        print(f"mode={args.mode} proposals={'scripted: ' + str(args.proposals) if args.proposals else 'live agents'}")
        print(f"run_id={run_id} events={len(events)} synthetic=false")
    finally:
        close_memory = getattr(memory, "close", None)
        if close_memory:
            await close_memory()
        store.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    timeout = 300.0
    if "--timeout" in argv:
        i = argv.index("--timeout")
        timeout = float(argv[i + 1])
        del argv[i : i + 2]
    # Same objective and team tasks as the first run: only memory differs.
    return asyncio.run(run(demo_run.parse_args(argv), timeout))


if __name__ == "__main__":
    raise SystemExit(main())
