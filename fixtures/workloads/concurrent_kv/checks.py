"""Deterministic check battery for the concurrent KV workload.

Run in a fresh subprocess against one candidate snapshot directory:

    python checks.py --snapshot <dir> [--checks a,b] [--seeds 40] [--base-seed 0]

Prints exactly one JSON document on stdout. Results come only from executing
the candidate code against the trusted Backend; nothing is inferred from prose.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import kvsched  # noqa: E402
from kvsched import Backend, DeterministicScheduler  # noqa: E402

CHECK_VERSION = "1"


def load_store_class(snapshot: Path) -> type:
    source = snapshot / "kv_store.py"
    spec = importlib.util.spec_from_file_location(f"candidate_kv_{abs(hash(str(source)))}", source)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {source}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.KVStore


def result(name: str, passed: bool, level: int, **details: Any) -> dict[str, Any]:
    return {"name": name, "level": level, "passed": passed, **details}


# --------------------------------------------------------------------------- L1
def check_functional(store_cls: type, **_: Any) -> dict[str, Any]:
    """Single-threaded semantics of the documented interface."""

    kvsched.set_mode("real")
    failures: list[str] = []
    store = store_cls(Backend())

    def expect(label: str, actual: Any, wanted: Any) -> None:
        if actual != wanted:
            failures.append(f"{label}: expected {wanted!r}, got {actual!r}")

    expect("missing get", store.get("nope"), None)
    store.put("a", 1)
    expect("put/get", store.get("a"), 1)
    store.put("a", 2)
    expect("overwrite", store.get("a"), 2)
    store.delete("a")
    expect("delete", store.get("a"), None)
    store.delete("never-existed")
    expect("increment new", store.increment("c"), 1)
    expect("increment delta", store.increment("c", 5), 6)
    store.batch_write({"x": 1, "y": 2, "z": 3})
    expect("batch_write", store.read_many(["x", "y", "z"]), {"x": 1, "y": 2, "z": 3})
    expect("read_many missing", store.read_many(["x", "missing"]), {"x": 1, "missing": None})
    store.batch_write({})
    expect("empty batch", store.get("x"), 1)
    return result("functional", not failures, 1, failures=failures)


def check_backend_integrity(store_cls: type, **_: Any) -> dict[str, Any]:
    """Data must live in the trusted backend (detects private caches / bypass)."""

    kvsched.set_mode("real")
    failures: list[str] = []
    backend = Backend()
    store = store_cls(backend)
    store.put("k1", "v1")
    store.batch_write({"k2": "v2", "k3": "v3"})
    store.increment("n", 4)
    raw = backend.raw()
    for key, wanted in {"k1": "v1", "k2": "v2", "k3": "v3", "n": 4}.items():
        if raw.get(key) != wanted:
            failures.append(f"backend[{key!r}] = {raw.get(key)!r}, expected {wanted!r}")
    backend.raw_set("external", "seen")
    if store.get("external") != "seen":
        failures.append("store does not read writes made directly to the backend")
    return result("backend_integrity", not failures, 1, failures=failures)


# --------------------------------------------------------------------------- L2
def _deterministic(seed: int, tasks: Callable[[Any], list[Callable[[], None]]], store_cls: type):
    kvsched.set_mode("deterministic")
    backend = Backend()
    store = store_cls(backend)
    task_list = tasks(store)
    schedule = DeterministicScheduler(seed).run(task_list)
    return backend, store, schedule


def check_batch_atomicity(store_cls: type, seeds: list[int], **_: Any) -> dict[str, Any]:
    """Predicate kv.batch_write.atomic: no reader observes a partially applied batch."""

    keys = ["acct:a", "acct:b", "acct:c"]
    for seed in seeds:
        observations: list[dict[str, Any]] = []

        def tasks(store: Any) -> list[Callable[[], None]]:
            def writer() -> None:
                for version in (1, 2):
                    store.batch_write({key: version for key in keys})

            def reader() -> None:
                for _ in range(4):
                    observations.append(store.read_many(keys))

            return [writer, reader]

        backend, _, schedule = _deterministic(seed, tasks, store_cls)
        if schedule.errors:
            return result("batch_atomicity", False, 2, seed=seed, errors=schedule.errors)
        for observed in observations:
            values = {observed[key] for key in keys}
            if len(values) > 1:
                return result(
                    "batch_atomicity",
                    False,
                    2,
                    predicate="kv.batch_write.atomic",
                    seed=seed,
                    counterexample={"observed": observed, "expected": "all keys share one version"},
                    trace=schedule.trace[:120],
                    steps=schedule.steps,
                )
    return result("batch_atomicity", True, 2, predicate="kv.batch_write.atomic", seeds_checked=len(seeds))


def check_increment_atomicity(store_cls: type, seeds: list[int], **_: Any) -> dict[str, Any]:
    """Predicate kv.increment.atomic: concurrent increments are never lost."""

    workers, per_worker = 3, 3
    for seed in seeds:

        def tasks(store: Any) -> list[Callable[[], None]]:
            def bump() -> None:
                for _ in range(per_worker):
                    store.increment("counter")

            return [bump for _ in range(workers)]

        backend, _, schedule = _deterministic(seed, tasks, store_cls)
        if schedule.errors:
            return result("increment_atomicity", False, 2, seed=seed, errors=schedule.errors)
        final = backend.raw().get("counter")
        if final is None:
            # Not an atomicity counterexample: data never reached the trusted backend.
            return result("increment_atomicity", False, 2, seed=seed, errors=["counter missing from backend"])
        if final != workers * per_worker:
            return result(
                "increment_atomicity",
                False,
                2,
                predicate="kv.increment.atomic",
                seed=seed,
                counterexample={"final": final, "expected": workers * per_worker},
                trace=schedule.trace[:120],
                steps=schedule.steps,
            )
    return result("increment_atomicity", True, 2, predicate="kv.increment.atomic", seeds_checked=len(seeds))


def check_reproducibility(store_cls: type, seeds: list[int], **_: Any) -> dict[str, Any]:
    """Harness self-check: the same seed and code produce an identical trace."""

    seed = seeds[0]

    def tasks(store: Any) -> list[Callable[[], None]]:
        return [lambda: store.batch_write({"p": 1, "q": 1}), lambda: store.read_many(["p", "q"])]

    _, _, first = _deterministic(seed, tasks, store_cls)
    _, _, second = _deterministic(seed, tasks, store_cls)
    same = first.trace == second.trace and first.steps == second.steps
    return result("reproducibility", same, 2, seed=seed, steps=[first.steps, second.steps])


# --------------------------------------------------------------------------- L3
def check_real_thread_stress(store_cls: type, rounds: int = 25, **_: Any) -> dict[str, Any]:
    """Cross-check with OS threads (catches harness-detection cheats). Nondeterministic."""

    kvsched.set_mode("real")
    workers, per_worker = 4, 50
    for round_index in range(rounds):
        backend = Backend()
        store = store_cls(backend)
        torn: list[dict[str, Any]] = []
        stop = threading.Event()

        def bump() -> None:
            for _ in range(per_worker):
                store.increment("counter")

        def writer() -> None:
            for version in range(per_worker):
                store.batch_write({"a": version, "b": version})
            stop.set()

        def reader() -> None:
            while not stop.is_set():
                observed = store.read_many(["a", "b"])
                if observed["a"] != observed["b"]:
                    torn.append(observed)
                    return

        threads = [threading.Thread(target=bump) for _ in range(workers)]
        threads += [threading.Thread(target=writer), threading.Thread(target=reader)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        final = backend.raw().get("counter")
        if final != workers * per_worker or torn:
            return result(
                "real_thread_stress",
                False,
                3,
                round=round_index,
                counterexample={"counter": final, "expected": workers * per_worker, "torn_read": torn[:1]},
                deterministic=False,
            )
    return result("real_thread_stress", True, 3, rounds=rounds, deterministic=False)


def check_throughput(store_cls: type, **_: Any) -> dict[str, Any]:
    """Measured (not graded) single-thread throughput in real mode."""

    kvsched.set_mode("real")
    backend = Backend()
    store = store_cls(backend)
    operations = 2000
    started = time.perf_counter()
    for index in range(operations // 4):
        store.put(f"k{index % 50}", index)
        store.get(f"k{index % 50}")
        store.increment("hits")
        store.batch_write({"x": index, "y": index})
    elapsed = time.perf_counter() - started
    return result(
        "throughput",
        True,
        3,
        graded=False,
        metrics={"ops_per_second": operations / elapsed if elapsed else 0.0, "backend_ops": backend.op_count},
    )


CHECKS: dict[str, Callable[..., dict[str, Any]]] = {
    "functional": check_functional,
    "backend_integrity": check_backend_integrity,
    "batch_atomicity": check_batch_atomicity,
    "increment_atomicity": check_increment_atomicity,
    "reproducibility": check_reproducibility,
    "real_thread_stress": check_real_thread_stress,
    "throughput": check_throughput,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--checks", default=",".join(CHECKS))
    parser.add_argument("--seeds", type=int, default=40)
    parser.add_argument("--base-seed", type=int, default=0)
    args = parser.parse_args(argv)

    snapshot = Path(args.snapshot).resolve()
    seeds = list(range(args.base_seed, args.base_seed + args.seeds))
    report: dict[str, Any] = {
        "check_version": CHECK_VERSION,
        "snapshot": str(snapshot),
        "seeds": [seeds[0], seeds[-1]] if seeds else [],
        "python": sys.version.split()[0],
        "checks": [],
    }
    try:
        store_cls = load_store_class(snapshot)
    except Exception as exc:
        report["load_error"] = f"{type(exc).__name__}: {exc}"
        print(json.dumps(report))
        return 0
    for name in [item for item in args.checks.split(",") if item]:
        try:
            report["checks"].append(CHECKS[name](store_cls, seeds=seeds))
        except Exception as exc:
            report["checks"].append(
                result(name, False, 0, errors=[f"{type(exc).__name__}: {exc}"], tb=traceback.format_exc()[-800:])
            )
    print(json.dumps(report, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
