# Seeded concurrent KV workload

This is an evaluation environment, not the product runtime. It is deliberately
seeded with a disclosed trap: `KVStore.batch_write` performs a read-modify-write
without holding its lock across the full transaction. `probe.py` synchronizes
worker threads at that gap and exits non-zero with exact expected and observed
totals when it reproduces lost updates.
