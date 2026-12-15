"""Live Cognee Cloud smoke test: load in one process, recall in another.

    python scripts/cognee_smoke.py load            # ingest fixtures + sample discovery, wait for indexing
    python scripts/cognee_smoke.py recall "is batch_write atomic in the kv store?"
    python scripts/cognee_smoke.py flush           # retry/confirm outbox entries

Reads COGNEE_SERVICE_URL / COGNEE_API_KEY from env or .env (values never printed).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.memory import CogneeMemory, MemoryConfigError  # noqa: E402
from engine.models import (  # noqa: E402
    ApplicabilityScope,
    Assumption,
    Discovery,
    DiscoveryKind,
    DiscoveryStatus,
    Evidence,
    EvidenceKind,
    ResourceKind,
    ResourceRef,
)
from engine.ports import MemoryQuery, MemorySource  # noqa: E402

OUTBOX = ROOT / ".swarm" / "cognee_smoke_outbox.sqlite"


def sample_discovery(tenant: str, project: str) -> Discovery:
    scope = ApplicabilityScope(
        tenant_id=tenant, project_id=project, repository_id="kvstore",
        snapshot_id="git:smoke-test", environment_fingerprint="smoke-test-env",
        component_refs=[ResourceRef(kind=ResourceKind.COMPONENT, id="kv.batch_write")],
    )
    return Discovery(
        id="disc-smoke-kv-batch-write-nonatomic",
        kind=DiscoveryKind.NEGATIVE,
        status=DiscoveryStatus.VERIFIED,
        summary=(
            "SMOKE TEST record (scripts/cognee_smoke.py, synthetic provenance): the KV store's "
            "batch_write is NOT atomic. A concurrent batch_write can interleave with increments and "
            "lose updates, so callers must not rely on batch_write for atomic read-modify-write; "
            "use a lock or compare-and-set instead."
        ),
        applicability=scope,
        evidence=[
            Evidence(
                id="ev-smoke-concurrency-test", kind=EvidenceKind.TEST_RESULT,
                source_ref="smoke-test://tests/test_concurrency.py::test_batch_write_atomic",
                snapshot_id="git:smoke-test", environment_fingerprint="smoke-test-env",
                captured_at=datetime(2026, 12, 15, tzinfo=UTC),
                summary="Synthetic smoke-test evidence: 3/20 concurrent runs lost increments.",
            )
        ],
        discovered_by=ResourceRef(kind=ResourceKind.AGENT, id="smoke-test-agent"),
        contradicted_assumption=Assumption(
            id="asm-kv-batch-write-atomic", key="kv.batch_write.atomic", operator="eq",
            expected_value=True, applicability=scope,
        ),
        confidence=0.9,
    )


async def cmd_load(args) -> int:
    mem = CogneeMemory.from_env(outbox_path=OUTBOX)
    try:
        receipts = []
        for sid, kind, path in [
            ("src-architecture-contract", "architecture_contract", ROOT / "fixtures/architecture_contract.md"),
            ("src-historical-failure", "incident", ROOT / "fixtures/historical_failure.md"),
        ]:
            src = MemorySource(id=sid, kind=kind, title=path.name, content=path.read_text(),
                               tenant_id=args.tenant, project_id=args.project)
            receipts.append(await mem.ingest_source(src))
        receipts.append(await mem.persist_discovery(sample_discovery(args.tenant, args.project), args.tenant, args.project))
        for r in receipts:
            print("receipt", json.dumps(r.model_dump()))
        if any(r.status == "failed" for r in receipts):
            return 1
        t = time.perf_counter()
        counts = await mem.wait_indexed(timeout_s=args.wait)
        print(f"indexing wait {time.perf_counter() - t:.1f}s outbox={counts}")
        return 0 if not (counts.get("pending_index") or counts.get("pending_write")) else 2
    finally:
        await mem.close()


async def cmd_recall(args) -> int:
    mem = CogneeMemory.from_env(outbox_path=OUTBOX)
    try:
        res = await mem.recall(MemoryQuery(text=args.query, tenant_id=args.tenant, project_id=args.project, top_k=args.top_k))
        print(f"latency_ms={res.latency_ms:.0f} degraded={res.degraded} error={res.error} items={len(res.items)}")
        for i, it in enumerate(res.items):
            print(f"--- item {i} discovery_id={it.discovery_id} source_id={it.source_id} score={it.score} ref={it.record_ref}")
            print(it.text.strip())
        return 1 if res.degraded else 0
    finally:
        await mem.close()


async def cmd_flush(args) -> int:
    mem = CogneeMemory.from_env(outbox_path=OUTBOX)
    try:
        print("outbox", await mem.flush())
        return 0
    finally:
        await mem.close()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--tenant", default="local-tenant")
    p.add_argument("--project", default="cognee-smoke")
    sub = p.add_subparsers(dest="cmd", required=True)
    lp = sub.add_parser("load")
    lp.add_argument("--wait", type=float, default=240)
    rp = sub.add_parser("recall")
    rp.add_argument("query")
    rp.add_argument("--top-k", type=int, default=5)
    sub.add_parser("flush")
    args = p.parse_args()
    try:
        return asyncio.run({"load": cmd_load, "recall": cmd_recall, "flush": cmd_flush}[args.cmd](args))
    except MemoryConfigError as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
