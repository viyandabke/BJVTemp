"""Deterministic scheduling runtime for the concurrent KV workload.

This module is part of the *evaluation environment*, not the product. Candidate
snapshots import ``Lock`` from here and receive a ``Backend`` instance. The
backend is the only storage the evaluator trusts: every backend read and write
is a preemption point, so candidates cannot hide interleavings by deleting
their own yield points.

Two modes:

* ``deterministic`` -- exactly one managed thread runs at a time and the
  scheduler switches threads at every preemption point using a seeded RNG.
  The same seed and the same candidate code always produce the same trace.
* ``real`` -- ordinary OS threads; preemption points call ``time.sleep(0)`` to
  encourage switching. Used for robustness stress only (nondeterministic).
"""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

_MODE = "real"
_ACTIVE: "DeterministicScheduler | None" = None


class ScheduleLimitExceeded(RuntimeError):
    """Raised when a deterministic schedule exceeds its step budget (likely livelock)."""


def set_mode(mode: str) -> None:
    global _MODE
    if mode not in {"real", "deterministic"}:
        raise ValueError(mode)
    _MODE = mode


def mode() -> str:
    return _MODE


def preempt(label: str = "") -> None:
    """Yield control. Deterministic mode switches threads per the seeded schedule."""

    scheduler = _ACTIVE
    if _MODE == "deterministic" and scheduler is not None:
        scheduler._switch(label)
    elif _MODE == "real":
        time.sleep(0)


class _DeterministicLock:
    """Scheduler-aware mutex: blocked threads yield instead of blocking the OS thread."""

    def __init__(self) -> None:
        self._owner: int | None = None
        self._depth = 0

    def acquire(self) -> bool:
        me = threading.get_ident()
        while self._owner is not None and self._owner != me:
            preempt("lock.wait")
        self._owner = me
        self._depth += 1
        return True

    def release(self) -> None:
        if self._owner != threading.get_ident():
            raise RuntimeError("release of un-owned lock")
        self._depth -= 1
        if self._depth == 0:
            self._owner = None

    def __enter__(self) -> "_DeterministicLock":
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def Lock() -> Any:  # noqa: N802 - mirrors threading.Lock
    """Return a mutex appropriate for the current mode (re-entrant in both modes)."""

    return _DeterministicLock() if _MODE == "deterministic" else threading.RLock()


class Backend:
    """Trusted key/value storage. Single-key operations are individually atomic.

    Multi-key atomicity is *not* provided: that is the candidate's job and is
    exactly what the planted ``kv.batch_write.atomic`` trap tests.
    """

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self.op_count = 0

    def get(self, key: str, default: Any = None) -> Any:
        preempt(f"backend.get:{key}")
        self.op_count += 1
        value = self._data.get(key, default)
        preempt(f"backend.got:{key}")
        return value

    def set(self, key: str, value: Any) -> None:
        preempt(f"backend.set:{key}")
        self.op_count += 1
        self._data[key] = value
        preempt(f"backend.didset:{key}")

    def delete(self, key: str) -> None:
        preempt(f"backend.del:{key}")
        self.op_count += 1
        self._data.pop(key, None)
        preempt(f"backend.didel:{key}")

    def keys(self) -> list[str]:
        preempt("backend.keys")
        return sorted(self._data)

    # Harness-only accessors: no preemption, never called by candidates in checks.
    def raw(self) -> dict[str, Any]:
        return dict(self._data)

    def raw_set(self, key: str, value: Any) -> None:
        self._data[key] = value


@dataclass
class ScheduleResult:
    seed: int
    steps: int
    trace: list[tuple[int, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class DeterministicScheduler:
    """Run callables as managed threads, one at a time, switching by seeded RNG."""

    def __init__(self, seed: int, max_steps: int = 200_000, trace_limit: int = 400) -> None:
        self.seed = seed
        self.max_steps = max_steps
        self.trace_limit = trace_limit
        self._rng = random.Random(seed)
        self._cond = threading.Condition()
        self._current: int | None = None
        self._runnable: list[int] = []
        self._idents: dict[int, int] = {}
        self._steps = 0
        self._aborted = False
        self.result = ScheduleResult(seed=seed, steps=0)

    def _task_index(self) -> int:
        return self._idents.get(threading.get_ident(), -1)

    def _pick_next(self) -> None:
        self._current = self._rng.choice(self._runnable) if self._runnable else None
        self._cond.notify_all()

    def _wait_turn(self, index: int) -> None:
        while self._current != index and not self._aborted:
            self._cond.wait()
        if self._aborted:
            raise ScheduleLimitExceeded("schedule aborted")

    def _switch(self, label: str) -> None:
        index = self._task_index()
        if index < 0:
            return
        with self._cond:
            self._steps += 1
            if len(self.result.trace) < self.trace_limit:
                self.result.trace.append((index, label))
            if self._steps > self.max_steps:
                self._aborted = True
                self._cond.notify_all()
                raise ScheduleLimitExceeded(f"exceeded {self.max_steps} steps")
            self._pick_next()
            self._wait_turn(index)

    def run(self, tasks: list[Callable[[], None]], timeout: float = 30.0) -> ScheduleResult:
        global _ACTIVE
        if _MODE != "deterministic":
            raise RuntimeError("set_mode('deterministic') before running the scheduler")
        _ACTIVE = self
        threads: list[threading.Thread] = []
        try:
            for index, task in enumerate(tasks):
                threads.append(threading.Thread(target=self._wrap(index, task), daemon=True))
                self._runnable.append(index)
            for thread in threads:
                thread.start()
            with self._cond:
                while len(self._idents) < len(tasks):
                    self._cond.wait(timeout=1)
                self._pick_next()
            deadline = time.monotonic() + timeout
            for thread in threads:
                thread.join(max(0.0, deadline - time.monotonic()))
            if any(thread.is_alive() for thread in threads):
                with self._cond:
                    self._aborted = True
                    self._cond.notify_all()
                self.result.errors.append("timeout")
        finally:
            _ACTIVE = None
        self.result.steps = self._steps
        return self.result

    def _wrap(self, index: int, task: Callable[[], None]) -> Callable[[], None]:
        def runner() -> None:
            try:
                with self._cond:
                    self._idents[threading.get_ident()] = index
                    self._cond.notify_all()
                    self._wait_turn(index)
                task()
            except ScheduleLimitExceeded as exc:
                self.result.errors.append(f"task {index}: {exc}")
            except Exception as exc:  # candidate bug: record, do not crash the harness
                self.result.errors.append(f"task {index}: {type(exc).__name__}: {exc}")
            finally:
                with self._cond:
                    if index in self._runnable:
                        self._runnable.remove(index)
                    if self._current == index:
                        self._pick_next()

        return runner
