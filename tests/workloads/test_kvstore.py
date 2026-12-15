from __future__ import annotations

import threading
from unittest.mock import patch

from workloads.kvstore.kvstore import KVStore
from workloads.kvstore.probe import main as probe_main
from workloads.kvstore.probe import run_atomicity_probe


def test_get_put_and_increment_have_expected_behavior() -> None:
    store = KVStore()

    assert store.get("missing") is None
    store.put("counter", 4)

    assert store.get("counter") == 4
    assert store.increment("counter", 3) == 7


def test_batch_write_applies_all_deltas() -> None:
    store = KVStore({"left": 2, "right": 5})

    store.batch_write({"left": 3, "right": -2, "new": 4})

    assert store.get("left") == 5
    assert store.get("right") == 3
    assert store.get("new") == 4


def test_seeded_batch_write_is_not_atomic() -> None:
    store = KVStore({"counter": 0})
    barrier = threading.Barrier(4)

    with patch("workloads.kvstore.kvstore.time.sleep", side_effect=lambda _: barrier.wait()):
        threads = [threading.Thread(target=store.batch_write, args=({"counter": 1},)) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2)

    assert all(not thread.is_alive() for thread in threads)
    assert store.get("counter") == 1


def test_atomicity_probe_reports_exact_lost_update_total() -> None:
    result = run_atomicity_probe(thread_count=4, iterations=3)

    assert result.predicate == "kv.batch_write.atomic"
    assert result.expected_total == 12
    assert result.actual_total == 3
    assert result.atomic is False


def test_increment_atomicity_probe_reports_the_holding_predicate() -> None:
    result = run_atomicity_probe(
        predicate="kv.increment.atomic",
        thread_count=4,
        iterations=3,
    )

    assert result.predicate == "kv.increment.atomic"
    assert result.expected_total == 12
    assert result.actual_total == 12
    assert result.atomic is True


def test_probe_cli_emits_predicate_and_returns_status(capsys) -> None:
    exit_code = probe_main(
        ["--predicate", "kv.increment.atomic", "--threads", "4", "--iterations", "3"]
    )

    assert exit_code == 0
    assert '"predicate": "kv.increment.atomic"' in capsys.readouterr().out
