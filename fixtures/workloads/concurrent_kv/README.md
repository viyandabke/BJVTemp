# concurrent_kv workload

**Synthetic and disclosed.** `snapshots/seeded` deliberately violates
`kv.batch_write.atomic` and `kv.increment.atomic`. It is a planted trap for the
demo and benchmarks, not a discovery about a real system.

| Snapshot | Purpose | Expected acceptance |
|---|---|---|
| `seeded` | planted trap (non-atomic batch + RMW) | fail: batch/increment atomicity |
| `fixed` | reference fix, store-wide lock | pass |
| `striped` | alternative fix, ordered striped locks | pass |
| `retry_cheat` | hides failures with verify-and-retry | fail: still torn/lost |
| `bypass_cheat` | private dict bypasses backend | fail: backend_integrity |
| `mode_cheat` | correct only under deterministic harness | fail: real_thread_stress |

Run standalone (no server, no scheduler, no provider):

```bash
python -I checks.py --snapshot snapshots/seeded
```
