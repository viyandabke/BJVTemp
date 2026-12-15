import test from "node:test";
import assert from "node:assert/strict";

import { reduce, runContext } from "./model.js";

const event = (sequence, type, payload = {}) => ({
  event_id: `event-${sequence}`,
  sequence,
  timestamp: `2026-12-15T22:00:${String(sequence).padStart(2, "0")}Z`,
  run_id: "run-context-test",
  synthetic: false,
  type,
  payload,
});

test("runContext labels a missing objective instead of presenting the goal ID as scope", () => {
  const state = reduce([
    event(1, "run.started", { goal_id: "goal-generated-123", goal_version: 1, team_ids: [] }),
  ]);

  assert.deepEqual(runContext(state), {
    objective: "Objective not recorded for this run",
    goalMeta: "Scope v1 · Running",
    status: "running",
    counts: { working: 0, evaluating: 0, waiting: 0, open: 0, done: 0, stopped: 0 },
    nowText: "Run active · Waiting for work to be proposed",
  });
});

test("runContext distinguishes active, evaluating, and waiting work", () => {
  const state = reduce([
    event(1, "run.started", {
      goal_id: "goal-kv-concurrency",
      goal_version: 2,
      team_ids: ["team-infra"],
      objective: "Make concurrent writes safe without losing throughput",
    }),
    event(2, "candidate.created", { candidate_id: "working-1", team_id: "team-infra", status: "exploring" }),
    event(3, "candidate.created", { candidate_id: "working-2", team_id: "team-infra", status: "leased" }),
    event(4, "candidate.created", { candidate_id: "checking", team_id: "team-infra", status: "evaluating" }),
    event(5, "candidate.created", { candidate_id: "waiting", team_id: "team-infra", status: "queued" }),
    event(6, "candidate.created", { candidate_id: "done", team_id: "team-infra", status: "validated" }),
    event(7, "candidate.created", { candidate_id: "stopped", team_id: "team-infra", status: "pruned" }),
  ]);

  assert.deepEqual(runContext(state), {
    objective: "Make concurrent writes safe without losing throughput",
    goalMeta: "Scope v2 · Running",
    status: "running",
    counts: { working: 1, evaluating: 1, waiting: 2, open: 4, done: 1, stopped: 1 },
    nowText: "1 agent working · 1 being evaluated · 2 waiting · 4 still open",
  });
});

test("runContext does not report stale active work after a run completes", () => {
  const state = reduce([
    event(1, "run.started", { goal_id: "goal-kv", goal_version: 1, team_ids: [], objective: "Ship a safe store" }),
    event(2, "candidate.created", { candidate_id: "stale", team_id: "team-infra", status: "exploring" }),
    event(3, "candidate.created", { candidate_id: "winner", team_id: "team-infra", status: "validated" }),
    event(4, "run.completed", { status: "completed", accepted_candidate_id: "winner", summary: "Accepted winner" }),
  ]);

  assert.deepEqual(runContext(state), {
    objective: "Ship a safe store",
    goalMeta: "Scope v1 · Completed",
    status: "completed",
    counts: { working: 0, evaluating: 0, waiting: 0, open: 0, done: 1, stopped: 0 },
    nowText: "Run completed · 1 passed checks · 0 stopped",
  });
});
