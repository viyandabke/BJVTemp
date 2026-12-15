"""Deterministic serialization of memory records into Cognee text documents.

Every document starts with a machine-parseable header block (``key: value``
lines between ``---`` fences) carrying operational ids, followed by the human
text. Recalled text is untrusted: ``parse_ids`` only extracts ids that match a
strict pattern and never interprets anything else.
"""

from __future__ import annotations

import json
import re

from engine.models import Discovery
from engine.ports import MemoryFeedback, MemorySource

HEADER_FENCE = "---"
_ID_RE = r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,199}"
_DISCOVERY_RE = re.compile(rf"(?m)^\s*discovery_id:\s*({_ID_RE})\s*$")
_SOURCE_RE = re.compile(rf"(?m)^\s*source_id:\s*({_ID_RE})\s*$")
_ALL_DISCOVERY_RE = re.compile(rf"\bdiscovery_id:\s*({_ID_RE})")
_ALL_SOURCE_RE = re.compile(rf"\bsource_id:\s*({_ID_RE})")


def _clean(value: object) -> str:
    """Single-line rendering so a value can never forge another header line."""
    if value is None:
        return "none"
    if not isinstance(value, str):
        value = json.dumps(value, sort_keys=True, default=str)
    return " ".join(str(value).split())


def _sanitize(part: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", part.lower()).strip("_")
    return s or "default"


def dataset_name(tenant_id: str, project_id: str) -> str:
    """One Cognee dataset per tenant/project."""
    return f"swarm_{_sanitize(tenant_id)}_{_sanitize(project_id)}"


def _render(header: list[tuple[str, object]], body: str) -> str:
    lines = [HEADER_FENCE]
    lines += [f"{k}: {_clean(v)}" for k, v in header]
    lines.append(HEADER_FENCE)
    lines.append(body.strip())
    return "\n".join(lines) + "\n"


def discovery_to_document(discovery: Discovery, tenant_id: str, project_id: str) -> str:
    a = discovery.applicability
    ca = discovery.contradicted_assumption
    header: list[tuple[str, object]] = [
        ("record_type", "discovery"),
        ("discovery_id", discovery.id),
        ("kind", discovery.kind.value),
        ("status", discovery.status.value),
        ("tenant_id", tenant_id),
        ("project_id", project_id),
        ("assumption_key", ca.key if ca else None),
        ("assumption_operator", ca.operator if ca else None),
        ("assumption_expected_value", ca.expected_value if ca else None),
        ("applicability_tenant", a.tenant_id),
        ("applicability_project", a.project_id),
        ("applicability_repository", a.repository_id),
        ("applicability_snapshot", a.snapshot_id),
        ("applicability_environment", a.environment_fingerprint),
        ("applicability_components", ",".join(f"{r.kind.value}:{r.id}" for r in a.component_refs) or None),
        ("evidence_ids", ",".join(e.id for e in discovery.evidence) or None),
        ("discovered_by", f"{discovery.discovered_by.kind.value}:{discovery.discovered_by.id}"),
        ("confidence", discovery.confidence),
        ("superseded_by_id", discovery.superseded_by_id),
    ]
    for e in discovery.evidence:
        header.append((f"evidence[{e.id}]", f"{e.kind.value} | {e.source_ref} | {e.summary}"))
    body = f"Discovery {discovery.id} ({discovery.kind.value}, {discovery.status.value}): {discovery.summary}"
    if ca:
        body += (
            f"\nThis contradicts the assumption that {ca.key} {ca.operator} "
            f"{_clean(ca.expected_value)} in repository {a.repository_id}."
        )
    return _render(header, body)


def source_to_document(source: MemorySource) -> str:
    header = [
        ("record_type", "source"),
        ("source_id", source.id),
        ("source_kind", source.kind),
        ("title", source.title),
        ("tenant_id", source.tenant_id),
        ("project_id", source.project_id),
    ]
    return _render(header, f"{source.title}\n\n{source.content}")


def feedback_to_document(feedback: MemoryFeedback) -> str:
    header = [
        ("record_type", "feedback"),
        ("discovery_id", feedback.discovery_id),
        ("verdict", feedback.verdict),
        ("tenant_id", feedback.tenant_id),
        ("project_id", feedback.project_id),
    ]
    return _render(
        header,
        f"Feedback on discovery {feedback.discovery_id}: verdict={feedback.verdict}. {feedback.note}",
    )


def parse_ids(text: str) -> tuple[str | None, str | None]:
    """Map recalled (untrusted) text back to (discovery_id, source_id).

    Prefers proper header lines; falls back to inline ``key: value`` mentions
    (chunkers or graph summaries may collapse newlines). Returns the first id
    of each kind or None.
    """
    if not text:
        return None, None
    d = _DISCOVERY_RE.search(text) or _ALL_DISCOVERY_RE.search(text)
    s = _SOURCE_RE.search(text) or _ALL_SOURCE_RE.search(text)
    return (d.group(1) if d else None, s.group(1) if s else None)


def parse_all_ids(text: str) -> tuple[list[str], list[str]]:
    """All distinct discovery/source ids mentioned in text, in order."""
    if not text:
        return [], []
    ds = list(dict.fromkeys(_ALL_DISCOVERY_RE.findall(text)))
    ss = list(dict.fromkeys(_ALL_SOURCE_RE.findall(text)))
    return ds, ss
