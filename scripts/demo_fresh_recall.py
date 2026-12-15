"""Run a fresh process with prior Cognee recall, or an explicit no-memory comparison."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.models import ResourceKind, ResourceRef
from engine.ports import MemoryQuery, StartRunRequest
from scripts.demo_run import build_runtime


async def run(args: argparse.Namespace) -> int:
    store, memory, controller = build_runtime(args.artifacts, no_memory=args.no_memory)
    mode = "NO MEMORY (explicit degraded FakeMemory comparison)" if args.no_memory else "COGNEE FRESH RECALL"
    print(f"mode={mode}")
    recall = await memory.recall(
        MemoryQuery(
            text="atomic batch_write lost update concurrency",
            tenant_id="local-tenant",
            project_id="local-project",
            component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id="kvstore.batch_write")],
        )
    )
    print(f"pre-run recalled_items={len(recall.items)} degraded={recall.degraded}")
    for item in recall.items:
        print(f"recalled discovery={item.discovery_id or 'none'} ref={item.record_ref or 'none'}")

    run_id = await controller.start_run(
        StartRunRequest(objective="Plan first, then repair the KV store without relying on atomic batch_write")
    )
    await controller.wait_for_run(run_id, timeout=args.timeout)
    events = await store.list(run_id)
    first_outputs: set[str] = set()
    for event in events:
        if event.type == "agent.output" and event.payload.agent_id not in first_outputs:
            first_outputs.add(event.payload.agent_id)
            print(f"first_output agent={event.payload.agent_id} preview={event.payload.redacted_preview}")
    print(f"run_id={run_id} events={len(events)} synthetic=false")

    close_memory = getattr(memory, "close", None)
    if close_memory:
        await close_memory()
    store.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-memory", action="store_true")
    parser.add_argument("--artifacts", type=Path, default=Path("artifacts/fresh-recall"))
    parser.add_argument("--timeout", type=float, default=300)
    return asyncio.run(run(parser.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
