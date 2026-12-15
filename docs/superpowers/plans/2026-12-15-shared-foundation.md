# Shared Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the downloaded scaffold into a root-level, contract-first repository that the core, evaluation, and frontend owners can develop against independently.

**Architecture:** Pydantic is the canonical domain and event-schema source. Generated JSON Schema and typed replay fixtures are integration artifacts; the server owns ordered, replayable runtime events while evaluator and UI implementations remain in their assigned workstreams.

**Tech Stack:** Python 3.11+, Pydantic 2, FastAPI, pytest, JSON Schema, TypeScript generation downstream.

**Spec:** `InitialSpec.md`

## Global Constraints

- Product name remains undecided; do not publish `Frontier` as the name.
- Core runtime stays domain-agnostic; the concurrent KV store is an evaluation workload.
- LLMs propose; deterministic evaluators enforce.
- Only verified, scoped contradictions may automatically pause affected work.
- Cognee is mandatory and load-bearing, but this foundation exposes an adapter rather than faking integration.
- Synthetic fixtures are always labeled `synthetic: true` and never enter benchmark results.
- No pushes or merges to the primary branch without explicit user authorization.

## Review Focus

- Unknown event types must fail schema validation rather than silently become arbitrary payloads.
- Duplicate event IDs or non-monotonic per-run sequence numbers must be rejected by fixture validation.
- A verified contradiction with mismatched scope must not impact a candidate.
- Transitive impact must distinguish direct contradictions from downstream reassessment.
- Repository handoff context must identify pre-tracking scaffold provenance and current Entire requirements honestly.

---

### Task 1: Canonical repository layout and continuity context

**Files:**
- Move: `BJVTemp-starter/*` to repository root
- Create: `AGENTS.md`
- Create: `docs/PROJECT_CONTEXT.md`
- Create: `docs/coordination/STATUS.md`
- Create: `docs/coordination/DECISIONS.md`
- Modify: `README.md`

**Interfaces:**
- Consumes: `InitialSpec.md`, existing scaffold files, Entire setup state.
- Produces: canonical root paths and durable handoff instructions for every future agent.

- [ ] Move the starter scaffold to the repository root without changing behavior.
- [ ] Add root agent instructions with ownership boundaries, required reading order, contract-change protocol, and verification commands.
- [ ] Add a concise project-context document containing the locked product definition, MVP sequence, architecture, non-negotiable semantics, and demo truthfulness rules.
- [ ] Add status and decision logs recording branch ownership, Entire baseline provenance, current blockers, and reversible rulings.
- [ ] Verify `rg --files` shows no remaining `BJVTemp-starter/` paths and `python3 -m compileall -q apps engine evals` exits 0.
- [ ] Commit as `chore: normalize repository and preserve handoff context`.

### Task 2: Canonical typed contracts and schema generation

**Files:**
- Create: `engine/models/base.py`
- Create: `engine/models/domain.py`
- Create: `engine/models/events.py`
- Create: `engine/models/__init__.py`
- Create: `scripts/generate_schemas.py`
- Create: `tests/contracts/test_domain_models.py`
- Create: `tests/contracts/test_event_models.py`
- Create: `tests/contracts/test_schema_generation.py`
- Replace: `engine/contracts.py`
- Replace generated: `packages/contracts/*.schema.json`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: locked entities and event envelope in `InitialSpec.md`.
- Produces: `Candidate`, `Assumption`, `DependencyEdge`, `Discovery`, `Evidence`, `EvaluationResult`, `Run`, `Goal`, `Agent`, `Team`, `Project`, `BehaviorDescriptor`, `BenchmarkResult`, and discriminated `RuntimeEvent` union; `scripts.generate_schemas.generate(output_dir: Path) -> list[Path]`.

- [ ] Write failing model tests for scoped assumptions, reversible discovery status, typed dependency edges, candidate lifecycle, and required event-envelope metadata.
- [ ] Run `pytest tests/contracts -q` and confirm failures are caused by missing models.
- [ ] Implement focused Pydantic modules and compatibility exports from `engine/contracts.py`.
- [ ] Write failing schema-generation tests asserting deterministic generated files and a discriminated runtime-event union.
- [ ] Run the schema tests and confirm failure before implementing the generator.
- [ ] Implement schema generation from Pydantic only; remove hand-maintained schema drift.
- [ ] Run `pytest tests/contracts -q` and `python3 scripts/generate_schemas.py --check` successfully.
- [ ] Commit as `feat: establish canonical runtime contracts`.

### Task 3: Deterministic impact semantics

**Files:**
- Modify: `engine/scheduler/impact.py`
- Create: `tests/scheduler/test_impact.py`

**Interfaces:**
- Consumes: `Candidate`, `Discovery`, `DependencyEdge`, structured applicability scope.
- Produces: `ImpactAnalysis` and `analyze_impact(candidates: Sequence[Candidate], discovery: Discovery) -> ImpactAnalysis` with direct IDs, downstream IDs, and dependency paths.

- [ ] Write failing tests for unverified discoveries, exact scoped contradiction, mismatched environment, snapshot ancestry applicability, transitive dependencies, and cycle-safe traversal.
- [ ] Run `pytest tests/scheduler/test_impact.py -q` and confirm expected failures.
- [ ] Implement deterministic scope matching and typed reverse-dependency traversal without semantic similarity.
- [ ] Run scheduler tests and the full `pytest -q` suite successfully.
- [ ] Commit as `feat: add scoped transitive impact analysis`.

### Task 4: Validated typed fixtures and fixture API

**Files:**
- Create: `engine/events/validation.py`
- Create: `engine/events/__init__.py`
- Replace: `fixtures/events.jsonl`
- Modify: `apps/server/main.py`
- Create: `tests/fixtures/test_events.py`
- Create: `tests/server/test_fixture_api.py`

**Interfaces:**
- Consumes: canonical runtime-event union and schema version.
- Produces: `load_event_fixture(path: Path) -> list[RuntimeEvent]`; fixture API supporting graph snapshot and SSE replay through the same event model used by live mode.

- [ ] Write failing tests that reject unknown event types, duplicate event IDs, non-monotonic sequence numbers, missing synthetic labels, and invalid payloads.
- [ ] Run fixture tests and confirm expected failures.
- [ ] Implement fixture validation and replace the fixture with a realistic sequence covering negative propagation, positive transfer, memory persistence, replanning, and optional fusion.
- [ ] Write and run failing API tests for health, graph snapshot, ordered SSE replay, and unknown run IDs.
- [ ] Update the fixture server to load only validated events and expose explicit fixture mode.
- [ ] Run `pytest tests/fixtures tests/server -q` and the full `pytest -q` suite successfully.
- [ ] Commit as `feat: provide validated integration event fixtures`.

### Task 5: Forwardable teammate briefs and integration gates

**Files:**
- Create: `docs/coordination/EVALS_BRIEF.md`
- Create: `docs/coordination/FRONTEND_BRIEF.md`
- Create: `docs/coordination/CORE_BRIEF.md`
- Create: `docs/coordination/INTEGRATION_CHECKLIST.md`
- Modify: `docs/coordination/STATUS.md`

**Interfaces:**
- Consumes: canonical contracts, validated fixtures, API paths.
- Produces: standalone task briefs with ownership, exact inputs/outputs, acceptance tests, prohibited edits, and merge handoff format.

- [ ] Write the evaluation brief with the KV workload boundary, deterministic evidence interface, three benchmark conditions, metrics, and anti-fabrication requirements.
- [ ] Write the frontend brief with generated-type consumption, live/fixture client parity, graph semantics, controls, and synthetic labeling.
- [ ] Write the core brief with provider adapter, worktree manager, Cognee port, event store, scheduler, and real replan acceptance criteria.
- [ ] Add integration gates for contracts lock, first vertical slice, first integration, demo-ready, and final verification.
- [ ] Verify every brief names owned paths, prohibited shared-file changes, commands, and definition of done.
- [ ] Commit as `docs: publish parallel workstream briefs`.

### Task 6: Foundation verification and Entire checkpoint

**Files:**
- Modify: `docs/coordination/STATUS.md`
- Modify: `docs/coordination/DECISIONS.md`

**Interfaces:**
- Consumes: all prior tasks.
- Produces: verified foundation state and an honest Entire architectural checkpoint.

- [ ] Run `python3 scripts/generate_schemas.py --check`.
- [ ] Run `pytest -q`.
- [ ] Run `python3 -m compileall -q apps engine evals scripts`.
- [ ] Confirm `git diff --check` has no whitespace errors.
- [ ] Record verified commands and remaining external blockers in status.
- [ ] Commit status as `docs: record foundation verification`.
- [ ] Run `entire checkpoint list` and `entire checkpoint explain HEAD`; record the real checkpoint ID without pushing.

