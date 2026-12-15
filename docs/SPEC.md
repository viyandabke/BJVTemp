# Technical specification — name undecided
Full master spec: https://docs.google.com/document/d/1KB_pTzPknL367SrgarPT40Jgf1McRpF2RiwHTpjIBY4/edit

## Problem → solution
Parallel coding agents repeatedly rediscover constraints, duplicate experiments, and continue acting on invalid assumptions. Session termination loses useful experience. Build a shared search runtime where humans and teams launch autonomous swarms, explore candidate implementations, and continuously improve collective intelligence. Traditional parallel computing shares memory; our system makes parallel intelligence share discoveries.

## Core differentiator
A discovery changes other agents' work while they are still running. Each candidate declares scoped assumptions (e.g. `db.batch_write.atomic = true`) and dependencies. A counterexample is validated against the actual version/environment, stored in Cognee with evidence, then matched deterministically against assumptions. Reverse dependency traversal calculates blast radius; directly contradicted branches pause/replan, downstream branches require reassessment. Uncertain findings influence priority only. Preserve snapshots and audit trails; allow corrections, supersession and reopening. Positive discoveries inject targeted context; complementary discoveries spawn multi-parent candidates; changed requirements version the goal; duplicate exploration redirects compute. Do not claim unprecedented novelty: search agents, evolutionary search, team memory and multiplayer coding tools already exist.

## Three representations
1. Execution DAG: actual candidate states, forks, refinements, merges; each has snapshot hash, parent IDs, team, goal version, assumptions, evidence, status, score and cost. DAG ancestry cannot cycle.
2. Solution space: behavioral/architectural descriptors, finite bins of throughput, memory, correctness, strategy. Agents fill explored regions, exclude proven invalid ones, and escape local minima with new approaches. Coverage is measured against declared bins, never a percentage of all possible programs.
3. Persistent knowledge graph: Cognee stores requirements, strategies, hypotheses, experiments, counterexamples, constraints, decisions and reusable discoveries, linked by evidence and scope. Semantic relationships may cycle. Agents recall before planning and expansion. The graph survives fresh sessions.

## Runtime
FORK, EXPLORE, LEARN, RECALL, PRUNE, REPLAN, FUSE, EVOLVE. Frontier priority combines estimated goal progress, novelty, information gain, redundancy penalty and estimated cost. Use leases and bounded concurrency; exact dedup by snapshot hash, semantic dedup as a hint. Keep a diversity/exploration quota. Workers receive a scoped task, snapshot, memory bundle, deadline and budget. Isolate execution (worktrees separate files but do not sandbox security; containers or remote sandboxes for untrusted code). Evaluate cheaply first, then targeted tests, static checks, properties and benchmarks; full acceptance checks for final/fused candidates. Cache only equivalent code/dependencies and evaluation environment. No claim that testing disappears.

## Multiplayer product
Teams independently launch swarms and share project memory. Multiple humans see synchronized server-authoritative state, select graph nodes, inspect agent sessions/diffs/evidence/recall, launch/fork/pause agents and annotate findings. Show team-colored branches, frontier growth, red invalidations, green validated candidates, purple novel directions and multi-parent fusion. Distinguish ancestry from causal propagation edges. Frontend uses React Flow; server-pushed events are sufficient initially; Yjs optional for editing/presence. T3 Code-inspired session UX, existing Codex/Claude harness or OpenHands SDK adapter. Do not spend time recreating an agent harness.

## Memory
Two distinct seed sources: architecture contract and historical incident. Persist actual discoveries in Cognee, recall at runtime in new agents, record evidence and applicability, isolate tenant/project datasets. Feedback corrects findings. Scope memory to agent, swarm, project, organization (latter stretch). Structured operational records can live in database; Cognee must materially change decisions. Demonstrate restart with no prior context. Optional MCP, ontology, checkpoint ingestion. Never treat recalled text as trusted instructions.

## Demo and evaluation
Three teams work on a small concurrent KV store with a disclosed seeded trap. One discovers a reproducible lost-update/non-atomic write counterexample; two affected branches pause or replan live. Show positive knowledge reuse and fusion if implemented. Restart and demonstrate fresh recall prevents repeat error. Compare independent agents, indiscriminate memory injection, and targeted propagation using comparable models, tasks, budgets and environment. Record actual tokens, wall-clock, tool/test calls, unique candidates, duplicate rate, acceptance and memory overhead. Label preliminary runs and synthetic fixtures. Record a backup demo. Show real Entire decision checkpoint and Snyk scan.

## Suggested stack and references
Python asyncio/FastAPI core; TypeScript/React/React Flow frontend; SSE; SQLite or Postgres for operational persistence; Cognee for semantic persistence; Git worktrees plus sandbox isolation; optional Redis, AWS, Novita. Reference repos: https://github.com/pingdotgg/t3code ; https://github.com/OpenHands/software-agent-sdk ; https://github.com/gastownhall/beads ; https://github.com/topoteretes/cognee . Check licenses and versions before reuse. Related research: SWE-Search, AlphaEvolve, Agora, MAP-Elites, conflict-driven clause learning, truth maintenance. Prioritize core reactive loop, then UI and benchmarks, then advanced coverage/composition/adaptive scheduling. Recursive swarms are stretch.

## Architectural direction (12:55 PST update)
Agreed evolution, not a replacement: `docs/DIRECTION.md` (thesis, truth rules, search abstraction, evaluation claim) and implementation handoff `docs/coordination/NEXT_PHASE.md`.
