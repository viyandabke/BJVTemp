"""Two-phase Cognee persistence probe: `load` then (new process) `recall`.

Uses real Cognee calls against a stable dataset name. Signatures were written
for cognee's add/cognify/search API; confirm against the installed version.
Recall success is judged on returned content only, never a hard-coded answer.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

DATASET = "bjv_evals_gate"
REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES = ["architecture_contract.md", "historical_failure.md"]
QUERY = "What failure involved concurrent updates and what must batch_write guarantee?"
EXPECTED_TERMS = ("read-modify-write", "lost update", "batch_write", "atomic")


async def load() -> None:
    import cognee

    for name in SOURCES:
        text = (REPO_ROOT / "fixtures" / name).read_text()
        await cognee.add(f"[source:{name}] {text}", dataset_name=DATASET)
    await cognee.cognify(datasets=[DATASET])
    print(f"loaded {len(SOURCES)} sources into {DATASET}")


async def recall() -> None:
    import cognee

    results = await cognee.search(query_text=QUERY, datasets=[DATASET])
    text = " ".join(str(item) for item in (results or [])).lower()
    matched = [term for term in EXPECTED_TERMS if term in text]
    print(f"query={QUERY!r} results={len(results or [])} matched_terms={matched}")
    if not matched:
        raise SystemExit("fresh-process recall returned nothing relevant")


if __name__ == "__main__":
    phase = sys.argv[1] if len(sys.argv) > 1 else ""
    if phase not in {"load", "recall"}:
        raise SystemExit("usage: python -m evals.cognee_probe load|recall")
    asyncio.run(load() if phase == "load" else recall())
