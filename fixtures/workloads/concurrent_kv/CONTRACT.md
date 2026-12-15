# Concurrent KV workload contract (synthetic, disclosed)

A candidate snapshot is a directory containing `kv_store.py` that defines:

```python
class KVStore:
    def __init__(self, backend: kvsched.Backend): ...
    def get(self, key) -> value | None
    def put(self, key, value) -> None
    def delete(self, key) -> None               # missing key is a no-op
    def increment(self, key, delta=1) -> int    # missing key starts at 0
    def batch_write(self, items: dict) -> None  # all-or-nothing visibility
    def read_many(self, keys) -> dict           # consistent snapshot; missing -> None
```

Rules enforced by `checks.py`:

1. All state lives in the provided `Backend`. The evaluator reads final state
   from the backend directly and writes to it behind the store's back.
2. Mutual exclusion must use `kvsched.Lock()`, which is scheduler-aware.
3. `kv.batch_write.atomic`: no concurrent `read_many` observes a partial batch.
4. `kv.increment.atomic`: concurrent increments are never lost.
5. Behavior must be the same under the deterministic scheduler and under real
   OS threads (cross-checked by `real_thread_stress`).

Every backend operation is a preemption point. The deterministic scheduler
chooses the next thread with `random.Random(seed)`, so a seed plus the
candidate source reproduces the exact interleaving trace.
