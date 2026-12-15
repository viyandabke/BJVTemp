"""Fresh-start recall demo: a NEW process starts a NEW run that recalls prior discoveries.

Run after a first ``scripts/demo_run.py --start`` run has persisted its verified
discovery. This waits until Cognee has indexed pending writes (a fresh write is
only searchable ~15s later), then boots the live server and starts one run.
The run's ``memory.recalled`` events and the agents' first plans show whether the
prior discovery changed behavior.

    .venv/bin/python scripts/demo_fresh_recall.py               # with memory
    .venv/bin/python scripts/demo_fresh_recall.py --no-memory   # comparison (FakeMemory)

Any extra flags are forwarded to ``demo_run.py``; use a different ``--port`` if the
first server is still up.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import demo_run  # noqa: E402


async def _wait_indexed(artifacts: Path) -> None:
    from engine.memory.cognee_memory import CogneeMemory

    memory = CogneeMemory.from_env(outbox_path=artifacts / "memory_outbox.sqlite")
    print("waiting for Cognee to index pending writes...", flush=True)
    print("index status:", await memory.wait_indexed(timeout_s=120), flush=True)


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = demo_run.parse_args(argv)
    if not args.no_memory:
        asyncio.run(_wait_indexed(args.artifacts))
    if "--start" not in argv:
        argv.append("--start")
    demo_run.main(argv)


if __name__ == "__main__":
    main()
