# Submission draft

Traditional parallel computing shares memory. Our runtime makes parallel intelligence share discoveries.

It is a domain-agnostic, conflict-driven search runtime for coding-agent teams. Agents propose strategies, declare which registered and executable predicates those strategies rely on, and enter a bounded frontier. Deterministic evaluators—not LLM judgment—decide whether evidence contradicts a declared assumption. The scheduler then targets only affected work.

**Agents declare which checkable predicates their strategy relies on; the runtime re-checks counterexamples deterministically and prunes or pauses only work whose declared assumptions are contradicted, now and in later sessions via Cognee.**

The live frontier run `run-c01aaddcdae7` used real proposal and coding agents with `synthetic=false` events. Six strategies were queued. Cognee recalled a prior `kv.batch_write.atomic` discovery; the runtime re-verified it on the current base snapshot, computed scoped impact, and pruned the three matching queued candidates before they started. The three candidates relying on the holding `kv.increment.atomic` predicate were leased and executed. The frontier is deliberately simple round-robin scheduling, not MAP-Elites.

The reactive live run `run-a2dcbf055915` shows the other path: a deterministic counterexample was learned and persisted, affected running work paused, and a child candidate replanned with the verified constraint. In the later fresh-process run `run-ef5b1835e756`, the persisted discovery ID was recalled; pre-flight also re-verified a recalled finding and changed agent context before execution. The explicit no-memory run `run-a41cbc905fa8` completed through degraded fallback by rediscovering the contradiction and replanning.

Strategies list the predicates they rely on separately from the ones they claim to repair. A repair claim never prunes work, but it is re-checked deterministically on the candidate's own snapshot (covered by a test, not yet seen in a live run).

The agent seed excludes the probe, predicate registry, README, and scripted examples, so coding agents do not receive the answer key. Live state is available through the HTTP graph and control endpoints and the ordered SSE event stream.

These are preliminary single-run demonstrations on a deliberately trapped workload. We do not claim measured token savings, formal soundness, or implemented Accelerate, Compose, or MAP-Elites operators.
