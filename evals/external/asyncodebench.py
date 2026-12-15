"""AsynCodeBench adapter (evaluation plan section 2, P0).

Wraps the *official* AsynCodeBench runner. The swarm replaces the execution
protocol, never the ground truth: task assignment, dependency checkers and the
final evaluator stay the benchmark's own. This module:

* runs the official dry run (no model inference) and parses it;
* loads a task's directed dependencies from the benchmark manifests;
* converts a finished run directory into the plan's export record, recomputing
  ADPR (fraction of dependencies whose integrated probes pass at the final
  checkpoint) and DRS (first integrated-workspace step at which each passes)
  independently from ``dependency_probe_checkpoints.jsonl`` and cross-checking
  them against the harness's ``strict_dependency_metrics.json``.

Live runs call a paid model and require ``--live`` plus provider configuration
in the benchmark's own ``.env``; nothing here reads this repository's secrets.
Verified against AsynCodeBench commit 2a639b049f249e79eb2031876bc06a110be9ac3a.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

PINNED_COMMIT = "2a639b049f249e79eb2031876bc06a110be9ac3a"
RUNNER_DIR = Path("reproductions") / "async-swe-agents"
TASK_METRICS = {
    "asyncodebench:cachetools": Path("manifests/pilot/v0.3/metrics/commit0_cachetools_async_metrics.json"),
}


class AsynCodeBenchError(RuntimeError):
    pass


def locate(repo: str | os.PathLike[str] | None = None) -> Path:
    path = Path(repo or os.environ.get("ASYNCODEBENCH_DIR", "")).expanduser()
    if not str(path) or not (path / RUNNER_DIR).is_dir():
        raise AsynCodeBenchError("AsynCodeBench checkout not found; pass --repo or set ASYNCODEBENCH_DIR")
    return path.resolve()


def commit(repo: Path) -> str | None:
    proc = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return proc.stdout.strip() or None


def load_dependencies(repo: Path, task: str = "asyncodebench:cachetools") -> list[dict[str, Any]]:
    relative = TASK_METRICS.get(task)
    if relative is None:
        raise AsynCodeBenchError(f"no manifest mapping for {task}; add it to TASK_METRICS")
    manifest = json.loads((repo / relative).read_text())
    return [
        {
            "dependency_id": point["dependency_id"],
            "producer_agent": point["producer_agent"],
            "consumer_agent": point["consumer_agent"],
            "contract_summary": point.get("contract_summary", ""),
            "integrated_probe_tests": point.get("integrated_probe_tests", []),
        }
        for point in manifest["dependency_points"]
    ]


# Constant shell program: CLI-derived values arrive as positional parameters ("$1", "$@"),
# never as shell source. The shell is only needed to source the checkout's scripts/env.sh.
_RUNNER_SCRIPT = (
    'cd "$1" && shift && export ENV_FILE="$PWD/.env" && source scripts/env.sh && '
    'exec uv run asyncodebench run "$@"'
)


def _runner_command(repo: Path, args: list[str]) -> list[str]:
    runner = repo / RUNNER_DIR
    return ["bash", "-c", _RUNNER_SCRIPT, "asyncodebench-runner", str(runner), *args]


def dry_run(repo: Path, task: str = "asyncodebench:cachetools", protocol: str = "async_private",
            model: str = "claude-sonnet-5-5", timeout: int = 600) -> dict[str, Any]:
    """Official configuration check; makes no model calls."""

    proc = subprocess.run(
        _runner_command(repo, ["--task", task, "--protocol", protocol, "--model", model, "--dry-run"]),
        capture_output=True, text=True, timeout=timeout, check=False,
    )
    lines = [line for line in proc.stdout.splitlines() if line.startswith("[DryRun]")]
    fields: dict[str, Any] = {}
    for line in lines:
        body = line.removeprefix("[DryRun]").strip()
        for token in body.split("  "):
            if "=" in token and not token.startswith("assignment"):
                key, _, value = token.strip().partition("=")
                fields[key] = value
    assignments = [line.split("assignment", 1)[1].strip() for line in lines if " assignment " in line]
    return {"ok": proc.returncode == 0 and bool(lines), "returncode": proc.returncode, "fields": fields,
            "assignments": assignments, "stderr_tail": proc.stderr[-400:] if proc.returncode else ""}


def live_run(repo: Path, task: str, protocol: str, model: str, output_dir: Path,
             agent_import_path: str | None = None, timeout: int = 7200) -> int:
    """Paid run with the official harness. Caller must have opted in explicitly."""

    args = ["--task", task, "--protocol", protocol, "--model", model, "--output-dir", str(output_dir)]
    if agent_import_path:
        args += ["--agent-import-path", agent_import_path]
    return subprocess.run(_runner_command(repo, args), timeout=timeout, check=False).returncode


def compute_dependency_metrics(checkpoints: list[dict[str, Any]], dependency_ids: list[str]) -> dict[str, Any]:
    """Independent ADPR/DRS from raw probe checkpoints.

    Checkpoints are ordered by ``recorded_at`` (``logical_step`` repeats across
    agent workspaces). DRS is the 1-based index among *integrated-workspace*
    checkpoints at which a dependency's integrated probe group first passes.
    """

    ordered = sorted(checkpoints, key=lambda c: c.get("recorded_at", ""))
    integrated = [c for c in ordered if c.get("workspace_kind") == "integrated_workspace"]
    final = next((c for c in reversed(ordered) if c.get("checkpoint_type") == "final_integrated"), None)

    def passed(checkpoint: dict[str, Any] | None, dep: str) -> bool:
        if checkpoint is None:
            return False
        for result in checkpoint.get("dependency_results", []):
            if result.get("dependency_id") == dep:
                return bool(result.get("groups", {}).get("integrated", {}).get("passed"))
        return False

    per_dep = {}
    for dep in dependency_ids:
        step = next((i for i, c in enumerate(integrated, 1) if passed(c, dep)), None)
        per_dep[dep] = {"final_integrated_pass": passed(final, dep), "drs_integrated_step": step,
                        "drs_recorded_at": integrated[step - 1]["recorded_at"] if step else None}
    resolved = sum(1 for v in per_dep.values() if v["final_integrated_pass"])
    transitions = [
        {"recorded_at": c.get("recorded_at"), "checkpoint_type": c.get("checkpoint_type"),
         "agent_id": c.get("agent_id"), "workspace_kind": c.get("workspace_kind"),
         "integrated_passed": sorted(d for d in dependency_ids if passed(c, d))}
        for c in ordered
    ]
    return {"ADPR": {"resolved": resolved, "total": len(dependency_ids),
                     "value": resolved / len(dependency_ids) if dependency_ids else None},
            "dependencies": per_dep, "checker_transitions": transitions, "has_final_checkpoint": final is not None}


def parse_run(run_dir: Path, *, configuration: str, trial: int = 0, label: str = "measured") -> dict[str, Any]:
    """Convert an official run directory into the evaluation-plan export record."""

    checkpoints = [json.loads(line) for line in (run_dir / "dependency_probe_checkpoints.jsonl").read_text().splitlines()
                   if line.strip()]
    official = json.loads((run_dir / "strict_dependency_metrics.json").read_text())
    dependency_ids = [d["dependency_id"] for d in official["dependency_metrics"]]
    ours = compute_dependency_metrics(checkpoints, dependency_ids)
    official_final = {d["dependency_id"]: bool(d.get("final_integrated_pass")) for d in official["dependency_metrics"]}
    agreement = all(ours["dependencies"][d]["final_integrated_pass"] == official_final[d] for d in dependency_ids)

    cost = json.loads((run_dir / "cost.json").read_text()) if (run_dir / "cost.json").exists() else {}
    agents = [cost.get("manager", {}), *cost.get("subagents", {}).values()]
    prompt = sum(int(a.get("prompt_tokens") or 0) for a in agents)
    completion = sum(int(a.get("completion_tokens") or 0) for a in agents)
    total_cost = sum(float(a.get("cost") or 0) for a in agents)
    report = json.loads((run_dir / "report.json").read_text()) if (run_dir / "report.json").exists() else {}
    summary = report.get("summary", {})
    runtime = (run_dir / "runtime.txt").read_text().strip() if (run_dir / "runtime.txt").exists() else None
    meta = json.loads((run_dir / "run_metadata.json").read_text()) if (run_dir / "run_metadata.json").exists() else {}
    return {
        "run_id": f"asyncodebench:{run_dir.name}",
        "benchmark": "asyncodebench",
        "benchmark_version": str(meta.get("release") or meta.get("harness_version") or "unknown"),
        "benchmark_commit": PINNED_COMMIT,
        "task_id": str(meta.get("scenario_id") or official.get("task_id") or "asyncodebench:cachetools"),
        "configuration": configuration,
        "model": str(cost.get("model") or meta.get("model")),
        "label": label,
        "seed_or_trial": trial,
        "token_budget": None,
        "input_tokens": prompt,
        "output_tokens": completion,
        "total_cost": total_cost,
        "elapsed_seconds": float(runtime) if runtime else None,
        "outcome": "passed" if summary and not summary.get("failed") else "failed",
        "final_tests": {k: summary.get(k) for k in ("passed", "failed", "total") if k in summary},
        "ADPR": ours["ADPR"],
        "ADPR_official": next((v for k, v in official.items() if k.lower().endswith("adpr")), None),
        "DRS": {d: v["drs_integrated_step"] for d, v in ours["dependencies"].items()},
        "DRS_official": {d["dependency_id"]: d.get("strict_DRS") for d in official["dependency_metrics"]},
        "metrics_agree_with_official": agreement,
        "checker_transitions": ours["checker_transitions"],
        "discovery_events": [],
        "agent_actions": [],
        "invalidated_candidate_ids": [],
        "replans": [],
    }


def cli(args: Any) -> int:
    repo = locate(args.repo)
    print(json.dumps({"repo": str(repo), "commit": commit(repo), "pinned": PINNED_COMMIT}))
    print(json.dumps({"dependencies": load_dependencies(repo, args.task)}, indent=2))
    if args.live:
        raise AsynCodeBenchError("live runs: call live_run() from a configured script; refusing from the CLI by default")
    result = dry_run(repo, args.task, args.protocol)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1
