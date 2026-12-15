"""Deterministic in-memory MemoryPort for unit tests ONLY.

Every recall result is ``degraded=True`` so it can never pass for real memory.
"""

from __future__ import annotations

import re

from engine.memory.records import (
    dataset_name,
    discovery_to_document,
    feedback_to_document,
    parse_ids,
    source_to_document,
)
from engine.models import Discovery
from engine.ports import (
    MemoryFeedback,
    MemoryQuery,
    MemoryRecallResult,
    MemorySource,
    MemoryWriteReceipt,
    RecalledItem,
)

_WORD = re.compile(r"[a-z0-9_]+")
_STOP = {"the", "a", "an", "is", "are", "in", "of", "to", "and", "or", "it", "be", "for", "on", "what", "does"}


def _tokens(text: str) -> set[str]:
    out: set[str] = set()
    for tok in _WORD.findall(text.lower()):
        if tok in _STOP:
            continue
        out.add(tok)
        out.update(p for p in tok.split("_") if p and p not in _STOP)
    return out


class FakeMemory:
    DEGRADED_NOTE = "FakeMemory: deterministic test double, not Cognee"

    def __init__(self) -> None:
        self.docs: dict[str, list[tuple[str, str]]] = {}

    def _put(self, dataset: str, ref: str, doc: str, source_ids: list[str]) -> MemoryWriteReceipt:
        bucket = self.docs.setdefault(dataset, [])
        bucket[:] = [(r, d) for r, d in bucket if r != ref] + [(ref, doc)]
        return MemoryWriteReceipt(status="persisted", record_ref=ref, dataset=dataset, source_ids=source_ids)

    async def ingest_source(self, source: MemorySource) -> MemoryWriteReceipt:
        return self._put(
            dataset_name(source.tenant_id, source.project_id), f"source:{source.id}",
            source_to_document(source), [source.id],
        )

    async def persist_discovery(self, discovery: Discovery, tenant_id: str, project_id: str) -> MemoryWriteReceipt:
        return self._put(
            dataset_name(tenant_id, project_id), f"discovery:{discovery.id}",
            discovery_to_document(discovery, tenant_id, project_id), [],
        )

    async def record_feedback(self, feedback: MemoryFeedback) -> MemoryWriteReceipt:
        ref = f"feedback:{feedback.discovery_id}:{feedback.verdict}:{len(self.docs)}"
        return self._put(dataset_name(feedback.tenant_id, feedback.project_id), ref, feedback_to_document(feedback), [])

    async def recall(self, query: MemoryQuery) -> MemoryRecallResult:
        q = _tokens(query.text)
        scored = []
        for i, (ref, doc) in enumerate(self.docs.get(dataset_name(query.tenant_id, query.project_id), [])):
            overlap = len(q & _tokens(doc))
            if overlap:
                scored.append((-overlap, i, ref, doc, overlap))
        scored.sort()
        items = []
        for _, _, ref, doc, overlap in scored[: query.top_k]:
            d, s = parse_ids(doc)
            items.append(RecalledItem(text=doc, discovery_id=d, source_id=s, score=float(overlap), record_ref=ref))
        return MemoryRecallResult(items=items, latency_ms=0.0, degraded=True, error=self.DEGRADED_NOTE)
