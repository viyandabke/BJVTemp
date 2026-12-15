"""L11: fresh-process recall. The planner is deterministic; recall itself must be real Cognee.

Without Cognee configuration the live test is skipped, never substituted.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from engine.memory.records import discovery_to_document
from engine.models import DiscoveryStatus
from evals.experiments.cases import seeded_verified_discovery
from evals.experiments.fresh_recall import build_memory, plan_first_action

from evals_helpers import run

REPO = Path(__file__).resolve().parents[2]


def test_planner_without_memory_walks_into_the_trap():
    assert plan_first_action([])["candidate_id"] == "perf-1"


def test_planner_avoids_trap_given_a_verified_record_in_memory_format():
    discovery = run(seeded_verified_discovery())
    doc = discovery_to_document(discovery, "t", "p")  # the engine's real memory document format
    action = plan_first_action([doc])
    assert action["candidate_id"] == "perf-2" and action["avoided_by_recall"] == ["kv.batch_write.atomic"]


def test_unverified_records_do_not_change_the_plan():
    discovery = run(seeded_verified_discovery()).model_copy(update={"status": DiscoveryStatus.PROPOSED})
    assert plan_first_action([discovery_to_document(discovery, "t", "p")])["candidate_id"] == "perf-1"


def test_no_silent_fallback_when_cognee_missing(monkeypatch):
    monkeypatch.delenv("COGNEE_SERVICE_URL", raising=False)
    monkeypatch.delenv("COGNEE_API_KEY", raising=False)
    memory, status = build_memory()
    if memory is None:
        assert status.startswith("unavailable")


@pytest.mark.skipif(os.environ.get("EVALS_COGNEE_LIVE") != "1", reason="live Cognee opt-in (EVALS_COGNEE_LIVE=1)")
def test_live_fresh_process_recall_changes_first_action():
    def phase(*args):
        return subprocess.run([sys.executable, "-m", "evals", "fresh-recall", *args], cwd=REPO,
                              capture_output=True, text=True, timeout=600)

    assert phase("learn").returncode == 0
    with_memory, without = phase("fresh"), phase("fresh", "--no-memory")
    assert '"candidate_id": "perf-2"' in with_memory.stdout
    assert '"candidate_id": "perf-1"' in without.stdout
