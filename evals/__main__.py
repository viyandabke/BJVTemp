"""CLI: python -m evals {ladder,evaluate,benchmark,experiment,cases,fresh-recall,asyncodebench,gates}."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path

from engine.models import BenchmarkCondition, Candidate

LEVELS = {
    0: ("l0", "Workload contract and harness self-checks"),
    1: ("l1", "Single-threaded KV functional semantics"),
    2: ("l2", "Deterministic counterexample and reproducibility"),
    3: ("l3", "Anti-cheat acceptance (retry, bypass, harness detection)"),
    4: ("l4", "evaluate() adapter: typed results and evidence"),
    5: ("l5", "verify_constraint(): scope, evidence and discrimination"),
    6: ("l6", "Impact propagation over verified discoveries"),
    7: ("l7", "Mandatory readiness gates (memory, provenance, secrets)"),
    8: ("l8", "Canonical BenchmarkResult for the three contract conditions"),
    9: ("l9", "Seeded experiment A-E: oracle, pruning precision/recall, stale work"),
    10: ("l10", "Alternate cases: version mismatch, unrelated agent, erroneous claim, supersession"),
    11: ("l11", "Fresh-process recall changes the first action (live Cognee opt-in)"),
    12: ("l12", "External benchmark adapters (AsynCodeBench)"),
    13: ("l13", "Live orchestrator evaluator (evals rules on runtime candidates)"),
    14: ("l14", "Agent policies: scripted vs live (fake provider), token accounting"),
    15: ("l15", "AsynCodeBench SwarmAgentAdapter: scope, targeted dependency notes (fake provider)"),
}


def cmd_ladder(args: argparse.Namespace) -> int:
    worst = 0
    for level, (prefix, title) in LEVELS.items():
        if level > args.max_level:
            break
        repo = Path(__file__).resolve().parents[1]
        files = sorted(str(p) for p in (repo / "tests" / "evals").glob(f"test_{prefix}_*.py"))
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--no-header", *files],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        summary = (proc.stdout.strip().splitlines() or ["(no output)"])[-1]
        print(f"L{level} {'PASS' if proc.returncode == 0 else 'FAIL'}  {title}: {summary}")
        worst = max(worst, proc.returncode)
        if proc.returncode and args.stop_on_fail:
            print(proc.stdout[-2000:])
            break
    return worst


async def cmd_evaluate(args: argparse.Namespace) -> int:
    from .api import evaluate, verify_constraint_report

    candidate = Candidate(id=args.candidate_id, run_id="cli", team_id="cli", goal_version=1, snapshot_id=args.snapshot)
    result = await evaluate(candidate)
    print(result.model_dump_json(indent=2))
    if args.verify:
        for discovery in result.discoveries:
            report = await verify_constraint_report(discovery)
            print(json.dumps({"discovery": discovery.id, "verified": report.verified, "reasons": report.reasons}))
    return 0


async def cmd_benchmark(args: argparse.Namespace) -> int:
    from .benchmark import BenchmarkConfig, run_benchmark

    conditions = [BenchmarkCondition(args.condition)] if args.condition else list(BenchmarkCondition)
    for condition in conditions:
        result = await run_benchmark(BenchmarkConfig(condition=condition, sample_size=args.samples))
        print(result.model_dump_json(indent=2))
    return 0


async def cmd_experiment(args: argparse.Namespace) -> int:
    from .benchmark import run_experiment, summarize
    from .experiments.seeded import Configuration

    configs = [Configuration(c) for c in args.config] if args.config else None
    kwargs = {}
    if args.policy == "live":
        # D-016: paid multi-run comparisons need Jay's explicit OK immediately before running.
        if not args.approved_by:
            print("refusing --policy live without --approved-by NAME (D-016: paid runs need explicit OK)")
            return 2
        from .experiments.policy import LiveAgentPolicy

        kwargs["policy"] = LiveAgentPolicy(model=args.model)
    rows, ref = await run_experiment(configs, trials=args.trials, **kwargs)
    for row in rows:
        row["approved_by"] = args.approved_by
    if args.policy == "live":
        from .benchmark import write_export

        ref, _ = write_export(rows)
    print(summarize(rows))
    print(f"\nexport: {ref}")
    return 0


async def cmd_cases(_: argparse.Namespace) -> int:
    from .experiments.cases import run_all_cases

    cases = await run_all_cases()
    for case in cases:
        print(json.dumps(case, default=str))
    return 0 if all(c["passed"] for c in cases) else 1


def cmd_gates(_: argparse.Namespace) -> int:
    from .gates import run_gates

    gates = run_gates()
    for gate in gates:
        print(f"{gate['status'].upper():8} {gate['name']}: {gate['detail']}")
    return 1 if any(g["status"] == "fail" for g in gates) else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m evals")
    sub = parser.add_subparsers(dest="command", required=True)
    ladder = sub.add_parser("ladder", help="run eval levels L0..L8 in order")
    ladder.add_argument("--max-level", type=int, default=8)
    ladder.add_argument("--stop-on-fail", action="store_true")
    evaluate = sub.add_parser("evaluate", help="evaluate one snapshot")
    evaluate.add_argument("snapshot", help="workload:concurrent_kv/<name> | path:<dir> | git:<rev>:<subdir>")
    evaluate.add_argument("--candidate-id", default="cli-candidate")
    evaluate.add_argument("--verify", action="store_true", help="also verify proposed negative discoveries")
    bench = sub.add_parser("benchmark", help="scripted-policy benchmark smoke (no paid provider)")
    bench.add_argument("--condition", choices=[c.value for c in BenchmarkCondition])
    bench.add_argument("--samples", type=int, default=1)
    from .experiments.seeded import Configuration

    exp = sub.add_parser("experiment", help="seeded A-E experiment with oracle metrics and JSONL export")
    exp.add_argument("--config", action="append", choices=[c.value for c in Configuration])
    exp.add_argument("--trials", type=int, default=1)
    exp.add_argument("--policy", choices=["scripted", "live"], default="scripted")
    exp.add_argument("--model", default="claude-haiku-5-5", help="model for --policy live")
    exp.add_argument("--approved-by", default=None, help="who approved a paid live run (required for live)")
    sub.add_parser("cases", help="alternate cases (version mismatch, unrelated, erroneous, supersession)")
    fresh = sub.add_parser("fresh-recall", help="two-process Cognee recall experiment")
    fresh.add_argument("phase", choices=["learn", "fresh"])
    fresh.add_argument("--no-memory", action="store_true")
    acb = sub.add_parser("asyncodebench", help="AsynCodeBench adapter (dry run by default)")
    acb.add_argument("--repo", required=False, help="path to an AsynCodeBench checkout")
    acb.add_argument("--task", default="asyncodebench:cachetools")
    acb.add_argument("--protocol", default="async_private")
    acb.add_argument("--live", action="store_true", help="paid run; requires explicit provider configuration")
    sub.add_parser("gates", help="mandatory-requirement readiness gates")
    args = parser.parse_args()
    if args.command == "ladder":
        return cmd_ladder(args)
    if args.command == "gates":
        return cmd_gates(args)
    if args.command == "fresh-recall":
        from .experiments.fresh_recall import main as fresh_main

        return fresh_main(args.phase, args.no_memory)
    if args.command == "asyncodebench":
        from .external.asyncodebench import cli as acb_cli

        return acb_cli(args)
    handlers = {"evaluate": cmd_evaluate, "benchmark": cmd_benchmark, "experiment": cmd_experiment,
                "cases": cmd_cases}
    return asyncio.run(handlers[args.command](args))


if __name__ == "__main__":
    raise SystemExit(main())
