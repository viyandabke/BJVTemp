# Persistent Goal Context Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a persistent Goal / Now panel that clearly states the run objective and current work across every frontend view.

**Architecture:** Add a pure `runContext(state)` view-model function to the existing reducer module, then render its output through the shared application shell. This keeps runtime interpretation testable and prevents view-specific drift.

**Tech Stack:** Browser ES modules, HTML, CSS, Node's built-in test runner

**Spec:** `docs/superpowers/specs/2026-12-15-persistent-goal-context-design.md`

## Global Constraints

- Do not change facilitator-owned runtime contracts.
- Missing objectives must say `Objective not recorded for this run`.
- Counts must come from the reduced runtime state and synthetic labeling must remain unchanged.
- Add no runtime dependency or build step.

## Review Focus

- A run with no objective must not display a goal ID as if it were human-readable scope.
- Completed runs must not claim agents are still working.
- Evaluating candidates must be distinguished from waiting candidates.
- Empty and not-started runs must render useful zero-state copy.
- Large candidate counts must remain concise rather than listing individual work items.

---

### Task 1: Shared goal and current-work context

**Files:**
- Create: `apps/web/model.test.js`
- Modify: `apps/web/model.js`
- Modify: `apps/web/index.html`
- Modify: `apps/web/app.js`
- Modify: `apps/web/style.css`

**Interfaces:**
- Consumes: the existing reduced state returned by `reduce(events)`.
- Produces: `runContext(state) -> { objective, goalMeta, status, counts, nowText }`, rendered by `drawContext(state)`.

- [ ] **Step 1: Write failing tests for objective fallback and representative active/completed counts**

Use literal event sequences and assert the exact `runContext` fields that the shared panel consumes.

- [ ] **Step 2: Run tests to verify they fail**

Run: `node --test apps/web/model.test.js`
Expected: FAIL because `runContext` is not exported.

- [ ] **Step 3: Implement `runContext(state)`**

Classify candidates using their authoritative statuses, distinguish working, evaluating, waiting, and remaining-open counts, and return concise display text.

- [ ] **Step 4: Run model tests to verify they pass**

Run: `node --test apps/web/model.test.js`
Expected: PASS.

- [ ] **Step 5: Render and style the shared Goal / Now panel**

Replace the single caption block with semantic Goal and Now rows; keep step/latest-event copy inside Now and call `drawContext(state)` from the shared render path.

- [ ] **Step 6: Verify the frontend and repository foundation**

Run: `node --test apps/web/model.test.js && python3 scripts/generate_schemas.py --check && pytest -q && python3 -m compileall -q apps engine evals scripts && git diff --check`
Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```bash
git add apps/web docs/superpowers
git commit -m "feat(web): clarify goal and current swarm activity"
```
