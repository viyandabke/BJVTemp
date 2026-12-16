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

// Events that carry the story. The log shows them in bold and playback lingers on them.
export const KEY_EVENTS = new Set([
  "discovery.learned", "constraint.verified", "impact.analyzed", "agent.paused",
  "agent.replanned", "memory.recalled", "memory.persisted", "knowledge.transferred",
  "frontier.pruned", "run.completed", "candidate.fused",
]);

const SCRIPTED = "scripted proposals, live execution";
// Live runs before run.started carried an objective (see scripts/demo_run.py DEFAULT_OBJECTIVE).
// Shown only as a labelled inference for live kvstore runs; never written into the event log.
const DEMO_DEFAULT_OBJECTIVE = "Improve the kvstore service for production use. Each team follows its own team task; verified constraints override team tasks.";
const KV_TEAMS = new Set(["team-infra", "team-performance", "team-security"]);
export function inferredObjective(state) {
  if (state.objective?.trim() || state.synthetic || !state.teams.length) return null;
  return state.teams.every((t) => KV_TEAMS.has(t)) ? DEMO_DEFAULT_OBJECTIVE : null;
}

export function teamName(id) {
  const s = String(id ?? "").replace(/^team[-_]/, "").replace(/[-_]/g, " ");
  return s ? s[0].toUpperCase() + s.slice(1) : "No team";
}

export function emptyState() {
  return {
    runId: null, status: "not started", goalId: null, goalVersion: null,
    teams: [], candidates: new Map(), agents: new Map(), discoveries: new Map(),
    links: [], recalls: [], checkpoints: [], accepted: null, summary: null,
    synthetic: false, scripted: false, count: 0, objective: null, prompts: [],
  };
}

function candidate(state, id) {
  if (!state.candidates.has(id)) {
    state.candidates.set(id, {
      id, team: null, status: "proposed", parents: [], fused: false, order: state.candidates.size,
      strategy: null, assumptions: [], hypotheses: [], agent: null, everStarted: false,
      outputs: 0, lastOutput: null, reason: null, outcome: null, metrics: null,
      paused: false, pauseReason: null, constraints: [],
    });
  }
  return state.candidates.get(id);
}

function agent(state, id) {
  if (!state.agents.has(id)) state.agents.set(id, { id, candidate: null, status: "waiting", provider: null, model: null });
  return state.agents.get(id);
}

function discovery(state, id) {
  if (!state.discoveries.has(id)) {
    state.discoveries.set(id, {
      id, kind: "unknown", status: "proposed", summary: "", verified: false, key: null,
      evidence: [], by: null, finder: null, saved: null, recalled: 0, learned: false,
      order: state.discoveries.size,
    });
  }
  return state.discoveries.get(id);
}

function link(state, discoveryId, candidateId, relation) {
  const exists = state.links.some(
    (l) => l.discovery === discoveryId && l.candidate === candidateId && l.relation === relation);
  if (!exists) { discovery(state, discoveryId); state.links.push({ discovery: discoveryId, candidate: candidateId, relation }); }
}

function addTeam(state, id) { if (id && !state.teams.includes(id)) state.teams.push(id); }

function attach(state, agentId, candidateId) {
  const a = agent(state, agentId); a.candidate = candidateId;
  const c = candidate(state, candidateId); c.agent = agentId;
  return [a, c];
}

// Applies one event. Unknown types are counted but change nothing.
export function apply(state, event) {
  const p = event.payload ?? {};
  state.count += 1;
  state.runId = event.run_id ?? state.runId;
  state.synthetic = state.synthetic || event.synthetic === true;

  switch (event.type) {
    case "run.started":
      state.status = "running"; state.goalId = p.goal_id; state.goalVersion = p.goal_version; state.objective = p.objective ?? state.objective;
      (p.team_ids ?? []).forEach((t) => addTeam(state, t));
      break;
    case "run.completed":
      state.status = p.status; state.accepted = p.accepted_candidate_id ?? null; state.summary = p.summary ?? null;
      if ((p.summary ?? "").includes(SCRIPTED)) state.scripted = true;
      break;
    case "goal.updated":
      state.goalVersion = p.new_version;
      if (p.objective) state.objective = p.objective;
      state.prompts.push({ by: event.actor?.id ?? "someone", human: event.actor?.kind === "human", text: p.prompt ?? null, version: p.new_version, at: state.count });
      break;
    case "candidate.created": {
      const c = candidate(state, p.candidate_id);
      c.team = p.team_id; c.status = p.status; c.parents = p.parent_ids ?? [];
      c.strategy = p.strategy ?? null; c.assumptions = p.assumption_keys ?? []; c.hypotheses = p.hypotheses ?? [];
      addTeam(state, p.team_id);
      break;
    }
    case "candidate.status_changed": {
      const c = candidate(state, p.candidate_id);
      c.status = p.new_status; c.reason = p.reason ?? c.reason;
      if ((p.reason ?? "").includes(SCRIPTED)) state.scripted = true;
      break;
    }
    case "candidate.fused": {
      const c = candidate(state, p.candidate_id);
      c.parents = p.parent_ids ?? []; c.fused = true;
      break;
    }
    case "agent.leased":
      attach(state, p.agent_id, p.candidate_id);
      break;
    case "agent.started": {
      const [a, c] = attach(state, p.agent_id, p.candidate_id);
      a.status = "running"; a.provider = p.provider; a.model = p.model;
      c.everStarted = true; c.paused = false;
      break;
    }
    case "agent.output": {
      const [, c] = attach(state, p.agent_id, p.candidate_id);
      c.outputs += 1; c.everStarted = true;
      if (p.redacted_preview) c.lastOutput = p.redacted_preview;
      break;
    }
    case "agent.paused": {
      const [a, c] = attach(state, p.agent_id, p.candidate_id);
      a.status = "paused"; c.paused = true; c.pauseReason = p.reason;
      break;
    }
    case "agent.replanned": {
      const [a, c] = attach(state, p.agent_id, p.new_candidate_id);
      a.status = "running"; c.everStarted = true; c.constraints = p.revised_constraints ?? [];
      if (!c.parents.length && p.prior_candidate_id) c.parents = [p.prior_candidate_id];
      (p.triggering_discovery_ids ?? []).forEach((d) => link(state, d, p.new_candidate_id, "replanned"));
      break;
    }
    case "evaluation.completed": {
      const c = candidate(state, p.candidate_id);
      c.outcome = p.outcome; c.metrics = p.metrics ?? null;
      break;
    }
    case "discovery.learned": {
      const d = p.discovery ?? {};
      const rec = discovery(state, d.id);
      rec.learned = true; rec.kind = d.kind; rec.status = d.status; rec.summary = d.summary ?? "";
      rec.key = d.contradicted_assumption?.key ?? null;
      rec.evidence = (d.evidence ?? []).map((e) => e.summary ?? "");
      rec.by = d.discovered_by?.id ?? event.actor?.id ?? null;
      if (d.status === "verified") rec.verified = true;
      const finder = state.agents.get(rec.by) ?? state.agents.get(event.actor?.id);
      rec.finder = finder?.candidate ?? (state.candidates.has(rec.by) ? rec.by : null);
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
    case "frontier.pruned": {
      const rec = discovery(state, p.discovery_id);
      const m = /assumption (\S+) contradicted/.exec(p.reason ?? "");
      if (!rec.key && m) { rec.key = m[1]; rec.kind = "negative"; }
      (p.candidate_ids ?? []).forEach((id) => {
        const c = candidate(state, id); c.status = "pruned"; c.reason = p.reason ?? c.reason;
        link(state, p.discovery_id, id, "pruned");
      });
      break;
    }
    case "knowledge.transferred":
      link(state, p.discovery_id, p.destination_candidate_id, "knowledge_transferred");
      break;
    case "memory.recalled":
      (p.discovery_ids ?? []).forEach((id) => { discovery(state, id).recalled += 1; });
      state.recalls.push({ query: p.query_ref, ids: p.discovery_ids ?? [], applicability: p.applicability, latency: p.latency_ms });
      break;
    case "memory.persisted":
      discovery(state, p.discovery_id).saved = p.memory_record_ref ?? "saved";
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

// The shared orientation shown above every view: stable goal context plus a concise,
// server-authoritative description of what the swarm is doing right now.
export function runContext(state) {
  const terminal = ["completed", "failed", "canceled"].includes(state.status);
  const counts = { working: 0, evaluating: 0, waiting: 0, open: 0, done: 0, stopped: 0 };
  for (const c of state.candidates.values()) {
    if (c.status === "validated" || state.accepted === c.id) counts.done += 1;
    else if (["pruned", "failed", "canceled", "paused"].includes(c.status) || c.paused) counts.stopped += 1;
    else if (!terminal && c.status === "evaluating") counts.evaluating += 1;
    else if (!terminal && c.status === "exploring") counts.working += 1;
    else if (!terminal && ["proposed", "queued", "leased"].includes(c.status)) counts.waiting += 1;
  }
  counts.open = counts.working + counts.evaluating + counts.waiting;

  const status = state.status ?? "not started";
  const statusLabel = status.charAt(0).toUpperCase() + status.slice(1);
  const goalMeta = `${state.goalVersion ? `Scope v${state.goalVersion}` : "Scope version unavailable"} · ${statusLabel}`;
  let nowText;
  if (terminal) {
    nowText = `Run ${status} · ${counts.done} passed checks · ${counts.stopped} stopped`;
  } else if (status === "not started") {
    nowText = "No run is open";
  } else if (!counts.open) {
    nowText = "Run active · Waiting for work to be proposed";
  } else {
    nowText = [
      `${counts.working} agent${counts.working === 1 ? "" : "s"} working`,
      `${counts.evaluating} being evaluated`,
      `${counts.waiting} waiting`,
      `${counts.open} still open`,
    ].join(" · ");
  }
  return {
    objective: state.objective?.trim()
      || (inferredObjective(state) ? `${inferredObjective(state)} (inferred: the demo launcher's default objective; this run did not record one)` : "Objective not recorded for this run"),
    goalMeta,
    status,
    counts,
    nowText,
  };
}

// ---------- how a piece of work looks ----------
// planned: nobody has started it. working: a subagent is on it. done: passed its checks.
// stopped: pruned, failed, canceled or paused.
export function look(state, c) {
  if (c.status === "pruned" || c.status === "failed" || c.status === "canceled" || c.paused || c.status === "paused") return "stopped";
  if (c.status === "validated" || (state.accepted === c.id)) return "done";
  if (c.everStarted || ["leased", "exploring", "evaluating"].includes(c.status)) return "working";
  return "planned";
}

export function neverStarted(c) { return c.status === "pruned" && !c.everStarted; }

// 0..1: how far this piece of work has got. Drives the size of its shape.
const STAGE = { proposed: 0.42, queued: 0.46, leased: 0.55, exploring: 0.7, evaluating: 0.88, validated: 1, failed: 0.88, uncertain: 0.88 };
export function progress(state, c) {
  if (state.accepted === c.id) return 1;
  let base = STAGE[c.status];
  if (base === undefined || c.status === "pruned" || c.status === "paused" || c.status === "canceled") {
    base = c.everStarted ? 0.7 : 0.5;
  }
  if (c.everStarted && base < 0.7) base = 0.7;
  if (base < 0.88) base = Math.min(0.86, base + Math.min(c.outputs, 8) * 0.02);
  return base;
}

export function tally(state) {
  const t = { total: 0, planned: 0, working: 0, done: 0, never: 0, stopped: 0 };
  for (const c of state.candidates.values()) {
    t.total += 1;
    const l = look(state, c);
    if (l === "stopped") { if (neverStarted(c)) t.never += 1; else t.stopped += 1; } else t[l] += 1;
  }
  return t;
}

// Every declared assumption key, with who relies on it and whether a verified finding contradicts it.
export function assumptions(state) {
  const keys = new Map();
  for (const c of state.candidates.values()) {
    for (const k of c.assumptions) {
      if (!keys.has(k)) keys.set(k, { key: k, candidates: [], contradictedBy: null });
      keys.get(k).candidates.push(c.id);
    }
  }
  for (const d of state.discoveries.values()) {
    if (d.key && d.verified && d.kind === "negative") {
      if (!keys.has(d.key)) keys.set(d.key, { key: d.key, candidates: [], contradictedBy: null });
      keys.get(d.key).contradictedBy = d.id;
    }
  }
  return [...keys.values()];
}

// ---------- names people can read ----------
export function workLabel(c) {
  if (!c) return "unknown work";
  if (c.strategy) return c.strategy;
  return c.id.replace(/^candidate[-_]/, "").replace(/^team[-_]/, "");
}

export function findingLabel(d) {
  if (!d) return "a finding";
  if (d.key) return `${d.key} does not hold`;
  if (d.summary) return d.summary;
  // Recalled from memory but not learned in this run: the event only carries its ID.
  if (!d.learned) {
    const short = d.id.replace(/^discovery[-_]/, "");
    return `Finding from an earlier run (${/^[0-9a-f]{12,}$/i.test(short) ? short.slice(0, 8) : short})`;
  }
  return d.id.replace(/^discovery[-_]/, "").slice(0, 18);
}

// One plain sentence per event. `state` is the state after the event, used to name things.
export function describe(event, state) {
  const p = event.payload ?? {};
  const W = (id) => workLabel(state.candidates.get(id) ?? { id: String(id ?? "?") });
  const F = (id) => findingLabel(state.discoveries.get(id) ?? { id: String(id ?? "?") });
  const Ws = (ids) => (ids && ids.length ? ids.map(W).join(", ") : "nothing");
  const plain = (text) => {
    let out = String(text ?? "");
    for (const c of state.candidates.values()) out = out.split(c.id).join(workLabel(c));
    for (const d of state.discoveries.values()) out = out.split(d.id).join("the finding");
    return out;
  };
  switch (event.type) {
    case "run.started":
      return `Run started. Teams: ${(p.team_ids ?? []).map(teamName).join(", ")}.`;
    case "run.completed":
      return `Run ${p.status}. ${plain(p.summary)}`.trim();
    case "goal.updated":
      return `The goal changed from version ${p.old_version} to ${p.new_version}.`;
    case "candidate.created": {
      const keys = p.assumption_keys?.length ? ` It relies on ${p.assumption_keys.join(", ")}.` : "";
      return p.parent_ids?.length
        ? `${teamName(p.team_id)} made a new plan, ${W(p.candidate_id)}, replacing ${Ws(p.parent_ids)}.${keys}`
        : `${teamName(p.team_id)} proposed ${W(p.candidate_id)}.${keys}`;
    }
    case "candidate.status_changed": {
      const w = W(p.candidate_id);
      const words = {
        queued: `${w} is waiting in the queue.`, leased: `${w} is next in line.`,
        exploring: `A subagent is now working on ${w}.`, evaluating: `${w} is being checked.`,
        validated: `${w} passed its checks.`, failed: `${w} failed its checks.`,
        pruned: `${w} was stopped before it started.`, canceled: `${w} was canceled.`, paused: `${w} was paused.`,
      };
      return words[p.new_status] ?? `${w} went from ${p.old_status} to ${p.new_status}.`;
    }
    case "candidate.fused":
      return `Combined ${Ws(p.parent_ids)} into ${W(p.candidate_id)}.`;
    case "agent.leased":
      return `A subagent was reserved for ${W(p.candidate_id)}.`;
    case "agent.started":
      return `A subagent (${p.model}) started on ${W(p.candidate_id)}.`;
    case "agent.output": {
      const pv = String(p.redacted_preview ?? "");
      if (/^rate_limit rejected/.test(pv)) return `${W(p.candidate_id)}: the agents' account hit its usage limit (the CLI reported "rate_limit rejected"); the subagent kept going.`;
      if (/^rate_limit /.test(pv)) return `${W(p.candidate_id)}: usage status ${pv.replace(/^rate_limit /, "")}.`;
      if (/^ERROR Permission for this tool use was denied/.test(pv)) return `${W(p.candidate_id)}: the sandbox blocked a command (only plain python/pytest commands are allowed), so the subagent tried another way.`;
      if (/^error_max_turns/.test(pv)) return `${W(p.candidate_id)}: the subagent used all its turns; its work goes to the checks as it is.`;
      return `${W(p.candidate_id)}: ${plain(pv || "produced output")}`;
    }
    case "agent.paused":
      return `The subagent on ${W(p.candidate_id)} was paused: ${plain(p.reason)}`;
    case "agent.replanned":
      return `The subagent dropped ${W(p.prior_candidate_id)} and moved to a new plan, ${W(p.new_candidate_id)}.`;
    case "evaluation.completed":
      return `Checks on ${W(p.candidate_id)}: ${p.outcome}.`;
    case "discovery.learned": {
      const d = state.discoveries.get(p.discovery?.id);
      return `New finding: ${p.discovery?.summary ?? p.discovery?.id}` + (d?.finder ? ` (found while checking ${W(d.finder)}).` : ".");
    }
    case "discovery.status_changed":
      return `The finding "${F(p.discovery_id)}" is now ${p.new_status}.`;
    case "constraint.verified":
      return `The finding "${F(p.discovery_id)}" was verified by ${p.verifier_id}.`;
    case "impact.analyzed":
      return `The finding "${F(p.discovery_id)}" affects ${Ws(p.direct_candidate_ids)}` +
        (p.downstream_candidate_ids?.length ? `, and ${Ws(p.downstream_candidate_ids)} through a dependency.` : ".");
    case "frontier.pruned":
      return `Stopped ${Ws(p.candidate_ids)} before any subagent started on them, because of "${F(p.discovery_id)}".`;
    case "knowledge.transferred":
      return `The finding "${F(p.discovery_id)}" was passed to the subagent on ${W(p.destination_candidate_id)}.`;
    case "memory.recalled": {
      const n = (p.discovery_ids ?? []).length;
      const q = String(p.query_ref ?? "").replace(/^query:/, "");
      const subject = q.startsWith("preflight") ? "the check before any subagent starts" : state.candidates.has(q) ? W(q) : q;
      return n ? `Memory returned ${n} earlier finding${n > 1 ? "s" : ""} for ${subject}.` : `Memory lookup for ${subject} returned nothing.`;
    }
    case "memory.persisted":
      return `The finding "${F(p.discovery_id)}" was saved to memory.`;
    case "budget.changed":
      return `Budget changed for ${p.target_kind} ${plain(p.target_id)}: ${plain(p.reason)}`;
    case "checkpoint.linked":
      return `Linked Entire checkpoint ${p.checkpoint_id}.`;
    default:
      return `Unknown event type "${event.type}". The page does not draw it.`;
  }
}

// Agent stream bookkeeping that is real but says nothing about the work: thinking markers,
// CLI start-up lines, turn/cost counters, the bare "permission_denied" before its ERROR line,
// and repeats of the same usage-limit notice. Hidden from the log unless "Show all" is on.
const NOISE = [/^thinking_tokens$/, /^init model=/, /^turns=\d+ in=/, /^permission_denied$/];
export function noiseFlags(events) {
  let sawLimit = false;
  return events.map((e) => {
    if (e.type !== "agent.output") return false;
    const pv = String(e.payload?.redacted_preview ?? "");
    if (/^rate_limit /.test(pv)) { const repeat = sawLimit; sawLimit = true; return repeat; }
    return NOISE.some((re) => re.test(pv));
  });
}

// Short plain words for the state of a piece of work.
export function stateWord(state, c) {
  const l = look(state, c);
  if (l === "planned") return c.status === "queued" ? "Queued" : "Proposed";
  if (l === "working") return c.status === "evaluating" ? "Being checked" : c.status === "leased" ? "Next in line" : "Subagent working";
  if (l === "done") return state.accepted === c.id ? "Passed checks, accepted" : "Passed checks";
  if (neverStarted(c)) return "Stopped before start";
  if (c.status === "failed") return "Failed checks";
  if (c.status === "canceled") return "Canceled";
  if (c.status === "pruned") return "Stopped";
  return "Paused";
}

// Findings that touched a piece of work, strongest relation first.
const RANK = { pruned: 0, replanned: 1, direct_impact: 2, downstream_impact: 3, knowledge_transferred: 4 };
export function linksByPair(state) {
  const best = new Map();
  for (const l of state.links) {
    const k = `${l.discovery}|${l.candidate}`;
    const cur = best.get(k);
    if (!cur || (RANK[l.relation] ?? 9) < (RANK[cur.relation] ?? 9)) best.set(k, l);
  }
  return [...best.values()];
}

// What the swarm could do next, derived only from what the run has shown so far.
// Tests: every verified finding deserves a regression probe. Pathways: hypotheses that nothing
// can check yet, and teams whose work all stopped.
export function suggestions(state) {
  const out = [];
  for (const d of state.discoveries.values()) {
    if (!d.verified || !d.key) continue;
    out.push({ id: `test:${d.key}`, kind: "test", title: `Regression probe for ${d.key}`,
      detail: `Run the counterexample for ${d.key} on every new snapshot so a later change cannot quietly reintroduce it.`, team: null, discovery: d.id });
  }
  const seenHyp = new Set();
  for (const c of state.candidates.values()) {
    if (c.assumptions.length || !c.hypotheses.length || look(state, c) === "stopped") continue;
    const h = c.hypotheses[0]; if (seenHyp.has(h)) continue; seenHyp.add(h);
    out.push({ id: `path:${c.id}`, kind: "pathway", title: `Make checkable: ${h}`,
      detail: `${workLabel(c)} relies on "${h}", which no registered predicate covers yet. Registering it would let the runtime prune on it.`, team: c.team });
    if (out.filter((x) => x.kind === "pathway").length >= 2) break;
  }
  for (const t of state.teams) {
    const mine = [...state.candidates.values()].filter((c) => c.team === t);
    if (mine.length && mine.every((c) => look(state, c) === "stopped")) {
      out.push({ id: `team:${t}`, kind: "pathway", title: `${teamName(t)} needs a new direction`,
        detail: `Every strategy ${teamName(t)} proposed was stopped. Ask it for strategies that avoid the refuted assumptions.`, team: t });
    }
  }
  return out.slice(0, 5);
}
