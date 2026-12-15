"""Give the app its own development history: load an Entire checkpoint excerpt into Cognee, then ask about it.

    python -m scripts.checkpoint_memory load data/checkpoint_<id>.md
    # fresh process (or after a restart):
    python -m scripts.checkpoint_memory ask "Why does a claimed repair fail the candidate, and which checkpoint shows it?"

The excerpt file starts with the checkpoint ID, so recalled answers are traceable with
`entire checkpoint explain <id>`. Uses the same CogneeMemory (Cognee Cloud) and tenant/project
dataset as the runtime, so `GET /memory/recall` on the server returns it too.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from pathlib import Path

from engine.memory.cognee_memory import CogneeMemory
from engine.ports import MemoryQuery, MemorySource

ROOT = Path(__file__).resolve().parents[1]
ID_RE = re.compile(r"checkpoint\s+([0-9A-Z]{26})", re.IGNORECASE)


def _memory() -> CogneeMemory:
    return CogneeMemory.from_env(outbox_path=ROOT / "artifacts" / "memory_outbox.sqlite")


async def load(path: Path, tenant: str, project: str) -> None:
    text = path.read_text()
    match = ID_RE.search(text.splitlines()[0] if text else "")
    if not match:
        raise SystemExit(f"{path}: first line must name the Entire checkpoint ID")
    checkpoint_id = match.group(1)
    memory = _memory()
    try:
        receipt = await memory.ingest_source(MemorySource(
            id=f"entire-checkpoint-{checkpoint_id}",
            kind="note",
            title=f"Entire checkpoint {checkpoint_id}",
            content=text,
            tenant_id=tenant,
            project_id=project,
        ))
        print(f"{receipt.status}: {receipt.record_ref} -> {receipt.dataset}")
        if receipt.status == "failed":
            raise SystemExit(receipt.error)
        print("waiting for Cognee to index...", await memory.wait_indexed(timeout_s=240))
    finally:
        await memory.close()


async def ask(question: str, tenant: str, project: str) -> None:
    memory = _memory()
    try:
        result = await memory.recall(MemoryQuery(text=question, tenant_id=tenant, project_id=project, top_k=3))
    finally:
        await memory.close()
    if result.degraded:
        raise SystemExit(f"recall degraded: {result.error}")
    for item in result.items:
        print(f"--- {item.record_ref} (source {item.source_id}, score {item.score})")
        print(item.text[:1500])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["load", "ask"])
    p.add_argument("arg", help="excerpt path (load) or question (ask)")
    p.add_argument("--tenant", default="local-tenant")
    p.add_argument("--project", default="local-project")
    a = p.parse_args()
    if a.command == "load":
        asyncio.run(load(Path(a.arg), a.tenant, a.project))
    else:
        asyncio.run(ask(a.arg, a.tenant, a.project))


if __name__ == "__main__":
    main()
