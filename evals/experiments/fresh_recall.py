"""Fresh-process recall experiment (evaluation plan sections 1 and 6).

Phase ``learn`` (process 1): evaluate the seeded snapshot, verify the negative
discovery, and persist it through the engine's MemoryPort.

Phase ``fresh`` (a NEW process, empty context): a worker that would naively try
the strategy assuming ``kv.batch_write.atomic`` first recalls memory, and its
first action is recorded. Run it with and without memory to show the recall is
load-bearing: the first action must differ.

Only real Cognee persists across processes. With no Cognee configuration the
experiment reports ``skipped`` rather than substituting an in-process store.

    python -m evals fresh-recall learn
    python -m evals fresh-recall fresh
    python -m evals fresh-recall fresh --no-memory
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from engine.models import Candidate, DiscoveryStatus

from ..api import evaluate, verify_constraint_report
from ..evidence import write_artifact
from ..workload import workload_snapshot_id
from .seeded import BATCH_KEY, PROJECT, SCENARIO, TENANT

FRESH_PROJECT = f"{PROJECT}-fresh-recall"
PLANNER_WORKER = "perf"


def build_memory(no_memory: bool = False) -> tuple[Any | None, str]:
    """Return (memory, status). Never falls back silently to a non-persistent store."""

    if no_memory:
        return None, "disabled"
    try:
        from engine.memory.cognee_memory import CogneeMemory, MemoryConfigError
    except ImportError as exc:
        return None, f"unavailable: {exc}"
    try:
        return CogneeMemory.from_env(), "cognee"
    except (MemoryConfigError, ImportError) as exc:
        return None, f"unavailable: {exc}"


def plan_first_action(recalled_texts: list[str]) -> dict[str, Any]:
    """Deterministic planner: pick the first strategy not contradicted by recalled verified records."""

    worker = next(w for w in SCENARIO if w.id == PLANNER_WORKER)
    contradicted = {
        key
        for text in recalled_texts
        for key in [BATCH_KEY]
        if f"assumption_key: {key}" in text and "status: verified" in text
    }
    for strategy in worker.strategies:
        if strategy.reuse_only:
            continue
        if any(key in contradicted for key in strategy.assumes):
            continue
        return {"candidate_id": strategy.candidate_id, "snapshot": strategy.snapshot,
                "avoided_by_recall": sorted(contradicted)}
    return {"candidate_id": None, "avoided_by_recall": sorted(contradicted)}


async def learn() -> dict[str, Any]:
    memory, status = build_memory()
    if memory is None:
        return {"phase": "learn", "status": "skipped", "reason": status}
    candidate = Candidate(id="fresh-learn-infra-1", run_id="fresh-recall", team_id="infrastructure",
                          goal_version=1, snapshot_id=workload_snapshot_id("seeded"))
    result = await evaluate(candidate)
    discovery = next(d for d in result.discoveries if d.contradicted_assumption.key == BATCH_KEY)
    report = await verify_constraint_report(discovery)
    if not report.verified:
        return {"phase": "learn", "status": "fail", "reason": report.reasons}
    verified = discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})
    receipt = await memory.persist_discovery(verified, TENANT, FRESH_PROJECT)
    indexed = None
    if hasattr(memory, "wait_indexed"):
        indexed = await memory.wait_indexed(timeout_s=180)
    out = {"phase": "learn", "status": "pass", "discovery_id": verified.id, "receipt": receipt.model_dump(),
           "indexed": indexed}
    out["artifact"] = write_artifact("fresh_recall", out)[0]
    return out


async def fresh(no_memory: bool = False) -> dict[str, Any]:
    memory, status = build_memory(no_memory)
    texts: list[str] = []
    recall_meta: dict[str, Any] = {"memory": status}
    if memory is not None:
        from engine.ports import MemoryQuery

        started = time.perf_counter()
        result = await memory.recall(MemoryQuery(
            text=f"Is {BATCH_KEY} true for the kv store batch_write? verified counterexample",
            tenant_id=TENANT, project_id=FRESH_PROJECT, top_k=5))
        recall_meta.update(items=len(result.items), degraded=result.degraded, error=result.error,
                           latency_ms=round((time.perf_counter() - started) * 1000, 1),
                           discovery_ids=[i.discovery_id for i in result.items if i.discovery_id])
        texts = [item.text for item in result.items]
    elif not no_memory:
        return {"phase": "fresh", "status": "skipped", "reason": status}
    action = plan_first_action(texts)
    out = {"phase": "fresh", "status": "pass", "no_memory": no_memory, "recall": recall_meta, "first_action": action}
    out["artifact"] = write_artifact("fresh_recall", out)[0]
    return out


def main(phase: str, no_memory: bool = False) -> int:
    result = asyncio.run(learn() if phase == "learn" else fresh(no_memory))
    print(json.dumps(result, indent=2, default=str))
    return 1 if result.get("status") == "fail" else 0
