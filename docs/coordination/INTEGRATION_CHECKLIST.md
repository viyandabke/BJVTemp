# Integration Gates

This checklist is owned by the integration facilitator. A workstream report is evidence, not proof; rerun the named verification before advancing a gate.

## Shared rules

- `InitialSpec.md` and `docs/PROJECT_CONTEXT.md` are product authority.
- Pydantic models are the canonical contracts; JSON Schema and TypeScript types are generated artifacts.
- Shared contract changes require a recorded decision and notification to every affected owner.
- Runtime state is server-authoritative and emitted as ordered, replayable, idempotent events.
- Only verified, scoped contradictions can automatically pause work.
- Cognee recall/write must be real and load-bearing; fixtures never substitute for it.
- Synthetic data is always labeled and never included in measured benchmark results.
- Do not push, merge to the primary branch, publish, or submit without the project owner's authorization.

## Gate 0: Provenance and ownership ready

- [ ] Entire CLI is installed, authenticated, enabled, and hooks are trusted.
- [ ] A pre-implementation baseline commit records the downloaded scaffold honestly.
- [ ] Current implementation work produces a real Entire pending/checkpoint session.
- [ ] Repository root layout is canonical and no `BJVTemp-starter/` paths remain.
- [ ] Core, evaluation, and frontend owned/prohibited paths are documented.
- [ ] Each teammate received their standalone brief.
- [ ] No credentials, `.env`, private transcripts, or raw tokens are tracked.

Evidence:

```bash
entire status
git status --short --branch
git ls-files | rg '(^|/)BJVTemp-starter/'
git grep -nE '(api[_-]?key|secret|token|password)\s*[:=]'
```

## Gate 1: Contracts locked

- [ ] Domain entities include project, team, goal, run, agent, candidate, assumption, dependency edge, evidence, discovery, evaluation, behavior descriptor, and benchmark result.
- [ ] Runtime events form a discriminated typed union with envelope metadata.
- [ ] Schema generation is deterministic and `--check` detects drift.
- [ ] Unknown event types and incompatible schema versions fail validation.
- [ ] Direct contradiction and downstream reassessment have distinct representations.
- [ ] API paths and control semantics are documented.
- [ ] Evaluation and frontend owners confirm they can consume the contracts without private copies.

Evidence:

```bash
pytest tests/contracts -q
python3 scripts/generate_schemas.py --check
git diff --exit-code -- packages/contracts
```

Freeze policy: after this gate, compatibility-breaking changes require a decision-log entry, migration note, regenerated artifacts, and acknowledgements from affected owners.

## Gate 2: Independent workstreams runnable

### Core

- [ ] Validated fixture API provides health, graph snapshot, and ordered SSE replay.
- [ ] Deterministic scoped/transitive impact tests pass.
- [ ] Provider and memory boundaries have explicit interfaces; no fake Cognee implementation is presented as live.

### Evaluation

- [ ] Concurrent KV workload runs independently.
- [ ] Seeded atomicity counterexample is deterministic and disclosed.
- [ ] `evaluate` and `verify_constraint` return canonical types/results.
- [ ] Benchmark smoke mode requires no paid provider.

### Frontend

- [ ] Fixture replay renders through the typed runtime client.
- [ ] Synthetic state is persistently labeled.
- [ ] Unit tests, lint, and production build pass.

Evidence:

```bash
pytest -q
python3 -m compileall -q apps engine evals scripts fixtures
```

Also run the frontend workstream's documented test, lint, and build commands.

## Gate 3: First real vertical slice

- [ ] At least two real coding agents operate on separate snapshots/worktrees.
- [ ] Agents declare structured assumptions and typed dependencies.
- [ ] One agent produces real captured evidence for a scoped discovery.
- [ ] Deterministic verification approves or rejects it without relying on agent prose.
- [ ] Cognee persists the discovery and confirms indexing/write success.
- [ ] Impact analysis identifies direct and transitive candidates with dependency paths.
- [ ] At least one affected agent genuinely replans and continues execution.
- [ ] The event log and UI represent only actual runtime activity in live mode.
- [ ] Two browser clients observe the same server-authoritative state.

Failure rule: if evidence, Cognee persistence, or real replanning is absent, the flow is not a vertical slice. Do not substitute fixture events.

## Gate 4: Persistent memory and positive transfer

- [ ] Architecture contract and historical incident are ingested as two distinct sources.
- [ ] The runtime is stopped or a genuinely fresh agent/process is started without conversation history.
- [ ] Fresh runtime recall retrieves applicable persisted knowledge.
- [ ] The recalled knowledge changes the fresh agent's initial plan or action.
- [ ] Disabling Cognee measurably degrades or changes behavior.
- [ ] A positive discovery is targeted to a relevant active agent and changes its execution.
- [ ] Memory query, provenance, evidence, applicability, and resulting decision are visible in the UI.
- [ ] Corrections/supersession preserve history and prevent stale hard enforcement.

## Gate 5: Benchmark and security credible

- [ ] Independent, broadcast-memory, and targeted-propagation conditions use comparable snapshots, models, seeds, tools, environments, concurrency, and budgets.
- [ ] Correct accepted outcome under equal budget is the primary comparison.
- [ ] Token, cost, duration, tool/test calls, duplicates, obsolete work, recall overhead, and reuse metrics are recorded when available.
- [ ] Sample sizes and limitations are reported.
- [ ] Synthetic and measured results are stored separately.
- [ ] Snyk first-party and dependency scans run against the integrated tree.
- [ ] Actionable findings are fixed or explicitly documented.
- [ ] A rerun confirms the post-fix state.

## Gate 6: Demo-ready freeze

- [ ] Known-good commit and exact setup commands are recorded.
- [ ] Demo follows the real sequence: launch → discover → verify → persist → propagate → replan → fresh recall.
- [ ] Planted trap is disclosed.
- [ ] Fixture fallback is available and visibly labeled, but the primary demo is live.
- [ ] Backup recording uses real output and names any illustrative portions.
- [ ] Failure modes have recovery instructions: provider limit, worker crash, Cognee delay, stale SSE, and budget exhaustion.
- [ ] Presentation claims match implemented and measured behavior.
- [ ] Project remains officially unnamed unless the owner decides otherwise.

## Gate 7: Final verification and authorized publication

- [ ] Full Python and frontend tests pass from a clean checkout.
- [ ] Schema generation check passes with no drift.
- [ ] Production frontend build succeeds.
- [ ] `git diff --check` is clean.
- [ ] Entire checkpoint list contains a genuine architectural decision checkpoint.
- [ ] The checkpoint explanation was inspected for secrets/private content.
- [ ] Cognee mandatory eligibility is demonstrated: two sources, runtime recall, fresh start, and load-bearing behavior.
- [ ] Public-repository secret scan is clean.
- [ ] Snyk summary and measured benchmark artifacts are ready.
- [ ] Repository push, Entire synchronization, submission, and primary-branch merge have explicit owner authorization.

## Workstream handoff intake

For every handoff:

1. Confirm changes stay within owned paths or include an approved decision.
2. Read the exact commit range and diff.
3. Rerun the workstream's reported verification commands.
4. Validate generated/shared artifacts rather than trusting handwritten copies.
5. Record blockers, compatibility requests, and accepted limitations in `docs/coordination/STATUS.md`.
6. Integrate only after the relevant gate passes.

