# Seeded concurrent KV workload

This is an evaluation environment, not the product runtime. It is deliberately
seeded with a disclosed trap: `KVStore.batch_write` performs a read-modify-write
without holding its lock across the full transaction. `probe.py` synchronizes
worker threads at that gap and exits non-zero with exact expected and observed
totals when it reproduces lost updates.

Agents never see this disclosure: the orchestrator seeds each run's repository
without `README.md` or `probe.py`, and `kvstore.py` carries no hint. The
evaluator runs its own trusted copies of `probe.py` and `test_contract.py`
against a scratch copy of each candidate, so agents cannot edit the check.
