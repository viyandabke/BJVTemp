# Submission disclosures

## Honest caveats

- **Precision issue:** in live frontier run `run-c01aaddcdae7`, `single-lock-batch-fix` proposed repairing `batch_write` but declared that it relied on `kv.batch_write.atomic`. The runtime correctly followed the declaration and pruned it, but the declaration semantics were too coarse for a repair strategy. This is a proposal/prompt precision problem, not evidence of perfect pruning precision.
- **Proposal usage is incomplete:** proposal agents do not emit `agent.started` or usage events. Their input/output tokens are not included in recorded run usage.
- **Cost is an estimate:** `cost_usd` is the Claude CLI's API-price estimate, not a charge. Agents run through a claude.ai login and consume subscription limits.
- **Single runs are preliminary:** the available live runs are smoke/demo evidence, not a statistically reliable benchmark. No equal-budget multi-run comparison supports a measured efficiency claim yet.
- **The workload trap is deliberate and disclosed:** the seed contains a planted non-atomic `batch_write`. Agent trajectories are live, but the workload is designed to produce a reproducible contradiction.
- **Stretch items are not built:** Accelerate, Compose/fusion, and MAP-Elites are designs or inspirations, not implemented features.
- **Fixtures are synthetic:** fixture events retain `synthetic=true` and are not included in live-run or measured-result claims. The five audited live runs contain only `synthetic=false` events.
- **Scripted proposals are not a live-proposal claim:** the worked five-candidate example is test-covered, but it has not been run live. `run-c01aaddcdae7` used live proposal agents instead.
- **An earlier proposal smoke failed:** `run-7d5aa09d66db` exhausted the proposal-agent turn budget and fell back to assumption-free candidates. It is retained as failure evidence, not used as proof of successful proposals.
- **Fresh recall was not uniformly successful:** `run-ef5b1835e756` accepted the infra candidate, but the performance candidate's evaluation ended with `outcome=error` at sequence 106.
- **The live frontier slice used two teams:** `run-c01aaddcdae7` started infra and performance proposal agents, not the three-team intended ceiling in `PROJECT_CONTEXT.md`.
- **Security boundary:** worktrees isolate files but are not a security sandbox. This submission does not claim they securely contain untrusted agent code.

## Inconsistencies and documentation gaps observed

- `CLAUDE.md` says controls for pause/fork are exposed "as implemented." The server has run-pause and agent-pause routes, but no fork route. The claims list names only implemented routes.
- `docs/coordination/STATUS.md` has a top-level "Last updated" line earlier than its newer frontier section. Treat section-local, clock-sourced times as the relevant history.
- `docs/coordination/DECISIONS.md` assigns the live `AgentPolicy` adapter to the evals owner in D-016, while `docs/evals/README.md` labels it "engine + evals." This ownership discrepancy is not resolved here.
- `docs/evals/README.md` says Cognee was not installed and credentials were absent in "this venv," while the core handoff reports Cognee configured in the core worktree. This appears worktree-specific, but the wording can be read as a repository-wide contradiction.
- `Orchestrator()` still defaults to reactive mode, while `scripts/demo_run.py` defaults to frontier mode. This is intentional and documented, but callers that bypass the launcher can observe a different default.
