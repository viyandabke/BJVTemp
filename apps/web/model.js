// Turns the runtime's event log into the state the map draws.
// Pure functions only: no DOM, no network.

export const KNOWN_TYPES = new Set([
  "run.started", "run.completed", "goal.updated", "candidate.created",
  "candidate.status_changed", "candidate.fused", "agent.leased", "agent.started",
  "agent.output", "agent.paused", "agent.replanned", "evaluation.completed",
  "discovery.learned", "discovery.status_changed", "constraint.verified",
  "impact.analyzed", "frontier.pruned", "knowledge.transferred",
  "memory.recalled", "memory.persisted", "budget.changed", "checkpoint.linked",
]);

export function teamName(id) {
  const s = String(id ?? "").replace(/^team[-_]/, "").replace(/[-_]/g, " ");
  return s ? s[0].toUpperCase() + s.slice(1) : "Unknown team";
}

function list(ids) {
  return ids && ids.length ? ids.join(", ") : "none";
}

export function emptyState() {
  return {
    runId: null, status: "not started", goalId: null, goalVersion: null,
    teams: [], candidates: new Map(), agents: new Map(), discoveries: new Map(),
    links: [], recalls: [], checkpoints: [], accepted: null, summary: null,
    synthetic: false, count: 0,
  };
}

function candidate(state, id) {
  if (!state.candidates.has(id)) {
    state.candidates.set(id, {
      id, team: null, status: "proposed", parents: [], fused: false,
      strategy: null, assumptions: [], hypotheses: [],
    });
  }
  return state.candidates.get(id);
}

function agent(state, id) {
  if (!state.agents.has(id)) {
    state.agents.set(id, {
      id, candidate: null, history: [], status: "waiting", provider: null, model: null,
      steps: 0, lastOutput: null, pauseReason: null, constraints: [],
    });
  }
  return state.agents.get(id);
}

function assign(state, a, candidateId) {
  a.candidate = candidateId;
  if (candidateId && !a.history.includes(candidateId)) a.history.push(candidateId);
}

function discovery(state, id) {
  if (!state.discoveries.has(id)) {
    state.discoveries.set(id, {
      id, kind: "unknown", status: "proposed", summary: "", verified: false,
      by: null, saved: null, evidence: 0,
    });
  }
  return state.discoveries.get(id);
}

function link(state, discoveryId, candidateId, relation) {
  const exists = state.links.some(
    (l) => l.discovery === discoveryId && l.candidate === candidateId && l.relation === relation);
  if (!exists) state.links.push({ discovery: discoveryId, candidate: candidateId, relation });
}

function addTeam(state, id) {
  if (id && !state.teams.includes(id)) state.teams.push(id);
}

export function agentForCandidate(state, candidateId) {
  let fallback = null;
  for (const a of state.agents.values()) {
    if (a.candidate === candidateId) return a;
    if (a.history.includes(candidateId)) fallback = a;
  }
  return fallback;
}

export function agentTeam(state, a) {
  for (let i = a.history.length - 1; i >= 0; i--) {
    const c = state.candidates.get(a.history[i]);
    if (c && c.team) return c.team;
  }
  return null;
}

// Applies one event. Unknown types are counted but change nothing.
export function apply(state, event) {
  const p = event.payload ?? {};
  state.count += 1;
  state.runId = event.run_id ?? state.runId;
  state.synthetic = state.synthetic || event.synthetic === true;

  switch (event.type) {
    case "run.started":
      state.status = "running";
      state.goalId = p.goal_id;
      state.goalVersion = p.goal_version;
      (p.team_ids ?? []).forEach((t) => addTeam(state, t));
      break;
    case "run.completed":
      state.status = p.status;
      state.accepted = p.accepted_candidate_id ?? null;
      state.summary = p.summary ?? null;
      break;
    case "goal.updated":
      state.goalVersion = p.new_version;
      break;
    case "candidate.created": {
      const c = candidate(state, p.candidate_id);
      c.team = p.team_id; c.status = p.status; c.parents = p.parent_ids ?? [];
      c.strategy = p.strategy ?? null;
      c.assumptions = p.assumption_keys ?? [];
      c.hypotheses = p.hypotheses ?? [];
      addTeam(state, p.team_id);
      break;
    }
    case "candidate.status_changed":
      candidate(state, p.candidate_id).status = p.new_status;
      break;
    case "candidate.fused": {
      const c = candidate(state, p.candidate_id);
      c.parents = p.parent_ids ?? []; c.fused = true;
      break;
    }
    case "agent.leased": {
      const a = agent(state, p.agent_id);
      assign(state, a, p.candidate_id);
      if (a.status === "waiting") a.status = "leased";
      break;
    }
    case "agent.started": {
      const a = agent(state, p.agent_id);
      assign(state, a, p.candidate_id);
      a.status = "running"; a.provider = p.provider; a.model = p.model;
      break;
    }
    case "agent.output": {
      const a = agent(state, p.agent_id);
      assign(state, a, p.candidate_id);
      a.steps += 1;
      if (p.redacted_preview) a.lastOutput = p.redacted_preview;
      break;
    }
    case "agent.paused": {
      const a = agent(state, p.agent_id);
      assign(state, a, p.candidate_id);
      a.status = "paused"; a.pauseReason = p.reason;
      break;
    }
    case "agent.replanned": {
      const a = agent(state, p.agent_id);
      candidate(state, p.new_candidate_id);
      assign(state, a, p.new_candidate_id);
      a.status = "replanned"; a.constraints = p.revised_constraints ?? [];
      (p.triggering_discovery_ids ?? []).forEach((d) => link(state, d, p.new_candidate_id, "replanned"));
      break;
    }
    case "evaluation.completed": {
      const a = agentForCandidate(state, p.candidate_id);
      if (a) a.steps += 1;
      candidate(state, p.candidate_id).lastOutcome = p.outcome;
      break;
    }
    case "discovery.learned": {
      const d = p.discovery ?? {};
      const rec = discovery(state, d.id);
      rec.kind = d.kind; rec.status = d.status; rec.summary = d.summary ?? "";
      rec.evidence = (d.evidence ?? []).length;
      rec.by = d.discovered_by?.id ?? event.actor?.id ?? null;
      if (d.status === "verified") rec.verified = true;
      const finder = state.agents.get(event.actor?.id) ?? state.agents.get(rec.by);
      if (finder) { finder.steps += 1; rec.by = finder.id; }
      break;
    }
    case "discovery.status_changed": {
      const rec = discovery(state, p.discovery_id);
      rec.status = p.new_status;
      if (p.new_status === "verified") rec.verified = true;
      break;
    }
    case "constraint.verified":
      discovery(state, p.discovery_id).verified = true;
      break;
    case "impact.analyzed":
      (p.direct_candidate_ids ?? []).forEach((c) => link(state, p.discovery_id, c, "direct_impact"));
      (p.downstream_candidate_ids ?? []).forEach((c) => link(state, p.discovery_id, c, "downstream_impact"));
      break;
    case "frontier.pruned":
      (p.candidate_ids ?? []).forEach((c) => {
        candidate(state, c).status = "pruned";
        link(state, p.discovery_id, c, "pruned");
      });
      break;
    case "knowledge.transferred":
      link(state, p.discovery_id, p.destination_candidate_id, "knowledge_transferred");
      break;
    case "memory.recalled":
      state.recalls.push({
        query: p.query_ref, ids: p.discovery_ids ?? [], applicability: p.applicability,
        latency: p.latency_ms,
      });
      break;
    case "memory.persisted":
      discovery(state, p.discovery_id).saved = p.memory_record_ref;
      break;
    case "checkpoint.linked":
      state.checkpoints.push({ id: p.checkpoint_id, sha: p.commit_sha });
      break;
    default:
      break;
  }
  return state;
}

export function reduce(events) {
  const state = emptyState();
  for (const e of events) apply(state, e);
  return state;
}

// Events that carry the demo story; the log shows these in bold.
export const KEY_EVENTS = new Set([
  "discovery.learned", "constraint.verified", "impact.analyzed", "agent.paused",
  "agent.replanned", "memory.recalled", "memory.persisted", "knowledge.transferred",
  "frontier.pruned", "run.completed",
]);

// One plain sentence per event for the "What happened" list.
export function describe(event) {
  const p = event.payload ?? {};
  switch (event.type) {
    case "run.started":
      return `Run started with teams ${list((p.team_ids ?? []).map(teamName))}.`;
    case "run.completed":
      return `Run ${p.status}. ${p.summary ?? ""}`.trim();
    case "goal.updated":
      return `Goal changed from version ${p.old_version} to ${p.new_version}.`;
    case "candidate.created":
      return `New candidate ${p.candidate_id} for ${teamName(p.team_id)}` +
        (p.parent_ids?.length ? `, based on ${list(p.parent_ids)}.` : ".");
    case "candidate.status_changed":
      return `${p.candidate_id} went from ${p.old_status} to ${p.new_status}` +
        (p.reason ? `: ${p.reason}` : ".");
    case "candidate.fused":
      return `Combined ${list(p.parent_ids)} into ${p.candidate_id}.`;
    case "agent.leased":
      return `${p.agent_id} reserved ${p.candidate_id}.`;
    case "agent.started":
      return `${p.agent_id} started on ${p.candidate_id}.`;
    case "agent.output":
      return `${p.agent_id}: ${p.redacted_preview ?? "produced output"}`;
    case "agent.paused":
      return `${p.agent_id} paused: ${p.reason}`;
    case "agent.replanned":
      return `${p.agent_id} made a new plan (${p.new_candidate_id}) because of ${list(p.triggering_discovery_ids)}.`;
    case "evaluation.completed":
      return `Checks on ${p.candidate_id}: ${p.outcome}.`;
    case "discovery.learned":
      return `${event.actor?.id ?? "Someone"} found: ${p.discovery?.summary ?? p.discovery?.id}`;
    case "discovery.status_changed":
      return `Finding ${p.discovery_id} is now ${p.new_status}.`;
    case "constraint.verified":
      return `Finding ${p.discovery_id} was verified by ${p.verifier_id}.`;
    case "impact.analyzed":
      return `Finding ${p.discovery_id} affects ${list(p.direct_candidate_ids)} directly` +
        (p.downstream_candidate_ids?.length ? ` and ${list(p.downstream_candidate_ids)} downstream.` : ".");
    case "frontier.pruned":
      return `Stopped ${list(p.candidate_ids)}: ${p.reason}`;
    case "knowledge.transferred":
      return `Finding ${p.discovery_id} was passed to ${p.destination_agent_id}.`;
    case "memory.recalled":
      return `Memory recalled ${(p.discovery_ids ?? []).length} record(s) for ${p.query_ref}` +
        ` (${p.applicability}, ${Math.round(p.latency_ms ?? 0)} ms): ${list(p.discovery_ids)}.`;
    case "memory.persisted":
      return `Finding ${p.discovery_id} was saved to memory.`;
    case "budget.changed":
      return `Budget changed for ${p.target_kind} ${p.target_id}: ${p.reason}`;
    case "checkpoint.linked":
      return `Linked Entire checkpoint ${p.checkpoint_id}.`;
    default:
      return `Unknown event type "${event.type}". The page does not draw it.`;
  }
}
