"""Rebuildable, frontend-friendly graph projection over the event log."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from engine.models import RuntimeEvent


def _val(value: Any) -> Any:
    return getattr(value, "value", value)


def project_graph(events: Iterable[RuntimeEvent]) -> dict[str, Any]:
    run: dict[str, Any] = {"id": None, "status": "created", "goal_id": None, "team_ids": []}
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[str, dict[str, Any]] = {}
    discoveries: dict[str, dict[str, Any]] = {}
    agents: dict[str, dict[str, Any]] = {}
    last_sequence = 0
    synthetic = False
    event_count = 0

    def node(cid: str) -> dict[str, Any]:
        return nodes.setdefault(
            cid,
            {"id": cid, "team_id": None, "status": "proposed", "parent_ids": [], "snapshot_id": None},
        )

    def edge(kind: str, source: str, target: str, relation: str, discovery_id: str | None = None) -> None:
        key = f"{kind}:{relation}:{source}->{target}"
        edges.setdefault(
            key,
            {
                "id": key,
                "kind": kind,
                "relation": relation,
                "source": source,
                "target": target,
                "discovery_id": discovery_id,
            },
        )

    def ancestry(child: str, parents: list[str]) -> None:
        for parent in parents:
            edge("ancestry", parent, child, "parent")

    for event in events:
        event_count += 1
        last_sequence = max(last_sequence, event.sequence)
        synthetic = synthetic or event.synthetic
        run["id"] = event.run_id
        p = event.payload
        match event.type:
            case "run.started":
                run.update(status="running", goal_id=p.goal_id, team_ids=list(p.team_ids))
            case "run.completed":
                run.update(
                    status=_val(p.status),
                    accepted_candidate_id=p.accepted_candidate_id,
                    summary=p.summary,
                )
            case "candidate.created":
                n = node(p.candidate_id)
                n.update(
                    team_id=p.team_id,
                    status=_val(p.status),
                    parent_ids=list(p.parent_ids),
                    snapshot_id=p.snapshot_id,
                    strategy=p.strategy,
                    assumption_keys=list(p.assumption_keys),
                    hypotheses=list(p.hypotheses),
                )
                ancestry(p.candidate_id, p.parent_ids)
            case "candidate.fused":
                n = node(p.candidate_id)
                n.update(parent_ids=list(p.parent_ids), snapshot_id=p.snapshot_id, fused=True)
                ancestry(p.candidate_id, p.parent_ids)
            case "candidate.status_changed":
                node(p.candidate_id)["status"] = _val(p.new_status)
            case "frontier.pruned":
                for cid in p.candidate_ids:
                    node(cid)["status"] = "pruned"
                    edge("causal", p.discovery_id, cid, "pruned", p.discovery_id)
            case "agent.started":
                agents[p.agent_id] = {
                    "id": p.agent_id,
                    "candidate_id": p.candidate_id,
                    "status": "running",
                    "provider": p.provider,
                    "model": p.model,
                }
            case "agent.leased":
                agents.setdefault(p.agent_id, {"id": p.agent_id})
                agents[p.agent_id].update(candidate_id=p.candidate_id, status="leased")
            case "agent.paused":
                agents.setdefault(p.agent_id, {"id": p.agent_id})
                agents[p.agent_id].update(candidate_id=p.candidate_id, status="paused")
            case "agent.replanned":
                agents.setdefault(p.agent_id, {"id": p.agent_id})
                agents[p.agent_id].update(candidate_id=p.new_candidate_id, status="replanned")
                node(p.new_candidate_id)
                for did in p.triggering_discovery_ids:
                    edge("causal", did, p.new_candidate_id, "replanned", did)
            case "discovery.learned":
                d = p.discovery
                discoveries[d.id] = {
                    "id": d.id,
                    "kind": _val(d.kind),
                    "status": _val(d.status),
                    "summary": d.summary,
                }
            case "discovery.status_changed":
                discoveries.setdefault(p.discovery_id, {"id": p.discovery_id})
                discoveries[p.discovery_id]["status"] = _val(p.new_status)
            case "constraint.verified":
                discoveries.setdefault(p.discovery_id, {"id": p.discovery_id})
                discoveries[p.discovery_id]["verified"] = True
            case "impact.analyzed":
                for cid in p.direct_candidate_ids:
                    edge("causal", p.discovery_id, cid, "direct_impact", p.discovery_id)
                for cid in p.downstream_candidate_ids:
                    edge("causal", p.discovery_id, cid, "downstream_impact", p.discovery_id)
            case "knowledge.transferred":
                edge(
                    "causal",
                    p.discovery_id,
                    p.destination_candidate_id,
                    "knowledge_transferred",
                    p.discovery_id,
                )
            case _:
                pass

    return {
        "run": run,
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
        "discoveries": list(discoveries.values()),
        "agents": list(agents.values()),
        "last_sequence": last_sequence,
        "event_count": event_count,
        "synthetic": synthetic,
    }
