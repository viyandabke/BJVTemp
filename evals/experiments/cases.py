"""Alternate cases from evaluation plan section 6, each run against real evidence.

* version_mismatch   -- verified evidence for kv-backend 1.0.0 must not touch a 2.0.0 branch
* unrelated_agent    -- an agent that does not rely on the predicate stays active
* erroneous_claim    -- a discovery whose evidence does not support its scope is rejected
* supersession       -- a verified discovery later superseded reopens exactly the work it paused
"""

from __future__ import annotations

from typing import Any

from engine.models import CandidateStatus, Discovery, DiscoveryStatus
from engine.scheduler.impact import analyze_impact

from ..api import evaluate, verify_constraint_report
from ..workload import workload_snapshot_id
from .seeded import BATCH_KEY, SCENARIO, all_candidates


async def seeded_verified_discovery() -> Discovery:
    candidates = all_candidates("cases")
    result = await evaluate(candidates["infra-1"])
    discovery = next(d for d in result.discoveries if d.contradicted_assumption.key == BATCH_KEY)
    report = await verify_constraint_report(discovery)
    if not report.verified:
        raise AssertionError(f"seeded discovery failed verification: {report.reasons}")
    return discovery.model_copy(update={"status": DiscoveryStatus.VERIFIED})


def _active(candidates: dict) -> list:
    return [c.model_copy(update={"status": CandidateStatus.EXPLORING}) for c in candidates.values()]


async def version_mismatch(discovery: Discovery) -> dict[str, Any]:
    candidates = all_candidates("cases-version")
    perf = candidates["perf-1"]
    v2_scope = perf.assumptions[0].applicability.model_copy(update={"dependency_versions": {"kv-backend": "2.0.0"}})
    perf_v2 = perf.model_copy(update={"id": "perf-1-on-v2", "status": CandidateStatus.EXPLORING,
                                      "assumptions": [perf.assumptions[0].model_copy(update={"applicability": v2_scope})]})
    impact = analyze_impact([perf_v2], discovery)
    claimed_for_v2 = discovery.model_copy(update={"applicability": discovery.applicability.model_copy(
        update={"dependency_versions": {"kv-backend": "2.0.0"}})})
    report = await verify_constraint_report(claimed_for_v2)
    return {"case": "version_mismatch", "impacted": impact.direct_candidate_ids,
            "v2_claim_verified": report.verified, "reason": report.reasons[-1],
            "passed": not impact.direct_candidate_ids and not report.verified}


async def unrelated_agent(discovery: Discovery) -> dict[str, Any]:
    impact = analyze_impact(_active(all_candidates("cases-unrelated")), discovery)
    affected = set(impact.direct_candidate_ids) | set(impact.downstream_candidate_ids)
    unrelated = [s.candidate_id for w in SCENARIO if w.id == "sec-indep" for s in w.strategies]
    return {"case": "unrelated_agent", "affected": sorted(affected), "unrelated": unrelated,
            "passed": not (set(unrelated) & affected) and {"perf-1", "sec-1"} <= affected}


async def erroneous_claim(discovery: Discovery) -> dict[str, Any]:
    wrong = discovery.model_copy(update={
        "status": DiscoveryStatus.PROPOSED,
        "applicability": discovery.applicability.model_copy(update={"snapshot_id": workload_snapshot_id("fixed")}),
    })
    report = await verify_constraint_report(wrong)
    return {"case": "erroneous_claim", "verified": report.verified, "reason": report.reasons[-1],
            "passed": not report.verified}


async def supersession(discovery: Discovery) -> dict[str, Any]:
    """Pause on a verified discovery, then supersede it and reopen only what it alone paused."""

    candidates = {c.id: c for c in _active(all_candidates("cases-supersede"))}
    impact = analyze_impact(list(candidates.values()), discovery)
    paused_by = {cid: {discovery.id} for cid in impact.direct_candidate_ids + impact.downstream_candidate_ids}
    for cid in paused_by:
        candidates[cid] = candidates[cid].model_copy(update={"status": CandidateStatus.PAUSED})
    superseded = discovery.model_copy(update={"status": DiscoveryStatus.SUPERSEDED,
                                              "superseded_by_id": "discovery:human-correction"})
    still_valid = (await verify_constraint_report(superseded)).verified
    reopened = []
    for cid, reasons in paused_by.items():
        reasons.discard(superseded.id)
        if not reasons:
            candidates[cid] = candidates[cid].model_copy(update={"status": CandidateStatus.QUEUED})
            reopened.append(cid)
    reassess = analyze_impact(list(candidates.values()), superseded)
    return {"case": "supersession", "paused": sorted(paused_by), "reopened": sorted(reopened),
            "superseded_still_verifies": still_valid, "superseded_impacts": reassess.direct_candidate_ids,
            "passed": sorted(reopened) == sorted(paused_by) and not still_valid and not reassess.direct_candidate_ids}


async def run_all_cases() -> list[dict[str, Any]]:
    discovery = await seeded_verified_discovery()
    return [await case(discovery) for case in (version_mismatch, unrelated_agent, erroneous_claim, supersession)]
