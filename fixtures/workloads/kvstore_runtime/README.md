# Runtime kvstore profile (evals-owned)

The live orchestrator seeds agents with `workloads/kvstore/` (engine-owned, D-013).
`evals/runtime_adapter.py` grades those candidates with the evals verification rules.
This directory holds only what agents must never see:

- `reference_fix/kvstore.py`: the discriminating control. A counterexample on a
  candidate is verified only if the same trusted probe passes on this file.

The trusted harness (`probe.py`, `test_contract.py`, optional `predicates.json`) is read
from `workloads/kvstore/` in this repository, never from the candidate workspace.
Synthetic, disclosed workload: not a finding about any real system.
