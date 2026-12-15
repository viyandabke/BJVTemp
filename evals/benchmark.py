"""Benchmark entry points over the seeded A-E experiment (see evals/experiments/seeded.py).

``run_benchmark`` keeps the brief's interface and returns the canonical
``BenchmarkResult`` for the three conditions in the shared contract:

    independent          -> B_independent_swarm
    shared_memory_dump   -> C_broadcast_memory
    targeted_propagation -> E_full_system

Configurations A (single agent), D (retrieval-only) and E-minus-pruning have no
canonical ``BenchmarkCondition`` yet (contract change request in
docs/evals/README.md); ``run_experiment`` covers every configuration and writes
the plan's JSON export for each run.

The default agent policy is scripted (``synthetic_policy``). Every evaluation
and verification is real; the policy's savings are partly by construction and
must not be presented as measured LLM-agent results.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.models import BenchmarkCondition, BenchmarkResult, Budget

from .evidence import artifact_root, sha256_bytes
from .experiments.seeded import SCENARIO, Configuration, run_configuration

CONDITION_TO_CONFIGURATION = {
    BenchmarkCondition.INDEPENDENT: Configuration.INDEPENDENT,
    BenchmarkCondition.SHARED_MEMORY_DUMP: Configuration.BROADCAST,
    BenchmarkCondition.TARGETED_PROPAGATION: Configuration.FULL_SYSTEM,
}

LIMITATIONS = [
    "synthetic_policy: scripted workers walk a disclosed strategy list; savings are partly by construction.",
    "Evaluations, verifications, impact analysis and the ground-truth oracle are real executions of the "
    "seeded, disclosed concurrent_kv workload.",
    "No LLM tokens or monetary cost are measured (exported as null); agent_steps and context_chars are proxies.",
    "Worker start ticks are staggered (infra 0, sec-indep 0, perf 1, sec-dep 1) and disclosed.",
    "Memory for C/D/E defaults to the engine FakeMemory (degraded, in-process) unless a MemoryPort is supplied.",
]


class BenchmarkConfig(BaseModel):
    """Evals-local configuration (not a shared contract)."""

    model_config = ConfigDict(extra="forbid")

    condition: BenchmarkCondition
    sample_size: int = Field(default=1, ge=1)
    per_team_evaluation_limit: int = Field(default=2, ge=1)
    agent_policy: Literal["scripted"] = "scripted"


def write_export(rows: list[dict[str, Any]], name: str = "experiment") -> tuple[str, str]:
    """Write one JSON object per run (plan section 8 export) as JSONL."""

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    path = artifact_root() / "experiments" / f"{name}-{stamp}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(row, sort_keys=True, default=str) + "\n" for row in rows).encode()
    path.write_bytes(data)
    return f"artifact:{path.relative_to(artifact_root()).as_posix()}", sha256_bytes(data)


async def run_experiment(
    configurations: list[Configuration] | None = None, trials: int = 1, **kwargs: Any
) -> tuple[list[dict[str, Any]], str]:
    rows = []
    for configuration in configurations or list(Configuration):
        for trial in range(trials):
            rows.append(await run_configuration(configuration, trial=trial, **kwargs))
    ref, _ = write_export(rows)
    return rows, ref


def _mean(rows: list[dict[str, Any]], name: str) -> float | None:
    values = [r["metrics"][name] for r in rows if r["metrics"].get(name) is not None]
    return sum(values) / len(values) if values else None


async def run_benchmark(config: BenchmarkConfig) -> BenchmarkResult:
    if config.agent_policy != "scripted":
        raise NotImplementedError("live agent policies require an engine adapter and explicit provider config")
    configuration = CONDITION_TO_CONFIGURATION[config.condition]
    rows, ref = await run_experiment(
        [configuration], trials=config.sample_size, evaluations_per_worker=config.per_team_evaluation_limit
    )
    metric_names = sorted({k for r in rows for k in r["metrics"]})
    metrics = {name: value for name in metric_names if (value := _mean(rows, name)) is not None}
    limitations = list(LIMITATIONS)
    if config.sample_size == 1:
        limitations.append("Single run: preliminary.")
    limitations.append(f"Raw results: {ref}")
    return BenchmarkResult(
        condition=config.condition,
        run_ids=[r["run_id"] for r in rows],
        sample_size=config.sample_size,
        budget=Budget(tool_call_limit=config.per_team_evaluation_limit * len(SCENARIO)),
        accepted_outcomes=sum(1 for r in rows if r["outcome"] == "accepted"),
        metrics=metrics,
        limitations=limitations,
    )


async def run_all_conditions(**overrides: Any) -> list[BenchmarkResult]:
    return [await run_benchmark(BenchmarkConfig(condition=c, **overrides)) for c in BenchmarkCondition]


SUMMARY_METRICS = [
    ("evaluation_calls", "evals"),
    ("agent_steps", "steps"),
    ("redundant_exact_evaluations", "redundant"),
    ("stale_steps_after_evidence", "stale steps"),
    ("wasted_evaluations_after_evidence", "wasted evals"),
    ("false_prunes", "false prunes"),
    ("pruning_precision", "prune P"),
    ("pruning_recall", "prune R"),
    ("propagation_latency_ticks_max", "prop. latency"),
    ("context_chars_injected", "context chars"),
    ("knowledge_reuse", "reuse"),
]


def summarize(rows: list[dict[str, Any]]) -> str:
    """Markdown table of per-configuration means, labeled with provenance."""

    header = "| config | runs | accepted | ticks | " + " | ".join(label for _, label in SUMMARY_METRICS) + " |"
    lines = [
        "_synthetic_policy: scripted workers; evaluations/verifications real; not an LLM-agent measurement._",
        "",
        header,
        "|" + "---|" * (4 + len(SUMMARY_METRICS)),
    ]
    by_config: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_config.setdefault(row["configuration"], []).append(row)
    for configuration, group in by_config.items():
        accepted = sum(1 for r in group if r["outcome"] == "accepted")
        ticks = sum(r["ticks"] for r in group) / len(group)
        cells = []
        for name, _ in SUMMARY_METRICS:
            value = _mean(group, name)
            cells.append("n/a" if value is None else f"{value:g}")
        lines.append(f"| {configuration} | {len(group)} | {accepted}/{len(group)} | {ticks:g} | " + " | ".join(cells) + " |")
    return "\n".join(lines)
