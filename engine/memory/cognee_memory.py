"""Production MemoryPort backed by a hosted Cognee Cloud instance.

Uses cognee's own ``CloudClient`` (the same client ``cognee.serve()`` installs)
directly, so no process-global serve state is needed and each instance is
independently configurable/testable:

- writes: ``POST /api/v1/remember`` (add + cognify in one call). The cloud runs
  cognify asynchronously and answers ``status: running``; such writes return a
  ``queued`` receipt and stay in the durable outbox as ``pending_index`` until a
  ``flush()`` / ``wait_indexed()`` sees the record come back from search.
- reads: ``POST /api/v1/recall`` with ``search_type=CHUNKS`` over the
  tenant/project dataset. Chunks return the verbatim document text (~1s), so
  the operational ids in our headers survive the round trip. ``score`` is
  passed through raw from Cognee; for CHUNKS it behaves like a vector
  distance (lower = closer), and results arrive in Cognee's ranked order.

Failures never silently succeed: writes return ``status="failed"`` (and are
kept in the outbox for retry); recall returns ``degraded=True`` with the error.
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

from engine.memory.outbox import DONE, PENDING_INDEX, PENDING_WRITE, Outbox
from engine.memory.records import (
    HEADER_FENCE,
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

_DONE_STATUSES = {"completed", "complete", "success", "succeeded", "done", "finished", "already_completed"}
_FAILED_STATUSES = {"failed", "errored", "error", "cancelled"}
DEFAULT_RECALL_TYPE = "CHUNKS"


class MemoryConfigError(RuntimeError):
    """Cognee credentials/configuration missing. Message never contains secrets."""


def _load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        values[key] = val.strip().strip('"').strip("'")
    return values


def _find_dotenv(start: Path) -> Path | None:
    for d in [start, *start.parents]:
        if (d / ".env").is_file():
            return d / ".env"
    return None


def _header_marker(document: str) -> str:
    """The header block of a document; unique per record and verbatim in its first chunk."""
    lines = document.splitlines()
    end = lines.index(HEADER_FENCE, 1)
    return "\n".join(lines[1:end])


def _safe_error(exc: BaseException, secret: str) -> str:
    msg = f"{type(exc).__name__}: {exc}"
    if secret:
        msg = msg.replace(secret, "***")
    return msg[:1000]


class CogneeMemory:
    def __init__(
        self,
        service_url: str,
        api_key: str,
        outbox_path: str | Path,
        *,
        client: Any | None = None,
        recall_type: str = DEFAULT_RECALL_TYPE,
        ontology_key: str | None = None,
        ontology_path: str | Path | None = None,
    ):
        if not service_url or not api_key:
            raise MemoryConfigError("COGNEE_SERVICE_URL and COGNEE_API_KEY must both be set")
        self._api_key = api_key
        self.service_url = service_url
        self.recall_type = recall_type
        if client is None:
            from engine.memory.ontology import GroundedCloudClient

            client = GroundedCloudClient(service_url, api_key)
        self.client = client
        self.outbox = Outbox(outbox_path)
        # Ontology grounding: uploaded once, then every write passes its key.
        self.ontology_key = ontology_key
        self.ontology_path = Path(ontology_path) if ontology_path else None
        self.ontology_status = "disabled" if not ontology_key else "pending"
        self.ontology_error: str | None = None

    # ------------------------------------------------------------------ setup

    @classmethod
    def from_env(
        cls, env_file: str | Path | None = None, outbox_path: str | Path | None = None, **kwargs: Any
    ) -> "CogneeMemory":
        """Build from process env, falling back to a ``.env`` file. Never prints values."""
        path = Path(env_file) if env_file else _find_dotenv(Path.cwd())
        file_vals = _load_dotenv(path) if path else {}
        url = os.environ.get("COGNEE_SERVICE_URL") or file_vals.get("COGNEE_SERVICE_URL", "")
        key = os.environ.get("COGNEE_API_KEY") or file_vals.get("COGNEE_API_KEY", "")
        missing = [n for n, v in (("COGNEE_SERVICE_URL", url), ("COGNEE_API_KEY", key)) if not v]
        if missing:
            raise MemoryConfigError(f"missing Cognee configuration: {', '.join(missing)} (checked env and {path})")
        outbox = (
            outbox_path
            or os.environ.get("MEMORY_OUTBOX_PATH")
            or file_vals.get("MEMORY_OUTBOX_PATH")
            or Path.cwd() / ".swarm" / "memory_outbox.sqlite"
        )
        onto = (os.environ.get("COGNEE_ONTOLOGY") or file_vals.get("COGNEE_ONTOLOGY") or "on").lower()
        if onto not in ("0", "off", "false", "no"):
            from engine.memory.ontology import DEFAULT_ONTOLOGY_KEY, DEFAULT_ONTOLOGY_PATH

            kwargs.setdefault("ontology_key", DEFAULT_ONTOLOGY_KEY)
            kwargs.setdefault("ontology_path", DEFAULT_ONTOLOGY_PATH)
        return cls(url, key, outbox, **kwargs)

    async def close(self) -> None:
        close = getattr(self.client, "close", None)
        if close:
            await close()

    # ----------------------------------------------------------------- writes

    async def ingest_source(self, source: MemorySource) -> MemoryWriteReceipt:
        doc = source_to_document(source)
        return await self._write(
            dataset_name(source.tenant_id, source.project_id), f"source:{source.id}", doc, [source.id]
        )

    async def persist_discovery(
        self, discovery: Discovery, tenant_id: str, project_id: str
    ) -> MemoryWriteReceipt:
        doc = discovery_to_document(discovery, tenant_id, project_id)
        return await self._write(dataset_name(tenant_id, project_id), f"discovery:{discovery.id}", doc, [])

    async def record_feedback(self, feedback: MemoryFeedback) -> MemoryWriteReceipt:
        doc = feedback_to_document(feedback)
        ref = f"feedback:{feedback.discovery_id}:{feedback.verdict}:{abs(hash(feedback.note)) % 10**8}"
        return await self._write(dataset_name(feedback.tenant_id, feedback.project_id), ref, doc, [])

    async def ensure_ontology(self) -> bool:
        """Upload the domain ontology once (if the server lacks it). True when writes are grounded.

        A failure is recorded in ``ontology_status``/``ontology_error`` and writes continue
        ungrounded; it is never reported as grounded.
        """
        if self.ontology_status in ("active", "disabled", "failed"):
            return self.ontology_status == "active"
        try:
            existing = await self.client.list_ontologies()
            if self.ontology_key not in (existing or {}):
                if self.ontology_path is None or not self.ontology_path.is_file():
                    raise FileNotFoundError(f"ontology file not found: {self.ontology_path}")
                await self.client.upload_ontology(
                    self.ontology_key, self.ontology_path, "Swarm runtime engineering ontology"
                )
            self.ontology_status = "active"
        except Exception as exc:  # noqa: BLE001 - surfaced via ontology_status
            self.ontology_status = "failed"
            self.ontology_error = _safe_error(exc, self._api_key)
        return self.ontology_status == "active"

    async def _write(
        self, dataset: str, record_ref: str, document: str, source_ids: list[str]
    ) -> MemoryWriteReceipt:
        marker = _header_marker(document)
        # Durable first: the record exists locally before the network call.
        self.outbox.upsert(record_ref, dataset, marker, document, source_ids, PENDING_WRITE)
        started = time.perf_counter()
        try:
            grounding = {"ontology_key": [self.ontology_key]} if await self.ensure_ontology() else {}
            resp = await self.client.remember(document, dataset_name=dataset, **grounding)
        except Exception as exc:  # noqa: BLE001 - surfaced as explicit failure
            err = _safe_error(exc, self._api_key)
            self.outbox.set_state(record_ref, PENDING_WRITE, err)
            return MemoryWriteReceipt(
                status="failed",
                record_ref=record_ref,
                dataset=dataset,
                source_ids=source_ids,
                latency_ms=(time.perf_counter() - started) * 1000,
                error=err,
            )
        latency = (time.perf_counter() - started) * 1000
        status = str((resp or {}).get("status", "")).lower() if isinstance(resp, dict) else ""
        if status in _FAILED_STATUSES:
            err = f"cognee remember returned status={status}"
            self.outbox.set_state(record_ref, PENDING_WRITE, err)
            return MemoryWriteReceipt(
                status="failed", record_ref=record_ref, dataset=dataset,
                source_ids=source_ids, latency_ms=latency, error=err,
            )
        if status in _DONE_STATUSES:
            self.outbox.set_state(record_ref, DONE)
            return MemoryWriteReceipt(
                status="persisted", record_ref=record_ref, dataset=dataset,
                source_ids=source_ids, latency_ms=latency,
            )
        # Accepted but still indexing (cloud answers "running").
        self.outbox.set_state(record_ref, PENDING_INDEX)
        return MemoryWriteReceipt(
            status="queued", record_ref=record_ref, dataset=dataset,
            source_ids=source_ids, latency_ms=latency,
        )

    # ------------------------------------------------------------- outbox ops

    async def _is_indexed(self, dataset: str, marker: str) -> bool:
        try:
            results = await self.client.recall(
                marker, query_type="CHUNKS", datasets=[dataset], top_k=10
            )
        except Exception:  # noqa: BLE001 - not yet searchable (cloud answers 404/409)
            return False
        return any(marker in str(r.get("text", "")) for r in results or [] if isinstance(r, dict))

    async def flush(self) -> dict[str, int]:
        """Retry failed writes and confirm pending indexing. Returns state counts."""
        for entry in self.outbox.pending():
            if entry.state == PENDING_WRITE:
                await self._write(entry.dataset, entry.record_ref, entry.document, entry.source_ids)
            elif entry.state == PENDING_INDEX and await self._is_indexed(entry.dataset, entry.marker):
                self.outbox.set_state(entry.record_ref, DONE)
        counts: dict[str, int] = {}
        for e in self.outbox.all():
            counts[e.state] = counts.get(e.state, 0) + 1
        return counts

    async def wait_indexed(self, timeout_s: float = 180, interval_s: float = 3) -> dict[str, int]:
        """Flush until nothing is pending or the timeout elapses."""
        deadline = time.monotonic() + timeout_s
        while True:
            counts = await self.flush()
            if not (counts.get(PENDING_INDEX) or counts.get(PENDING_WRITE)) or time.monotonic() > deadline:
                return counts
            await asyncio.sleep(interval_s)

    # ------------------------------------------------------------------ reads

    async def recall(self, query: MemoryQuery) -> MemoryRecallResult:
        dataset = dataset_name(query.tenant_id, query.project_id)
        text = query.text
        if query.component_refs:
            text += " " + " ".join(f"{r.kind.value}:{r.id}" for r in query.component_refs)
        started = time.perf_counter()
        try:
            results = await self.client.recall(
                text, query_type=self.recall_type, datasets=[dataset], top_k=query.top_k
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as degraded result
            return MemoryRecallResult(
                items=[], latency_ms=(time.perf_counter() - started) * 1000,
                degraded=True, error=_safe_error(exc, self._api_key),
            )
        latency = (time.perf_counter() - started) * 1000
        items: list[RecalledItem] = []
        for r in results or []:
            if not isinstance(r, dict):
                r = {"text": str(r)}
            if r.get("dataset_name") not in (None, dataset):
                continue  # never leak another tenant/project's memory
            body = str(r.get("text") or "")
            discovery_id, source_id = parse_ids(body)
            meta = r.get("metadata") or {}
            ref = meta.get("chunk_id") or meta.get("data_id")
            items.append(
                RecalledItem(
                    text=body,
                    discovery_id=discovery_id,
                    source_id=source_id,
                    score=r.get("score") if isinstance(r.get("score"), (int, float)) else None,
                    record_ref=f"cognee:{dataset}:{ref}" if ref else None,
                )
            )
        return MemoryRecallResult(items=items[: query.top_k], latency_ms=latency)
