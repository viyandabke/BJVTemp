# Groundhog

**Track 3: Multi-Agent Teams With Shared Memory**

> Traditional parallel computing shares memory. Our runtime makes parallel intelligence share discoveries.

Groundhog is a runtime in which several teams of coding agents share one Cognee memory, so no agent has to relive another agent's mistake. When one agent verifies a finding, the runtime changes what the other agents do while they are still running. A finding can pause another agent's work, prune strategies before they start, or shape the first plan of a session that starts later.

> **Developer preview:** the runtime and the workload interface work, but the public API is not yet stable.

**Contents:** [The problem](#the-problem-more-agents-dont-add-up) · [Our approach](#our-approach-treat-the-goal-as-a-search-space) · [Submission](#submission) · [Project summary](#project-summary) · [Seeing it in the UI](#seeing-it-in-the-ui) · [Evaluation results](#evaluation-results) · [Judging criteria](#judging-criteria) · [Run it](#run-it) · [Repository](#repository)

---

## The problem: more agents don't add up

Running coding agents in parallel is easy. Getting them to work as a team is not. Most swarms today are several independent agents pointed at one goal, and they don't share what they discover:

- **They rediscover the same things.** One agent learns that `batch_write` isn't atomic. The others find out again on their own, each paying the full cost.
- **They keep building on assumptions that have already been disproved.** Once a constraint is known to be false, every branch that relies on it is wasted work, and so is every branch that depends on those. Nothing tells them to stop.
- **They pile into the same approaches.** Without a shared map of what has been tried and what has been ruled out, agents repeat experiments and leave other directions unexplored.
- **They forget.** When a session ends, what the swarm learned ends with it, and the next session makes the same mistakes.

More agents add effort, but they don't add up to collective intelligence.

**Sharing everything doesn't fix this.** Broadcasting every finding to every agent is noisy and expensive, and it treats guesses as facts. In our seeded experiment, swarms that broadcast all of memory or retrieved it on demand had the same knowledge as Groundhog. They still wasted as much work as fully independent agents ([results](#2-efficiency-the-seeded-ae-experiment)).

## Our approach: treat the goal as a search space

Groundhog doesn't hand the goal to agents as one task. It treats the goal as a **space of possible solutions**. Teams of agents explore different parts of that space in parallel, and the runtime keeps track of what each part assumes and depends on.

1. **Split the goal into candidate strategies.** Proposal agents list strategies. Each strategy declares the assumptions it **relies on**, written as registered predicates such as `kv.batch_write.atomic`, and the ones it claims to **repair**. Candidates are linked by dependency edges when one builds on another's work.
2. **Explore in parallel, within a budget.** Candidates join a bounded frontier. Real coding agents from several teams work on them at the same time, each in its own git worktree.
3. **Verify, don't trust.** When an agent hits a failure, a trusted probe reproduces it on the real snapshot. An LLM's say-so is never enough. Only a reproduced failure becomes a finding.
4. **Prune along the dependencies.** The runtime matches the verified finding against the assumptions of every running and queued candidate, then follows dependency edges backwards to find everything downstream:
   - Running work that relies on the broken assumption **pauses and replans** with the evidence.
   - Queued work that relies on it is **pruned before it starts**.
   - Work that depends on affected work is **paused or marked for reassessment**.
   - Everything else **keeps going**.
5. **Remember across sessions.** The finding goes into Cognee with its evidence and scope. The next session recalls it and verifies it again on the current code, so its dead ends are cut off before any agent starts.

Knowledge isn't extra context stuffed into a prompt. It's a **control signal** that decides which work runs, pauses, or never starts.

**Results at a glance** (details and limits in [Evaluation results](#evaluation-results)):

- **29% fewer evaluations and 29% fewer agent steps** than independent agents, with zero wasted, stale or redundant work, in the seeded A–E experiment (scripted workers, same budget for every setup, graded by an independent oracle).
- **6.8× less context** than broadcasting memory.
- **Pruning precision and recall of 1.0**, with no false prunes.
- **Live, with real Claude Code agents and Cognee Cloud:** a fresh process recalled an earlier session's finding, verified it again, and pruned 3 of 6 strategies before any agent started (`run-c01aaddcdae7`).

---

## Submission

| Item | What we submit |
|---|---|
| **Working prototype** | A local demo. `scripts/demo_run.py --start` starts the API server and a live swarm: real Claude Code agents, Cognee Cloud, and an SQLite event log. `apps/web` draws the run live in the browser. See [Run it](#run-it). |
| **Source code** | Public GitHub repository `viyandabke/BJVTemp`, mirrored on Entire at `entire://aws-us-east-2.entire.io/gh/viyandabke/BJVTemp`, with checkpoints pushed to `origin`. It contains sample data only, and both seed sources are labelled synthetic. |
| **Project summary** | [Below](#project-summary). |
| **Checkpoint highlight** | **`01M9XTVCVFPB7C4CGA1ECSSES0`**, decision D-019: a claimed repair must hold on the candidate's own snapshot. The backup is `01M9XK0WYBNWPXYMD6YRT644DA`, decision D-007: the foundation contract freeze. |

```bash
entire checkpoint explain 01M9XTVCVFPB7C4CGA1ECSSES0
```

---

## Project summary

The problem and the approach are described [at the top](#the-problem-more-agents-dont-add-up). This section shows how the runtime implements them.

### How it works

```mermaid
flowchart LR
    subgraph UI["Workspace UI · apps/web"]
        WEB["Live graph, bets, board, search"]
    end
    subgraph API["FastAPI · apps/server/main.py"]
        RUNS["POST /runs · GET /runs/{id}/graph"]
        SSE["GET /runs/{id}/events · SSE"]
        MEM["POST /memory/feedback · GET /memory/recall"]
    end
    subgraph RT["Runtime · engine/runtime/orchestrator.py"]
        ORCH["Orchestrator: bounded frontier"]
        AG["Claude Code agents, one git worktree each"]
        EVAL["Trusted evaluator and probes"]
        IMP["Impact analysis: pause, replan, prune"]
    end
    subgraph MEMORY["Memory · engine/memory"]
        CM["CogneeMemory + durable outbox"]
        ONT["Ontology · swarm.ttl"]
    end
    subgraph EXT["Cognee Cloud"]
        DS[("Dataset per tenant/project")]
        MCP["cognee-mcp server · scripts/cognee_mcp.py"]
    end
    CP["Entire checkpoint 01M9XTVCVFPB7C4CGA1ECSSES0"]

    WEB <--> RUNS
    SSE --> WEB
    RUNS --> ORCH
    ORCH --> AG --> EVAL
    EVAL -- "verified discovery" --> IMP
    IMP --> ORCH
    EVAL -- "persist" --> CM
    ORCH -- "recall" --> CM
    MEM <--> CM
    ONT -. "ontology_key" .-> CM
    CM <--> DS
    AG -. "mcp__cognee__recall / remember" .-> MCP
    MCP <--> DS
    CP -- "scripts/checkpoint_memory.py" --> CM

    classDef ui fill:#1f6feb,stroke:#0b3d91,color:#fff
    classDef api fill:#8957e5,stroke:#4c2889,color:#fff
    classDef rt fill:#2da44e,stroke:#116329,color:#fff
    classDef mem fill:#d29922,stroke:#7d4e00,color:#fff
    classDef ext fill:#cf222e,stroke:#82071e,color:#fff
    classDef entire fill:#24292f,stroke:#000,color:#fff
    class WEB ui
    class RUNS,SSE,MEM api
    class ORCH,AG,EVAL,IMP rt
    class CM,ONT mem
    class DS,MCP ext
    class CP entire
```

1. **Agents propose.** Before any code is written, proposal agents (headless Claude Code) list strategies. Each strategy declares which registered predicates it **relies on**, for example `kv.batch_write.atomic`, and which predicates it claims to **repair**.
2. **A bounded frontier queues the strategies.** Each strategy becomes a queued candidate, and a scheduler leases a fixed number at a time. Each leased candidate runs a real coding agent in its own git worktree.
3. **Deterministic checks decide.** A trusted probe, not an LLM, turns a failure into a scoped counterexample. The counterexample records:
   - the predicate and the observed value
   - the snapshot, environment and evaluator version
   - evidence with a checksum
   - a reproduction command
4. **Impact analysis acts only on affected work.**
   - Running candidates that rely on the contradicted assumption pause, and a child candidate replans with the evidence.
   - Queued candidates that rely on it are pruned before they start.
   - Work that doesn't rely on it continues.
5. **Cognee persists the finding, and the next session starts from it.** A fresh process recalls the finding and verifies it again on the current snapshot. Only then can it change the plan.

```mermaid
sequenceDiagram
    autonumber
    participant P as Proposal agent
    participant O as Orchestrator
    participant A as Coding agent (worktree)
    participant E as Trusted probe
    participant C as Cognee
    participant F as Fresh process
    P->>O: strategies with relies_on and repairs
    O->>A: lease candidate from the bounded frontier
    A->>E: run the candidate's snapshot
    E-->>O: scoped counterexample (predicate, snapshot, evidence, repro)
    O->>C: persist verified discovery
    O->>O: impact analysis
    Note over O: relies on it and running: pause + replan<br/>relies on it and queued: prune<br/>claims to repair it: must hold on its own snapshot
    F->>C: recall at startup
    C-->>F: discovery (untrusted)
    F->>E: verify again on the current snapshot
    E-->>F: still holds, so the plan changes
```

The truth rule is *LLMs propose; deterministic checks enforce*. It has four parts:

- A single failing test never invalidates a whole family of strategies.
- An unregistered hypothesis can change priority but can never prune work.
- A strategy is never pruned for a predicate it claims to repair. Instead, the repair is checked on the candidate's own snapshot, and the candidate fails if the predicate still doesn't hold.
- Recalled memory is untrusted until it is verified again.

### Data sources and Cognee datasets

**Seed sources.** Two separate seed sources are ingested into Cognee at runtime (`_ingest_sources_once` in `engine/runtime/orchestrator.py`). Both are labelled as synthetic samples.

| Source ID | Kind | Content |
|---|---|---|
| `architecture-contract` | `architecture_contract` | The KV store must preserve every increment under concurrent updates. Atomicity of `batch_write` must be verified for the specific backend version. |
| `historical-failure` | `incident` | A past incident lost updates in an unprotected read-modify-write sequence. It is recorded as a hypothesis, not proof. |

**Runtime discoveries.** Each verified finding is written to Cognee as it occurs. A record starts with a fenced header, followed by text a person can read. The header holds:

- the discovery ID
- the contradicted assumption
- the applicability scope: tenant, project, repository, snapshot, environment and components
- the evidence IDs
- who found it
- the confidence
- `superseded_by`, if the finding was later replaced

**Datasets.** There is one dataset per tenant and project, named `swarm_<tenant>_<project>`:

- `swarm_local_tenant_local_project` for the default demo run
- `swarm_tenant_evals_project_seeded_kv_fresh_recall` for the live gate run by the evals owner

**Isolation.** A recall queries only the caller's dataset. The runtime also drops any result tagged with another dataset.

### Ontology grounding

Cognee's default entity extraction knows nothing about swarms. We give it our own vocabulary, so that the graph it builds from our records uses the runtime's entities and relations instead of generic ones.

**The ontology.** [`engine/memory/ontology/swarm.ttl`](engine/memory/ontology/swarm.ttl) is a small OWL/RDF ontology, registered in Cognee under the key `swarm-engineering-v1`. It maps one-to-one onto the runtime's concepts:

| Classes | What they are in the runtime |
|---|---|
| `Discovery`, `Evidence` | A verified finding and the probe output or test result behind it |
| `Constraint`, with subclass `Predicate` | An architecture contract, and a deterministic, checkable statement such as `kv.batch_write.atomic` |
| `Candidate`, `Agent`, `Team` | A strategy attempt, the coding agent working on it, and its team |
| `Source`, with subclass `Incident` | The ingested seed documents |
| `Decision`, `Checkpoint` | A recorded team decision such as D-019, and the Entire checkpoint it was made in |

| Relation | Meaning |
|---|---|
| `Discovery contradicts Constraint` | A finding refutes an assumption |
| `Discovery evidenced_by Evidence` | The evidence behind a finding |
| `Discovery discovered_by Agent` | Who found it |
| `Candidate relies_on Predicate` | What a strategy needs to stay true. This is what impact analysis prunes on. |
| `Candidate repairs Predicate` | What a strategy claims to make true. It is never pruned for this; the claim is checked after the run (D-019). |
| `Decision recorded_in_checkpoint Checkpoint` | Links team decisions to Entire provenance |
| `Agent member_of Team`, `Agent works_on Candidate` | The swarm's structure |

The `relies_on` / `repairs` split is the same distinction decision D-019 introduced in the scheduler. The memory graph and the runtime use the same terms for it.

**How it's wired** (`engine/memory/ontology.py`, `engine/memory/cognee_memory.py`):

1. Before the first write, `CogneeMemory.ensure_ontology()` lists the ontologies already in Cognee Cloud. If `swarm-engineering-v1` is missing, it uploads `swarm.ttl` once through `POST /api/v1/ontologies`.
2. Every write to `/api/v1/remember` then carries `ontology_key=swarm-engineering-v1`. This covers seed sources, discoveries, feedback and checkpoint excerpts. Cognee's `CloudClient` 1.6.13 doesn't forward `ontology_key`, so a small subclass, `GroundedCloudClient`, sends it.
3. Grounding is on by default. `COGNEE_ONTOLOGY=off` turns it off.

**Failure handling.** If the upload fails, writes continue without grounding. The failure is recorded in `ontology_status="failed"` with a scrubbed error message, and a write is never reported as grounded when it wasn't. Five tests in `tests/memory/test_ontology.py` cover this:

- the ontology declares the expected classes and relations
- it is uploaded once, and every later write is grounded
- an existing ontology is not uploaded again
- an upload failure falls back to ungrounded writes and reports it
- grounding is off when no key is set

**Verified live** against Cognee Cloud: the ontology is listed as `swarm-engineering-v1`, and a grounded write was accepted and indexed.

**Limits:**

- We haven't yet checked that Cognee types the resulting graph nodes with these classes.
- Recall uses `CHUNKS` search, not graph traversal, so the runtime's pruning decisions don't depend on the ontology. They depend on the fenced record headers and the deterministic verifier.
- The ontology improves the shared graph for exploration, and for agents that query it through MCP. It is not part of the enforcement path.

### How agents use memory at runtime

```mermaid
flowchart LR
    W["remember: discovery, source, feedback"] --> PW["outbox: pending_write"]
    PW -- "POST /remember" --> PI["outbox: pending_index"]
    PI -- "seen in recall" --> D["done: searchable"]
    D --> R["runtime recall: proposals, replans, fresh runs"]
    R --> FB["feedback: confirm / correct / retract"]
    FB --> W
    D --> RS["recalled after restart"]
    classDef s fill:#d29922,stroke:#7d4e00,color:#fff
    classDef g fill:#2da44e,stroke:#116329,color:#fff
    class W,PW,PI s
    class D,R,FB,RS g
```

**Shared memory.** Every agent role reads and writes the same project dataset through `CogneeMemory` (`engine/memory/cognee_memory.py`), which calls Cognee Cloud's `/remember` and `/recall`. The roles are proposal agents, the coding agents of each team, replan agents, and agents in later fresh processes.

**When the runtime reads and writes.**

- It recalls before planning and again in a pre-flight check.
- It writes a discovery as soon as the discovery is verified.
- A durable SQLite outbox holds every write until Cognee confirms the record is searchable. A write never silently succeeds.

**Recalled text is untrusted.** Only IDs that match a strict pattern are parsed out of it. A recalled finding has to be verified again on the current snapshot before it can prune anything.

**Live runs.** These runs used real Claude agents and Cognee Cloud, and every event is labelled `synthetic=false`:

| Run | What memory did |
|---|---|
| `run-a2dcbf055915` | The infra candidate failed the trusted probe. The runtime verified the discovery and wrote it to Cognee, and the performance agent was **paused live**. A replan agent made `batch_write` atomic, and the replanned candidate passed and was accepted. |
| `run-ef5b1835e756` (fresh process) | Recalled the **exact discovery ID** that the previous run wrote and verified it again in pre-flight. Both teams started with the constraint, so the run needed no pause and no replan. |
| `run-c01aaddcdae7` (frontier) | Six strategies were queued. The pre-flight check recalled the Cognee finding and verified it again. The **3 strategies that relied on the broken assumption were pruned before any agent started**. The other 3 ran and all passed. |
| `run-a41cbc905fa8` (`--no-memory`) | Control run without memory. The swarm had to rediscover the contradiction and pause and replan again. |

### How we used Entire

**Entire was enabled before any agent changed code.** The scaffold we started from is recorded as a separate baseline commit, `b11ea59`. We don't claim that Entire captured it.

**Several agents and several people.**

- Two agent types: 58 Claude Code checkpoints and 12 Codex checkpoints.
- Three human contributors.
- 90 checkpoint refs pushed to `origin`.
- Commits carry `Entire-Checkpoint:` trailers, so every change traces back to the session and prompt that produced it.

**Handoffs between agents.** A Codex session built the orchestrator. A Claude Code "core lead" session reviewed and merged it. The lead role passed between sessions at 12:15 and again at 13:30. Each handoff used a written brief (`docs/coordination/CORE_HANDOFF.md`, `LEAD_HANDOFF_1330.md`), checked against `entire session list`.

**The decision story** behind checkpoint **`01M9XTVCVFPB7C4CGA1ECSSES0`**:

1. **Tried.** Agents declared which predicates each strategy relies on. In `run-c01aaddcdae7`, the runtime pruned 3 of 6 strategies before they started. One of them, `single-lock-batch-fix`, was trying to repair the broken predicate, so pruning it was wrong.
2. **Learned.** We separated `repairs` from `relies_on` in checkpoint `01M9XTCA33P23ZWN1G24N450BK`. The next live run, `run-cc411e19421f`, showed the opposite failure. A strategy claimed to repair `batch_write`, left it broken (the trusted probe counted 8 of 32), and **passed**.
3. **Changed.** A claimed repair is now checked on the candidate's own snapshot, and the candidate fails if the predicate still doesn't hold. This checkpoint records the rule in `docs/coordination/DECISIONS.md` together with the code and its test.

The project applied its own principle to itself: LLMs propose and deterministic checks enforce, even when the LLM says it fixed something.

### Bonus criteria

| Bonus | Status |
|---|---|
| Shared memory across agents and teams | ✅ One Cognee dataset per project, read and written by every agent role. |
| Real actions | ✅ Agents edit real worktrees and trusted probes run. Pause, prune and replan happen live. |
| Visible memory | ✅ The UI shows when each finding was saved, how many times it was recalled, and links to the work it affected. |
| Memory that learns | ✅ `POST /memory/feedback` writes corrections into Cognee; `GET /memory/recall` returns them after a restart. |
| App explains its own development | ✅ The D-019 checkpoint `01M9XTVCVFPB7C4CGA1ECSSES0` is loaded into Cognee and recalled with its ID from a fresh process (`scripts/checkpoint_memory.py`). |
| Cognee MCP server | ✅ Agents call `recall` and `remember` through the official `cognee-mcp` server, connected to Cognee Cloud (`scripts/cognee_mcp.py`). The API key stays in the server. |
| Ontology grounding | ✅ A domain ontology of our entities and relations (`engine/memory/ontology/swarm.ttl`, key `swarm-engineering-v1`) is uploaded to Cognee and sent with every write. We haven't yet checked how Cognee types the resulting nodes. See [Ontology grounding](#ontology-grounding). |
| Snyk | ✅ Code: 0 high, 0 medium, 28 low. Dependencies: 120 → 17; 16 have no fixed release (see [Security](#security-5)). |
| Entire Trails | ✅ Trail #1 "Snyk Code security fixes" on `gh/viyandabke` ([trail](https://entire.com/gh/viyandabke/-/trails/1)) tracked the Snyk remediation. Its change `BJVTemp/1` is **closed**: the fixes landed on `main` in `d868b26` and `292e06f`, and the trail has 0 open findings. |

---

## Seeing it in the UI

Groundhog's ideas are abstract: declared assumptions, verified counterexamples, impact analysis, and memory that outlives a session. The web app (`apps/web`) turns them into something you can follow in a couple of minutes without reading code or logs.

**Every pixel comes from a real event.** The page reads the same ordered event stream the runtime writes (`GET /runs/{id}/events` over SSE). `model.js` replays the stream into state and into one plain English sentence per event. Nothing on screen is drawn from a separate model of the run, so what you see is what the runtime did. Runs whose events are marked `synthetic` say so in the status pill.

### Questions and where to look

| If you want to know… | Look at |
|---|---|
| What the swarm is trying to build, and what it's doing right now | The **Goal / Now** panel above every view, and the one-sentence caption under it |
| Which assumption broke, and what it took down with it | The **Assumptions** view: one row per predicate (for example `kv.batch_write.atomic`). When a verified finding refutes it, the row is crossed out with every plan that relied on it. |
| How one finding spread through the teams | The **Search** view: findings sit in a knowledge band above the team lanes, with dashed coloured lines down to the work they hit. Grey solid lines are ancestry. Stopped work collapses to a ghost. |
| Whether memory did anything | Purple. Findings recalled from an earlier session come out of the **memory rail**. Each finding's card says whether it was saved and how many times it was recalled. **So far** counts the memory lookups that returned an earlier finding. |
| How far each team has got | The **Map**: the goal is a green field, and each team's slice fills from the centre as its work passes checks. Running agents sit on the frontier. Pruned work pops out of the space. **How is this drawn?** explains the picture with the run's own numbers. |
| Where each piece of work stands | The **Team board**: one column per team, cards moving from Waiting to Being worked on to Passed checks or Stopped |
| What one agent actually did | The **agent bar**: follow a team or a single agent. Its card shows its session as the runtime saw it, step by step. |
| In what order it all happened | The **timeline**: Play replays the run and slows down on the steps that matter. **What happened** lists every event as a sentence; click one to jump there. Routine agent output is hidden unless you ask for it. |

### One colour language

The same colours mean the same thing in every view, so a judge who learns them once can read any view:

- **Red:** an assumption refuted, or work pruned before it started
- **Amber:** work that depends on hit work and needs reassessing
- **Purple:** memory, either a finding saved or recalled, or a constraint handed to a replan
- **Green:** the goal, and work that passed its checks
- **Team colours:** which team owns the work

### Acting, not only watching

The same page drives the runtime:

- Start a run from an objective.
- Pause the whole run.
- Send a prompt that widens the goal. The goal is versioned and the map grows.

Several browsers can open the same run at once, and all of them see the same server-authoritative state. The run picker lists live runs from `GET /runs`, and deep links (`?run=<id>&view=search&at=<step>`) open a run at a given view and step.

### The demo, in the UI

1. **Swarm 1: three teams harden a concurrent KV store.** One team's check refutes `kv.batch_write.atomic`. In the Assumptions view the row turns red. The running plan that relied on it is paused, and a queued plan that relied on it is pruned before it starts.
2. **Swarm 2: a fresh session in the same project memory.** The finding comes out of the memory rail in purple before any agent starts, and the affected plans are crossed out without being run.
3. **Swarm 3: scale.** The same views stay readable with more than 200 agents started.

These three walkthroughs ship with the page so the story can be told without network access. They are synthetic, and the status pill says so. The evidence is the live runs listed in [How agents use memory at runtime](#how-agents-use-memory-at-runtime). Any of them opens in the same views by ID or from the **Live runs** list.

---

## Evaluation results

The offline results were rerun on `main` on Dec 15, 2026: **300 tests passed and 5 were skipped**. The live Cognee gate was recorded on Dec 15 at 13:57 PST. Details are in [`docs/evals/RESULTS.md`](docs/evals/RESULTS.md).

### 1. Correctness ladder

Run it with `python -m evals ladder`. Each level assumes the levels below it pass, and every offline level passes.

| Level | What it checks | Result |
|---|---|---|
| L0–L2 | The workload is well formed. The planted bug produces the same counterexample in a fresh process. The reference fix passes with 40 different seeds. | ✅ 25/25 |
| L3 | **Anti-cheat.** A candidate can't pass by retrying until the probe succeeds, by bypassing the backend, or by detecting the test harness. | ✅ 6/6 |
| L4 | Results are typed and carry checksummed evidence. An error never counts as a pass. Candidate code can't see host secrets. | ✅ 8/8 |
| L5 | A finding is verified only if its evidence is intact, in scope, reproduces the failure, and is cleared by the reference fix. | ✅ 13/13 |
| L6 | A verified discovery reaches every direct and transitive dependent, and nothing else. | ✅ 4/4 |
| L7 | A readiness gate never reports a pass it didn't observe. | ✅ 6/6 |
| L8–L15 | The benchmark format, the A–E experiment, edge cases, the runtime adapter, the live agent policy and the AsynCodeBench adapter. | ✅ 36 passed, 3 skipped (the skipped tests need live Cognee or a benchmark checkout) |

All four adversarial edge cases in L10 pass:

- **Version mismatch.** Evidence from version 1.0.0 was rejected for a branch on 2.0.0.
- **Fabricated claim.** A made-up claim was rejected because its evidence was missing, tampered with, or didn't reproduce the failure.
- **Unrelated agent.** An agent that doesn't rely on the assumption was left alone.
- **Supersession.** When a finding was superseded, the work it had paused was reopened exactly.

### 2. Efficiency: the seeded A–E experiment

Run it with `python -m evals experiment`. Four workers run on the planted bug:

- **infra** finds the bug.
- **perf** relies on the broken assumption directly.
- **sec-dep** depends on the performance team's work.
- **sec-indep** doesn't rely on the assumption.

Every setup gets the same budget. An independent oracle re-runs the predicate check on every snapshot and grades the result.

| Setup | Evaluations | Agent steps | Wasted evaluations | Stale steps | Redundant evaluations | Context sent (chars) | Ticks |
|---|---|---|---|---|---|---|---|
| A: single agent | 6 | 18 | 1 | 3 | 0 | 0 | 19 |
| B: independent swarm | 7 | 21 | 2 | 2 | 1 | 0 | 8 |
| C: broadcast all memory | 7 | 17 | 2 | 2 | 1 | 35,860 | 7 |
| D: retrieval only | 7 | 17 | 2 | 2 | 1 | 14,804 | 7 |
| **E: this runtime** | **5** | **15** | **0** | **0** | **0** | **5,253** | **7** |
| E without pausing | 7 | 17 | 2 | 2 | 1 | 5,253 | 7 |

Every setup reached the correct result. Setup E pruned with precision and recall of **1.0**, made **no false prunes**, and delivered the finding to affected workers with **0 ticks** of delay.

**What this shows**

- **Sharing memory isn't enough. Acting on it is what removes waste.**
  - Broadcasting (C) and retrieval (D) had the same knowledge as E and still wasted 2 evaluations, as many as independent agents (B).
  - "E without pausing" had the same knowledge and the same context size as E, and its waste came back.
  - What removes the waste is pausing affected work while it runs.
- **Targeted sharing beats broadcasting.** E sent **6.8× less context** than broadcasting and wasted nothing. Compared with independent agents, it ran **29% fewer evaluations and 29% fewer agent steps**.
- **Pausing is precise.**
  - The performance worker paused directly.
  - The dependent security worker paused through its dependency on the performance worker.
  - The independent security worker finished untouched.
- **A swarm is faster, and with this runtime it wastes nothing.** Every swarm finished in 7–8 ticks, compared with 19 for a single agent. Only E did it with no wasted work.

### 3. Live gates

Run them with `EVALS_COGNEE_LIVE=1 python -m evals gates`.

- **`memory_load_bearing`: ✅ passed live** against Cognee Cloud.
  1. One process verified a finding, saved it, and exited.
  2. A new process with memory recalled the finding in **1.4 s** and chose the safe strategy, `perf-2`.
  3. The same planner without memory chose `perf-1`, which builds on the broken assumption.
- `two_distinct_sources` ✅ · `entire_checkpoints` ✅ · `no_tracked_secrets` ✅ (214 files scanned) · `fixture_events_synthetic` ✅
- **AsynCodeBench.** The harness is wired up, and its dependency metrics match the official harness. It has only been run with a no-op agent, so it shows that the measurement pipeline works and nothing more.

### Limits of these results

- **The A–E workers are scripted, not LLM agents,** so part of the savings comes from how the scenario is built. The evaluations, verification, impact analysis and oracle are real executions, but tokens and cost were not measured.
- **The three trials are deterministic replicates,** so they are not independent samples.
- **The live runs are single runs.** They demonstrate the mechanism, not a statistically measured saving.
- **A matched comparison with real LLM agents is built but hasn't run.** It would compare independent agents (B) with this runtime (E) and account for tokens.
- **The bug in the workload is planted on purpose, and we disclose it.** Agents' trajectories are not scripted, and agents never see the answer key: the probe, the predicate registry, the workload README and the example proposals are excluded from their seed.

---

## Judging criteria

### Depth of Cognee integration (25%)

*Graph memory that is load-bearing, recalled at runtime and persistent across sessions.*

- **Recalled at runtime, in the control path.**
  - Every run ingests the two seed sources.
  - The runtime recalls before planning and again in pre-flight.
  - It writes each verified discovery as soon as the discovery exists.
- **Load-bearing.**
  - Recalled knowledge decides which agents run at all: in `run-c01aaddcdae7`, 3 of 6 strategies were pruned before they started.
  - The `memory_load_bearing` gate shows that memory changes a fresh process's first action.
- **Persistent across sessions.**
  - `run-a2dcbf055915` wrote discovery `discovery-6c40e58212b04dd0b337c536ae2943ff` to Cognee.
  - `run-ef5b1835e756`, a brand-new process, recalled that exact ID.
  - Because of it, that run started with the constraint and never needed to pause or replan.
- **Shared, with isolation per tenant.**
  - There is one dataset per tenant and project, and every agent role reads and writes it.
  - Recall drops results from any other dataset.
- **Reliable.**
  - Fenced headers keep IDs intact through the round trip to Cognee.
  - A durable outbox holds writes until Cognee confirms them as searchable.
  - A failed recall returns `degraded=True` with the error, never an empty success.
- **Limits.**
  - Recall uses Cognee's `CHUNKS` search, not graph traversal.
  - The runtime itself uses the SDK; MCP is opt-in for agents (`SWARM_COGNEE_MCP_URL`).
  - Writes are sent with our ontology, but we haven't checked how Cognee types the resulting nodes (see [Ontology grounding](#ontology-grounding)).

### Technical execution (25%)

*A working demo, clean architecture, sensible error handling.*

- **The demo works.**
  - There are five live runs, and every event in them is `synthetic=false`.
  - 300 tests pass, and every offline level of the eval ladder (L0–L15) passes.
  - The API serves `GET /health`, `GET /runs` (lists live runs for the UI picker), `POST /runs`, `GET /runs/{id}`, `GET /runs/{id}/graph`, a resumable SSE stream at `GET /runs/{id}/events`, `POST /runs/{id}/pause` and `POST /agents/{id}/pause`.
- **The architecture is clean.**
  - Ports and adapters (`engine/ports.py`) cover the event store, workspaces, memory, the agent provider, the evaluator and the run controller.
  - Pydantic models are the single source of truth, and the JSON Schema in `packages/contracts/` is generated from them.
  - The runtime doesn't depend on any domain. Workloads are `workload.json` manifests, and two unrelated workloads, `kvstore` and `slug`, run through the same code path.
  - Changes to shared interfaces are recorded as decisions (D-001 to D-019).
- **Errors are handled sensibly.**
  - A failed Cognee write returns `failed` and is retried from the outbox.
  - Errors are scrubbed of secrets before they are reported.
  - An evaluation error never counts as a pass.
  - The explicit `--no-memory` fallback still completes the run by rediscovering the contradiction (`run-a41cbc905fa8`).

### Real-world impact (20%)

*A real bottleneck solved, with a clear user and measurable time saved.*

- **The user** is an engineering team running several coding agents in parallel, such as Claude Code or Codex swarms.
- **The bottleneck** is that agents keep building on assumptions a teammate has already disproved, and they forget everything between sessions.
- **Measured savings.**
  - Compared with independent agents: 29% fewer evaluations and 29% fewer agent steps, with zero wasted, stale or redundant work.
  - Compared with broadcasting memory: 6.8× less context.
  - Pruning precision and recall are 1.0.
  - Live, half the strategies in `run-c01aaddcdae7` never had to start. A fresh session with memory skipped the pause-and-replan cycle that the no-memory run had to repeat.
- **Why this matters.** "E without pausing" had the same knowledge as E and still wasted work. Sharing context alone doesn't save effort; acting on findings while agents run does. That is what separates this runtime from shared memory alone.
- **Limits.** These are the scripted A–E results and single live runs. We have not yet measured tokens or wall-clock time with real LLM agents against a baseline.

### Use of Entire (15%)

*A clear decision story from a real checkpoint.*

- **The decision story** is D-019, checkpoint `01M9XTVCVFPB7C4CGA1ECSSES0`, told [above](#how-we-used-entire). We tried agent-declared assumptions, learned from two live runs that both an unfair prune and a false pass could happen, and changed the rule so that claimed repairs are checked deterministically.
- **Provenance from the start.** Entire was enabled before any agent changed code. Two agent types (Claude Code and Codex) and three people worked through it, with 90 checkpoint refs pushed and an `Entire-Checkpoint:` trailer on each commit.
- **Handoffs between agents.** The orchestrator went from a Codex build session to a Claude Code lead session that reviewed and merged it, and the lead role later passed between sessions.
- **Limits.**
  - Trail #1 tracked and closed the Snyk fixes, but no review agent was configured on it, so it never raised a finding for us to act on.
  - Only the D-019 checkpoint is fed back into the app (via `scripts/checkpoint_memory.py`). The runtime doesn't emit `checkpoint.linked` events yet.
  - Handoffs used written briefs, not `entire session resume`.

### Demo and storytelling (10%)

*A clear before-and-after, visible memory, a tight live demo.*

- **Before.** Run without memory (`--no-memory`). The infra agent finds the atomicity bug, and the performance agent is paused live: a red line on the map.
- **After.** Restart with no context. Cognee recalls the finding, the runtime verifies it again, and the **Assumptions** view crosses out the affected strategies before any agent starts.
- **Visible memory.** Each finding shows when it was saved to memory and how many times it was recalled. Purple lines connect it to the memory store and to the work it affected. The **So far** panel counts the memory lookups that returned an earlier finding.
- **Digestible.** Every view is built from the runtime's own event stream, uses one colour language, and captions each step in a plain sentence. See [Seeing it in the UI](#seeing-it-in-the-ui).
- **Backup.** The UI includes recorded walkthroughs. They are synthetic and labelled as such in the UI.

### Security (5%)

*Code is free of security vulnerabilities.*

- **Controls.**
  - Agents get an allowlisted environment that contains no API keys.
  - Candidate code runs in a scrubbed `python -I` subprocess with a timeout, and a test checks that it can't read host secrets.
  - The `no_tracked_secrets` gate passes, and a secret scan runs before every push.
  - Recalled memory is never treated as instructions.
- **Snyk status.** Details in [`docs/security/SNYK.md`](docs/security/SNYK.md).

  | Scan | First scan | Now | What's left |
  |---|---|---|---|
  | **Snyk Code** (our code, static analysis) | 3 medium | **0 high, 0 medium**, 28 low | 28 low path-traversal notes on file paths that the operator chooses when running local CLI, script and test commands. None comes from a web request. |
  | **Snyk Open Source** (dependencies) | 120 issues: 10 critical, 67 high, 38 medium, 5 low | **17 issues**: 2 critical, 5 high, 9 medium, 1 low | 16 have no fixed release upstream. 1 (gunicorn) is blocked by Cognee's version pin. |

  - **Code fixes** are in commit `d868b26`:
    - **Command injection:** the AsynCodeBench runner uses a constant `bash -c` program and passes CLI values as positional arguments.
    - **Open redirect:** the web app's `127.0.0.1` → `localhost` redirect is removed, and the API's CORS allowlist accepts `127.0.0.1` origins instead.
    - **Tar slip:** every tar member is checked to stay inside the destination before extraction, and the `data` filter is still applied.
  - **Dependency fixes.** Upgraded to Cognee 1.6.13, which relaxed the version pins that blocked the fixes. Added minimum versions in `requirements.txt`: pillow ≥ 13, litellm ≥ 1.108, pypdf ≥ 7.2, filelock ≥ 4.2.12, cryptography ≥ 50. `pip check` is clean.
  - **What remains:**
    - 16 issues in orjson, litellm, httpx, pillow, pyyaml, loguru and setuptools have no fixed release yet.
    - Gunicorn's fix is in 27.0.0, but Cognee requires a version below 24. The app serves with Uvicorn and doesn't run Gunicorn or a LiteLLM proxy. This is context, not a claim that these issues can't be triggered: we haven't checked whether they can be.
  - **Verified:**
    - Snyk Code was rescanned at 15:47 PST and Snyk Open Source at 15:55 PST, both after the fixes.
    - The three code fixes were reviewed, and the server and AsynCodeBench adapter tests pass on `main`.
  - **Reproduce:**

    ```bash
    snyk code test
    snyk test --file=requirements.txt --package-manager=pip --command=.venv/bin/python
    ```

- **Not claimed.** Git worktrees separate files, but they are not a security sandbox.

---

## Run it

Python 3.11+ is recommended. On Apple Silicon use a native arm64 Python (for example `uv venv --python cpython-3.12-macos-aarch64`), because Cognee 1.6.13's lancedb and onnxruntime wheels are arm64-only on macOS. Put `COGNEE_SERVICE_URL` and `COGNEE_API_KEY` in a gitignored `.env`; see `.env.example`. Agents run through the installed `claude` CLI.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q                                              # 300 passed, 5 skipped

# Live demo: API server plus one live swarm run (Cognee on, frontier mode)
python scripts/demo_run.py --start
python scripts/demo_run.py --start --no-memory         # "before": no recall

# Fresh process, no prior context: recall changes the plan
python scripts/demo_fresh_recall.py

# Web UI (second terminal), then open http://localhost:5173 and pick a live run
sh apps/web/serve.sh

# Evaluations
python -m evals ladder
python -m evals experiment
python -m evals cases
EVALS_COGNEE_LIVE=1 python -m evals gates
```

### Define a workload

1. Copy [`workloads/workload.example.json`](workloads/workload.example.json) to `workloads/<name>/workload.json`.
2. Add the files it references, following [`workloads/README.md`](workloads/README.md).

A probe exits `0` when its predicate holds. When it reproduces a counterexample, it exits `1` and prints a final JSON object containing `{"predicate": "<key>", "holds": false}`.

```bash
python scripts/demo_run.py --mode frontier --workload slug --no-memory
```

The runtime hides answer keys that belong to the workload from agent seeds. It restores the trusted evaluator files before checking candidate snapshots. Reactive mode is the legacy path and works only with `kvstore`.

---

## Repository

```text
apps/server/          FastAPI control plane and SSE event streaming
apps/web/             Multiplayer web workspace (plain HTML/CSS/JS, no build step)
engine/               Domain models, orchestrator, scheduler, Cognee memory, event store
evals/                Deterministic evaluator, readiness gates, A–E experiment, AsynCodeBench adapter
workloads/            Workload manifests, seeds, predicate registries and trusted probes
fixtures/             Synthetic sample sources and fixture events (labelled synthetic=true)
packages/contracts/   Generated JSON Schema shared across components
docs/                 Spec, direction, decisions, eval results, security, submission audit
tests/                Contract, runtime, memory, server, workload and eval tests
```

Further reading:

- [Project context](docs/PROJECT_CONTEXT.md)
- [Architectural direction](docs/DIRECTION.md)
- [Decision log](docs/coordination/DECISIONS.md)
- [Evaluation results](docs/evals/RESULTS.md)
- [Submission claims audit](docs/submission/CLAIMS.md)
- [Disclosures](docs/submission/DISCLOSURES.md)
- [Agent operating guide](AGENTS.md)
- [Full specification](InitialSpec.md)

Before agent work, run `entire status`. Use a dedicated branch or worktree, keep secrets in a gitignored `.env`, and never report synthetic fixtures as real executions or benchmarks.

## License

Licensed under the [Apache License 2.0](LICENSE).
