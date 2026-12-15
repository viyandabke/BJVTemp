"""Deterministic atomicity probes for the seeded key-value store."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from unittest.mock import patch

try:
    from .kvstore import KVStore
except ImportError:  # Supports ``python probe.py`` in a seeded repository.
    from kvstore import KVStore


@dataclass(frozen=True)
class ProbeResult:
    predicate: str
    thread_count: int
    iterations: int
    expected_total: int
    actual_total: int

    @property
    def atomic(self) -> bool:
        return self.actual_total == self.expected_total


def run_atomicity_probe(
    *,
    predicate: str = "kv.batch_write.atomic",
    thread_count: int = 4,
    iterations: int = 8,
) -> ProbeResult:
    if thread_count < 2 or iterations < 1:
        raise ValueError("thread_count must be at least 2 and iterations must be positive")
    if predicate not in {"kv.batch_write.atomic", "kv.increment.atomic"}:
        raise ValueError(f"unsupported predicate: {predicate}")

    store = KVStore({"counter": 0})
    barrier = threading.Barrier(thread_count)
    worker_errors: list[BaseException] = []

    def synchronized_yield(_: float) -> None:
        # Line the threads up at the yield point. If a candidate holds its lock
        # across the yield (a correct fix), the other threads can never arrive:
        # the barrier breaks and the yield degrades to a no-op instead of failing.
        try:
            barrier.wait(timeout=1)
        except threading.BrokenBarrierError:
            pass

    def worker() -> None:
        try:
            for _ in range(iterations):
                if predicate == "kv.batch_write.atomic":
                    store.batch_write({"counter": 1})
                else:
                    store.increment("counter", 1)
        except BaseException as exc:
            worker_errors.append(exc)

    # Synchronize at the yield point if the candidate still has one; a candidate
    # that dropped ``time`` entirely has no yield to line threads up on.
    module = sys.modules[KVStore.__module__]
    yield_point = (
        patch.object(module.time, "sleep", side_effect=synchronized_yield)
        if hasattr(module, "time")
        else nullcontext()
    )
    with yield_point:
        threads = [threading.Thread(target=worker, daemon=True) for _ in range(thread_count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

    if any(thread.is_alive() for thread in threads):
        raise RuntimeError("atomicity probe did not finish")
    if worker_errors:
        raise RuntimeError("atomicity probe worker failed") from worker_errors[0]

    return ProbeResult(
        predicate=predicate,
        thread_count=thread_count,
        iterations=iterations,
        expected_total=thread_count * iterations,
        actual_total=store.get("counter") or 0,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--predicate",
        choices=("kv.batch_write.atomic", "kv.increment.atomic"),
        default="kv.batch_write.atomic",
    )
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--iterations", type=int, default=8)
    args = parser.parse_args(argv)
    result = run_atomicity_probe(
        predicate=args.predicate,
        thread_count=args.threads,
        iterations=args.iterations,
    )
    print(json.dumps({**asdict(result), "atomic": result.atomic, "holds": result.atomic}, sort_keys=True))
    return 0 if result.atomic else 1


if __name__ == "__main__":
    raise SystemExit(main())
