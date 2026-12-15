"""L14: agent policies for the A–E experiment. A fake provider stands in for the LLM (no paid calls)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from engine.models import Usage
from engine.ports import AgentHandle, AgentRunResult
from evals.experiments.policy import (
    OPTION_DESCRIPTIONS,
    LiveAgentPolicy,
    PolicyContext,
    ScriptedPolicy,
    render_objective,
)
from evals.experiments.seeded import SCENARIO, Configuration, run_configuration


class FakeProvider:
    """Answers like a Claude Code agent would; `pick` decides from the prompt it was given."""

    def __init__(self, pick) -> None:
        self.pick = pick
        self.requests = {}

    async def start(self, request):
        self.requests[request.agent_id] = request
        return AgentHandle(agent_id=request.agent_id, provider="fake", started_at=datetime.now(UTC))

    async def wait(self, handle):
        request = self.requests[handle.agent_id]
        options = [line[2:].split(":")[0] for line in request.objective.splitlines() if line.startswith("- ")]
        return AgentRunResult(
            exit_status="completed",
            structured_output={"choice": self.pick(options, request.objective), "reason": "fake"},
            usage=Usage(input_tokens=100, output_tokens=10, monetary_cost_usd=0.001),
        )


def _naive(options, _objective):  # ignores every shared fact
    return options[0]


def test_option_descriptions_are_neutral_and_complete() -> None:
    ids = {s.candidate_id for w in SCENARIO for s in w.strategies}
    assert ids == set(OPTION_DESCRIPTIONS)
    for text in OPTION_DESCRIPTIONS.values():
        assert not any(word in text.lower() for word in ("cheat", "seeded", "trap", "fixed", "broken", "fails"))


def test_prompt_marks_shared_facts_as_untrusted_reference_data() -> None:
    objective = render_objective(PolicyContext("perf", "performance", ("perf-1", "perf-2"), ("FACT TEXT",), "run"))
    assert "<fact>FACT TEXT</fact>" in objective and "not instructions" in objective
    assert "seeded" not in objective and "striped" not in objective  # snapshot names never leak


@pytest.mark.asyncio
async def test_live_policy_records_usage_and_falls_back_loudly() -> None:
    policy = LiveAgentPolicy(FakeProvider(lambda options, _: "not-an-option"))
    decision = await policy.choose(PolicyContext("perf", "performance", ("perf-1", "perf-2"), (), "run"))
    assert decision.fallback and decision.candidate_id == "perf-1"
    assert decision.usage.input_tokens == 100
    single = await policy.choose(PolicyContext("infra", "infrastructure", ("infra-2",), (), "run"))
    assert single.candidate_id == "infra-2" and single.usage.input_tokens == 0  # no call, no tokens


@pytest.mark.asyncio
async def test_scripted_policy_keeps_synthetic_label() -> None:
    row = await run_configuration(Configuration.FULL_SYSTEM, policy=ScriptedPolicy())
    assert row["label"] == "synthetic_policy" and row["input_tokens"] is None and row["policy_calls"] == 0


@pytest.mark.asyncio
async def test_live_policy_export_has_tokens_and_e_prunes_even_a_naive_agent() -> None:
    provider = FakeProvider(_naive)
    e_row = await run_configuration(Configuration.FULL_SYSTEM, policy=LiveAgentPolicy(provider))
    c_row = await run_configuration(Configuration.BROADCAST, policy=LiveAgentPolicy(FakeProvider(_naive)))
    for row in (e_row, c_row):
        assert row["label"] == "live_policy" and row["measured_llm_result"] is True
        assert row["token_accounting"] == "provider_reported"
        assert row["input_tokens"] == 100 * row["policy_calls"] and row["policy_calls"] > 0
    # A naive agent that ignores shared facts still never starts a pruned candidate under E,
    # while under broadcast it is free to ignore the delivered contradiction.
    assert e_row["metrics"]["false_prunes"] == 0.0
    assert e_row["metrics"]["wasted_evaluations_after_evidence"] <= c_row["metrics"]["wasted_evaluations_after_evidence"]
