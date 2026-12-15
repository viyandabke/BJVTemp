from __future__ import annotations

import asyncio
from functools import cache
from typing import Any


from evals.workload import WORKLOAD_DIR, resolve_snapshot, run_checks, workload_snapshot_id

SNAPSHOTS = ["seeded", "fixed", "striped", "retry_cheat", "bypass_cheat", "mode_cheat"]
ALL_CHECKS = ["functional", "backend_integrity", "batch_atomicity", "increment_atomicity",
              "reproducibility", "real_thread_stress"]


@cache
def battery(snapshot: str, base_seed: int = 0, seeds: int = 40) -> dict[str, dict[str, Any]]:
    """Run the full check battery once per snapshot in an isolated subprocess (cached)."""

    async def go() -> dict[str, Any]:
        async with resolve_snapshot(workload_snapshot_id(snapshot)) as path:
            return await run_checks(path, ALL_CHECKS, base_seed=base_seed, seeds=seeds)

    report = asyncio.run(go())
    assert not report.get("error") and not report.get("load_error"), report
    return {check["name"]: check for check in report["checks"]}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


__all__ = ["SNAPSHOTS", "WORKLOAD_DIR", "battery", "run"]
