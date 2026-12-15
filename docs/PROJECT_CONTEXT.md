# Project context — name undecided

## Canonical definition

A collaborative runtime where coding-agent swarms explore a shared solution space, persist discoveries, and dynamically redirect relevant active agents based on newly acquired knowledge.

The primary innovation is live, targeted propagation of discoveries: negative constraints, positive reusable knowledge, and complementary implementations. Multiplayer, memory, and visualization are essential product surfaces, but they are not by themselves the novelty claim.

> Traditional parallel computing shares memory. Our system makes parallel intelligence share discoveries.

## Intended vertical slice

1. Three real agent branches declare structured assumptions and typed dependencies.
2. One branch produces a reproducible counterexample with snapshot and environment evidence.
3. A deterministic evaluator verifies the scoped discovery.
4. The scheduler computes direct contradictions and transitive downstream impact.
5. Affected active agents pause cooperatively, receive the evidence, genuinely replan, and continue.
6. Cognee persists the discovery and provenance.
7. A fresh agent with no prior conversation recalls the discovery and changes its initial plan or action.
8. Multiple browser clients observe the same server-authoritative event stream and solution graph.
9. If time permits, a positive discovery accelerates another branch and compatible work is fused and re-evaluated.

The emergency fallback is two agents, one verified contradiction, one real replan, one fresh-start recall, and a live graph. It is not the intended ceiling.

## Three representations

- **Execution DAG:** real candidate snapshots, forks, refinements, merges, attempts, costs, and statuses. Derivation ancestry cannot cycle.
- **Solution-space projection:** declared architectural or behavioral descriptors that show understood, invalidated, promising, and novel regions. Coverage is only calculated over explicit finite descriptors.
- **Persistent knowledge graph:** scoped assumptions, evidence, discoveries, strategies, correction history, and applicability stored through Cognee across fresh processes.

## Demonstration workload

The initial evaluation environment is a small concurrent key-value store. Infrastructure, performance, and security branches rely directly or transitively on the scoped assumption `kv.batch_write.atomic = true`. A deterministic concurrency test produces the disclosed planted counterexample. Runtime code must remain workload-independent.

## Evaluation truth standard

Compare equal-budget conditions: independent agents, indiscriminate shared memory, and targeted verified propagation. Primary success is a correct accepted outcome. Supporting observations include wall-clock time, tokens, cost, tool and test calls, duplicate or obsolete work, recall latency, memory overhead, and useful discoveries reused. Report sample sizes and limitations. Never mix synthetic fixture values into benchmark results.

## Team topology

- Core: agent adapters, worktrees, scheduler, event store, Cognee, API, integration.
- Evaluations: workload, evidence verifier, baselines, metrics, security scan.
- Frontend: live graph, multiplayer state, controls, sessions, memory inspector, metrics.

Shared Pydantic models generate JSON Schema and downstream TypeScript types. SSE carries server-to-client events; HTTP carries actions. SQLite is acceptable for the hackathon, behind repository interfaces.

## Eligibility constraints

The project targets Track 3, Multi-Agent Teams With Shared Memory. Required evidence includes two Cognee sources, real runtime recall, fresh-start persistence, load-bearing memory, and a genuine Entire decision checkpoint. The local baseline commit records the user-provided scaffold before implementation. No claim is made that earlier ideation was captured by Entire.
