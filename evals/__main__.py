"""CLI: python -m evals {ladder,evaluate,verify-seeded,benchmark,gates}."""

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
    8: ("l8", "Equal-budget benchmark across three conditions"),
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
    sub.add_parser("gates", help="mandatory-requirement readiness gates")
    args = parser.parse_args()
    if args.command == "ladder":
        return cmd_ladder(args)
    if args.command == "gates":
        return cmd_gates(args)
    return asyncio.run(cmd_evaluate(args) if args.command == "evaluate" else cmd_benchmark(args))


if __name__ == "__main__":
    raise SystemExit(main())
