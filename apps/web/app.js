import * as M from "./model.js";
import { esc, teamColour, colourFor, GOAL_GREEN } from "./ui.js";
import { createMapView } from "./view-map.js";
import { createBoardView } from "./view-board.js";
import { createBetsView } from "./view-bets.js";
import { createSearchView } from "./view-search.js";

const $ = (id) => document.getElementById(id);
const VIEWS = { search: createSearchView, map: createMapView, board: createBoardView, bets: createBetsView };
const SAMPLE_URL = "samples/frontier-test-harness.jsonl";
const DEMOS = {
  "demo-reroute": "samples/walkthrough-live-contradiction.jsonl",
  "demo-recall": "samples/walkthrough-fresh-recall.jsonl",
  "demo-swarm": "samples/walkthrough-swarm-scale.jsonl",
};
const params = new URLSearchParams(location.search);

const app = {
  api: "", kind: "none", runId: "", events: [], seen: new Set(), final: M.emptyState(),
  cursor: 0, following: true, timer: null, speed: 1, hover: null, pinned: null, synthetic: false,
  unknown: new Set(), controller: false, source: null, viewName: "map", view: null, lastCaption: -2, lastTally: null,
};

// ---------- events in ----------
function addEvents(list) {
  let added = 0;
  for (const e of list) {
    if (!e || !e.event_id || app.seen.has(e.event_id)) continue;
    app.seen.add(e.event_id); app.events.push(e); added += 1;
    if (!M.KNOWN_TYPES.has(e.type)) app.unknown.add(e.type);
    if (e.synthetic === true) app.synthetic = true;
  }
  if (!added) return;
  app.events.sort((a, b) => a.sequence - b.sequence);
  app.final = M.reduce(app.events);
  if (app.following) app.cursor = app.events.length;
  render();
}

// ---------- selection and focus ----------
const same = (a, b) => a?.kind === b?.kind && a?.id === b?.id;
function focusFor(state) {
  const sel = app.pinned ?? app.hover;
  const none = { focus: null, dimFindings: null };
  if (!sel) return none;
  if (sel.kind === "finding") {
    const d = state.discoveries.get(sel.id);
    const focus = new Set(state.links.filter((l) => l.discovery === sel.id).map((l) => l.candidate));
    if (d?.finder) focus.add(d.finder);
    return { focus, dimFindings: new Set([sel.id]) };
  }
  if (sel.kind === "work") {
    const c = state.candidates.get(sel.id); if (!c) return none;
    const focus = new Set([c.id, ...c.parents]);
    for (const o of state.candidates.values()) if (o.parents.includes(c.id)) focus.add(o.id);
    const finds = new Set(state.links.filter((l) => l.candidate === c.id).map((l) => l.discovery));
    for (const d of state.discoveries.values()) if (d.finder === c.id) finds.add(d.id);
    return { focus, dimFindings: finds };
  }
  if (sel.kind === "team") {
    return { focus: new Set([...state.candidates.values()].filter((c) => c.team === sel.id).map((c) => c.id)), dimFindings: null };
  }
  return none;
}

// ---------- the black card ----------
const row = (label, value) => (value === null || value === undefined || value === "" ? "" : `<dt>${esc(label)}</dt><dd>${value}</dd>`);
const plain = (state, text) => {
  let out = String(text ?? "");
  for (const c of state.candidates.values()) out = out.split(c.id).join(M.workLabel(c));
  for (const d of state.discoveries.values()) out = out.split(d.id).join("the finding");
  return out;
};
const RELATION = {
  pruned: "Stopped before it started", direct_impact: "Its assumption was proved false",
  downstream_impact: "Depends on work that was hit", replanned: "Led to a new plan", knowledge_transferred: "Was passed this finding",
};
function evidenceText(s) {
  try {
    const j = JSON.parse(s);
    if (j && "expected_total" in j) return `Expected a total of ${j.expected_total}, got ${j.actual_total}` + (j.threads ? ` with ${j.threads} threads` : "") + ".";
  } catch { /* not JSON */ }
  return s.length > 160 ? `${s.slice(0, 159)}…` : s;
}

// Everything that happened to one agent, in order: its own session as the runtime saw it.
function touches(e, c) {
  const p = e.payload ?? {};
  if (p.candidate_id === c.id || p.new_candidate_id === c.id || p.prior_candidate_id === c.id || p.destination_candidate_id === c.id) return true;
  if ((p.candidate_ids ?? []).includes(c.id) || (p.direct_candidate_ids ?? []).includes(c.id) || (p.downstream_candidate_ids ?? []).includes(c.id)) return true;
  if (p.query_ref === `query:${c.id}`) return true;
  if (e.type === "discovery.learned" && c.agent && p.discovery?.discovered_by?.id === c.agent && app.final.discoveries.get(p.discovery.id)?.finder === c.id) return true;
  return false;
}
function sessionHtml(c, state) {
  const t0 = Date.parse(app.events[0]?.timestamp ?? 0);
  const rows = app.events.slice(0, app.cursor).filter((e) => touches(e, c)).map((e) => {
    const s = Math.max(0, Math.round((Date.parse(e.timestamp) - t0) / 1000));
    const ts = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    const cls = e.type === "agent.output" ? "out" : M.KEY_EVENTS.has(e.type) ? "key" : "";
    const text = e.type === "agent.output" ? plain(state, e.payload?.redacted_preview ?? "") : M.describe(e, app.final);
    return `<li class="${cls}"><span>${ts}</span><span>${esc(text)}</span></li>`;
  });
  return rows.length ? `<div class="session"><h4>Session</h4><ol>${rows.join("")}</ol></div>` : "";
}

function cardHtml(sel, state) {
  if (sel.kind === "work") {
    const c = state.candidates.get(sel.id); if (!c) return null;
    const a = c.agent && state.agents.get(c.agent);
    const hits = M.linksByPair(state).filter((l) => l.candidate === c.id)
      .map((l) => `<li>${esc(RELATION[l.relation] ?? l.relation)}: ${esc(M.findingLabel(state.discoveries.get(l.discovery)))}</li>`);
    const found = [...state.discoveries.values()].filter((d) => d.finder === c.id).map((d) => `<li>${esc(M.findingLabel(d))}</li>`);
    const kids = [...state.candidates.values()].filter((o) => o.parents.includes(c.id)).map(M.workLabel);
    const canPause = app.kind === "live" && app.controller && a && M.look(state, c) === "working";
    const reason = c.reason && !/^(agent (started|completed)|evaluation completed)$/.test(c.reason) ? plain(state, c.reason) : null;
    return `<h3>${esc(M.workLabel(c))}</h3><p class="sub">${esc(M.teamName(c.team))} · ${esc(M.stateWord(state, c))}</p><dl>` +
      row("Dot size on the map", app.viewName === "map" ? esc(`${Math.round(M.progress(state, c) * 100)}% along, because it is ${M.stateWord(state, c).toLowerCase()}`) : null) +
      row("Relies on being true", c.assumptions.length ? c.assumptions.map((k) => `<code>${esc(k)}</code>`).join("<br>") : "Nothing the runtime can check") +
      row("Also assumes", c.hypotheses.length ? `<ul>${c.hypotheses.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>` : null) +
      row("What happened to it", hits.length ? `<ul>${hits.join("")}</ul>` : null) +
      row("Found while working on it", found.length ? `<ul>${found.join("")}</ul>` : null) +
      row("Why", reason ? esc(reason) : null) +
      row("Checks", c.outcome ? esc(c.outcome) + (c.metrics ? ` (${esc(Object.entries(c.metrics).map(([k, v]) => `${k} ${v}`).join(", "))})` : "") : null) +
      row("New plan must respect", c.constraints.length ? esc(c.constraints.join("; ")) : null) +
      row("Replaces", c.parents.length ? esc(c.parents.map((p) => M.workLabel(state.candidates.get(p))).join(", ")) : null) +
      row("Replaced by", kids.length ? esc(kids.join(", ")) : null) +
      row("Subagent", a ? esc(`${a.model ?? "model unknown"}${a.provider ? ` via ${a.provider}` : ""}`) : (M.neverStarted(c) ? "None. No subagent was ever started for it." : "Not started yet")) +
      row("Latest output", c.lastOutput ? esc(plain(state, c.lastOutput)) : null) +
      row("ID", `<code>${esc(c.id)}</code>`) + "</dl>" + sessionHtml(c, state) +
      (app.kind === "live" && a ? `<button type="button" data-action="pause-agent" data-id="${esc(a.id)}"${canPause ? "" : " disabled"}>Pause this subagent</button>` : "");
  }
  if (sel.kind === "finding") {
    const d = state.discoveries.get(sel.id); if (!d) return null;
    const effect = M.linksByPair(state).filter((l) => l.discovery === d.id)
      .map((l) => `<li>${esc(M.workLabel(state.candidates.get(l.candidate)))}: ${esc((RELATION[l.relation] ?? l.relation).toLowerCase())}</li>`);
    const kind = { negative: "Something a plan relied on is false", positive: "Something that helps other work", complementary: "Can be combined with other work" }[d.kind] ?? "";
    return `<h3>Finding</h3><p class="sub">${esc(kind)}</p><dl>` +
      row("What was found", esc(d.summary || d.id)) +
      row("Proves false", d.key ? `<code>${esc(d.key)}</code>` : null) +
      row("Evidence", d.evidence.length ? `<ul>${d.evidence.map((e) => `<li>${esc(evidenceText(e))}</li>`).join("")}</ul>` : null) +
      row("Checked", d.verified ? "Yes. Verified by a deterministic check, not by a model." : `Not yet (${esc(d.status)})`) +
      row("Found while checking", d.finder ? esc(M.workLabel(state.candidates.get(d.finder))) : (d.learned ? null : "An earlier run. This came back from memory.")) +
      row("Memory", [d.saved ? "Saved to memory" : null, d.recalled ? `Recalled ${d.recalled} time${d.recalled > 1 ? "s" : ""}` : null].filter(Boolean).join(". ") || "Not saved yet") +
      row("Effect on other work", effect.length ? `<ul>${effect.join("")}</ul>` : "None yet") +
      row("ID", `<code>${esc(d.id)}</code>`) + "</dl>";
  }
  if (sel.kind === "team") {
    const items = [...state.candidates.values()].filter((c) => c.team === sel.id);
    const g = app.viewName === "map" && app.view.geometry ? app.view.geometry().teams.find((t) => t.id === sel.id) : null;
    return `<h3>${esc(M.teamName(sel.id))}</h3><p class="sub">Team</p><dl>` +
      row("Territory", g ? esc(`${Math.round(g.share * 100)}% of the finished work so far (${g.done} passed, ${g.working} running, ${g.waiting} waiting)`) : null) +
      row("Work", items.length ? `<ul>${items.map((c) => `<li>${esc(M.workLabel(c))}: ${esc(M.stateWord(state, c).toLowerCase())}</li>`).join("")}</ul>` : "Nothing proposed yet") + "</dl>";
  }
  if (sel.kind === "suggestion") {
    const sg = M.suggestions(state).find((x) => x.id === sel.id); if (!sg) return null;
    return `<h3>${esc(sg.kind === "test" ? "Suggested test" : "Possible pathway")}</h3><p class="sub">${esc(sg.title)}</p><dl>` +
      row("Why", esc(sg.detail)) + row("Team", sg.team ? esc(M.teamName(sg.team)) : "Any") + "</dl>" +
      `<button type="button" data-action="adopt" data-text="${esc(sg.title)}">Send as a prompt</button>`;
  }
  if (sel.kind === "goal") {
    const t = M.tally(state);
    const hits = state.recalls.filter((r) => r.ids.length).length;
    return `<h3>The goal</h3><p class="sub">${esc(state.goalId ?? "Not started")}${state.goalVersion ? `, version ${state.goalVersion}` : ""}</p><dl>` +
      row("How this outline is drawn", app.viewName === "map" ? "Its size is set by the scope and only grows when a prompt widens the goal. Team territories fill it as work passes its checks." : null) +
      row("Run", `<code>${esc(state.runId ?? "")}</code>`) + row("State", esc(state.status)) +
      row("Teams", esc(state.teams.map(M.teamName).join(", "))) +
      row("Work", esc(`${t.total} pieces: ${t.done} passed, ${t.never} stopped before start, ${t.stopped} failed or paused, ${t.working + t.planned} still open`)) +
      row("Memory lookups", esc(`${state.recalls.length} lookups, ${hits} returned an earlier finding`)) +
      row("Accepted", state.accepted ? esc(M.workLabel(state.candidates.get(state.accepted))) : null) +
      row("Summary", state.summary ? esc(plain(state, state.summary)) : null) +
      row("Entire checkpoints", state.checkpoints.length ? esc(state.checkpoints.map((c) => c.id).join(", ")) : null) + "</dl>";
  }
  return null;
}

function drawCard(state) {
  const card = $("card"), stage = $("stage"), sel = app.pinned ?? app.hover;
  const markup = sel && cardHtml(sel, state);
  if (!markup) { card.hidden = true; stage.classList.remove("docked"); app.view.setLead(null); return; }
  card.innerHTML = (app.pinned ? '<button type="button" class="close" data-action="close" aria-label="Close">×</button>' : "") + markup;
  card.hidden = false;
  card.classList.toggle("follow", !app.pinned);
  if (!app.pinned) { stage.classList.remove("docked"); placeCard(); return; }
  if (app.viewName !== "map") { stage.classList.toggle("docked", app.viewName !== "search"); card.style.left = ""; card.style.right = "14px"; card.style.top = "14px"; return; }
  stage.classList.remove("docked");
  const anchor = app.view.anchorOf(sel);
  const sw = stage.clientWidth, sh = stage.clientHeight, scale = sw / app.view.width;
  const cw = card.offsetWidth, ch = card.offsetHeight;
  const right = !anchor || anchor[0] < app.view.width * 0.6;
  const left = right ? sw - cw - 14 : 14;
  const top = Math.max(14, Math.min((anchor ? anchor[1] * scale : 60) - 110, sh - ch - 14));
  card.style.right = ""; card.style.left = `${left}px`; card.style.top = `${top}px`;
  const [lx, ly] = toMapUnits(right ? left : left + cw, top + 60);
  app.view.setLead(anchor ? { sel, x: lx, y: ly } : null);
}

// Converts stage pixels to the map's own units, using where the map's drawing actually sits.
function toMapUnits(px, py) {
  const svg = $("view").querySelector("svg"), stage = $("stage").getBoundingClientRect();
  if (!svg) return [px, py];
  const r = svg.getBoundingClientRect();
  return [((px - (r.left - stage.left)) / r.width) * app.view.width, ((py - (r.top - stage.top)) / r.height) * (app.view.height ?? app.view.width)];
}

// While hovering, the card rides next to the cursor and the leader line runs
// from the shape to the card edge nearest the cursor.
function placeCard() {
  const card = $("card"), stage = $("stage");
  if (card.hidden || app.pinned || !app.mouse) return;
  const sw = stage.clientWidth, sh = stage.clientHeight, cw = card.offsetWidth, ch = card.offsetHeight;
  const { x: mx, y: my } = app.mouse, gap = 48;
  const toRight = mx + gap + cw <= sw - 6;
  const left = toRight ? mx + gap : Math.max(6, mx - gap - cw);
  const top = Math.max(6, Math.min(my - 40, sh - ch - 6));
  card.style.right = ""; card.style.left = `${left}px`; card.style.top = `${top}px`;
  if (app.viewName === "map") {
    const sel = app.hover, anchor = sel && app.view.anchorOf(sel), scale = sw / app.view.width;
    const edgeX = toRight ? left : left + cw;
    const edgeY = Math.max(top + 16, Math.min(my, top + ch - 16));
    const [ex, ey] = toMapUnits(edgeX, edgeY);
    app.view.setLead(anchor ? { sel, from: toMapUnits(mx, my), x: ex, y: ey } : null);
  }
}

// ---------- agent navigator: team > agent ----------
function agentList(state) {
  return state.teams.flatMap((t) => [...state.candidates.values()].filter((c) => c.team === t).sort((a, b) => a.order - b.order));
}
function lookDot(state, c) {
  const l = M.look(state, c);
  return M.neverStarted(c) ? "never" : l;
}
function drawAgentBar(state) {
  const sel = app.pinned;
  const crumb = $("agent-pick").querySelector(".crumb");
  if (sel?.kind === "work" && state.candidates.has(sel.id)) {
    const c = state.candidates.get(sel.id); const a = c.agent && state.agents.get(c.agent);
    crumb.innerHTML = `<span class="dim">${esc(M.teamName(c.team))} ›</span> <b>${esc(M.workLabel(c))}</b>${a?.model ? ` <span class="dim">· ${esc(a.model)}</span>` : ""}`;
  } else if (sel?.kind === "team") crumb.innerHTML = `<b>${esc(M.teamName(sel.id))}</b> <span class="dim">· whole team</span>`;
  else crumb.textContent = "All agents";
  const list = agentList(state);
  $("agent-prev").disabled = $("agent-next").disabled = list.length === 0;
  $("agent-hint").hidden = Boolean(sel);
  if (!$("agent-menu").hidden) drawAgentMenu(state);
}
function drawAgentMenu(state) {
  const sel = app.pinned;
  const html = state.teams.map((t) => {
    const items = [...state.candidates.values()].filter((c) => c.team === t).sort((a, b) => a.order - b.order);
    const running = items.filter((c) => M.look(state, c) === "working").length;
    const col = teamColour(state, t);
    return `<li class="team${sel?.kind === "team" && sel.id === t ? " on" : ""}"><button type="button" data-pick="team" data-id="${esc(t)}">` +
      `<span class="dot" style="background:${col.dot}"></span><b>${esc(M.teamName(t))}</b><small>${items.length} agent${items.length === 1 ? "" : "s"}${running ? ` · ${running} running` : ""}</small></button>` +
      `<ul>${items.map((c) => {
        const a = c.agent && state.agents.get(c.agent);
        const indent = c.parents.some((p) => state.candidates.get(p)?.team === t) ? " child" : "";
        return `<li class="agent${indent}${sel?.kind === "work" && sel.id === c.id ? " on" : ""}"><button type="button" data-pick="work" data-id="${esc(c.id)}">` +
          `<span class="st ${lookDot(state, c)}" style="--team-dark:${col.dark};--team:${col.fill}"></span><span class="nm">${esc(M.workLabel(c))}</span>` +
          `<small>${esc(M.stateWord(state, c))}${a?.model ? ` · ${esc(a.model.replace(/^claude-/, ""))}` : ""}</small></button></li>`;
      }).join("")}</ul></li>`;
  }).join("");
  $("agent-menu").innerHTML = `<button type="button" class="all" data-pick="none">All agents</button><ul class="tree">${html}</ul>`;
}
function stepAgent(dir) {
  const state = M.reduce(app.events.slice(0, app.cursor));
  const list = agentList(state); if (!list.length) return;
  const i = app.pinned?.kind === "work" ? list.findIndex((c) => c.id === app.pinned.id) : -1;
  const next = list[(i + dir + list.length) % list.length];
  app.pinned = { kind: "work", id: next.id }; render();
}

// ---------- the rest of the page ----------
function drawKey(state) {
  const teams = state.teams.map((t) => `<li>${esc(M.teamName(t))}<span class="dot" style="background:${teamColour(state, t).dot}"></span></li>`).join("");
  const sw = (style) => `<span class="sw" style="${style}"></span>`;
  const blue = state.teams.length ? teamColour(state, state.teams[1] ?? state.teams[0]) : colourFor(1);
  const rows = {
    search: `${teams}
      <li><span>Proposed, waiting in the queue</span>${sw("border:2.5px dashed #111;background:#fbfbfb")}</li>
      <li><span>Subagent working<span class="note">bar moves while it runs</span></span>${sw(`background:${blue.fill};border:2.5px solid ${blue.dark}`)}</li>
      <li><span>Passed checks</span>${sw(`background:${blue.dark};outline:3px solid #111;outline-offset:-3px`)}</li>
      <li><span>Paused or failed</span>${sw(`background:repeating-linear-gradient(45deg,#fff 0 4px,${blue.fill} 4px 8px);border:2.5px solid ${blue.dark}`)}</li>
      <li><span>Pruned before start<span class="note">collapses; no subagent ever ran</span></span>${sw("border:2px dashed #999;background:#f3f3f3")}</li>
      <li><span>Verified finding</span><span class="gem" style="background:#111"></span></li>
      <li><span>Finding hits work<span class="note">red: refuted · amber: reassess · purple: delivered</span></span><span class="ln" style="border-top:2.5px dashed #c42b1c"></span></li>
      <li><span>Lineage (replan)</span><span class="ln" style="border-color:#555"></span></li>`,
    map: `<li>Goal<span class="sw" style="background:${GOAL_GREEN.fill}"></span></li>${teams}
      <li><span>Proposed, floating<span class="note">an agent pulls it into its team</span></span><span class="dot" style="background:#fff;border:2px dashed ${blue.dark}"></span></li>
      <li><span>Agent working<span class="note">grows as it gets further</span></span><span class="dot" style="background:${blue.dark};box-shadow:0 0 0 3px ${blue.fill}"></span></li>
      <li><span>Passed checks</span><span class="dot" style="background:${blue.dark};border:2px solid #111"></span></li>
      <li><span>Paused or failed</span><span class="dot" style="background:repeating-linear-gradient(45deg,${blue.dark} 0 3px,#fff 3px 6px)"></span></li>
      <li><span>Verified finding<span class="note">pruned work pops out of the space</span></span><span class="gem" style="background:#111"></span></li>
      <li><span>Recalled from memory</span><span class="gem" style="background:#6a35c2;border-color:#6a35c2"></span></li>
      <li><span>Suggested test or pathway<span class="note">click to send it as a prompt</span></span><span class="dot" style="background:#fff;border:2px dashed #18a62b"></span></li>`,

    board: `${teams}<li><span>Columns are teams. Cards move down as work moves on.</span></li>
      <li><span>Planned</span>${sw("border:2.5px dashed #111;background:#fff")}</li>
      <li><span>Stopped</span>${sw("background:repeating-linear-gradient(45deg,#333 0 4px,#999 4px 8px)")}</li>
      <li><span>Finding</span><span class="gem" style="background:#111"></span></li>`,
    bets: `${teams}<li><span>Each row is one assumption. Work that relies on it sits in the row.</span></li>
      <li><span>Crossed out: a verified finding proved it false</span><span class="ln"></span></li>`,
  };
  $("key-rows").innerHTML = rows[app.viewName];
}

function drawStory(state) {
  const t = M.tally(state);
  const finds = [...state.discoveries.values()];
  const recalled = state.recalls.filter((r) => r.ids.length).length;
  const lines = [
    ["total", t.total, `plan${t.total === 1 ? "" : "s"} proposed by the teams`],
    ["never", t.never, "stopped before any subagent started, because an assumption was already proved false"],
    ["done", t.done, "passed their checks"],
    ["stopped", t.stopped, "failed or were paused"],
    ["open", t.working + t.planned, "still waiting or being worked on"],
    ["finds", finds.length, `finding${finds.length === 1 ? "" : "s"}, ${finds.filter((d) => d.saved).length} saved to memory`],
    ["recall", recalled, `memory lookup${recalled === 1 ? "" : "s"} returned an earlier finding`],
  ];
  const prev = app.lastTally ?? {};
  $("story").innerHTML = lines.map(([k, n, what]) => `<div class="big"><span class="n${prev[k] !== undefined && n > prev[k] ? " bump" : ""}">${n}</span><span class="what">${esc(what)}</span></div>`).join("") +
    (state.summary ? `<p class="summary">${esc(plain(state, state.summary))}</p>` : "");
  app.lastTally = Object.fromEntries(lines.map(([k, n]) => [k, n]));
}

function drawContext(state) {
  const context = M.runContext(state);
  $("goal-objective").textContent = context.objective;
  $("goal-meta").textContent = context.goalMeta;
  $("now-summary").textContent = context.nowText;
  $("run-context").dataset.status = context.status;
}

function drawCaption() {
  const cap = $("caption"); const n = app.events.length;
  let i = app.cursor - 1;
  for (let j = app.cursor - 1; j >= 0; j--) if (M.KEY_EVENTS.has(app.events[j].type)) { i = j; break; }
  if (i === app.lastCaption) return;
  app.lastCaption = i;
  const text = i < 0 ? (n ? "Press Play to watch the run step by step." : "Open a run to see what the teams are doing.") : M.describe(app.events[i], app.final);
  cap.querySelector(".text").textContent = text;
  cap.querySelector(".step").textContent = i < 0 ? "" : `Step ${i + 1} of ${n}`;
  cap.classList.remove("swap"); void cap.offsetWidth; cap.classList.add("swap");
}

function drawTimeline() {
  const n = app.events.length;
  if ($("ticks").childElementCount !== n) {
    $("ticks").innerHTML = app.events.map((e, i) => `<i class="${M.KEY_EVENTS.has(e.type) ? "key" : ""}" style="left:${n > 1 ? (i / (n - 1)) * 100 : 0}%"></i>`).join("");
  }
  [...$("ticks").children].forEach((t, i) => t.classList.toggle("future", i >= app.cursor));
  $("head").style.left = `${n > 1 ? (Math.max(0, app.cursor - 1) / (n - 1)) * 100 : 0}%`;
  $("scrub").max = n; $("scrub").value = app.cursor; $("scrub").disabled = n === 0;
  $("play").disabled = n === 0; $("play").textContent = app.timer ? "Pause" : "Play";
  $("latest").disabled = n === 0 || app.cursor === n;
  $("step-label").textContent = `${app.cursor} / ${n}`;
}

// Event time in the viewer's local time, e.g. 1:52:04 PM. Hover shows the full time and step number.
const TIME = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", second: "2-digit" });
function when(e) { const d = new Date(e.timestamp); return Number.isNaN(d.getTime()) ? "" : TIME.format(d); }

function drawLog() {
  const log = $("log");
  if (log.childElementCount !== app.events.length) {
    const noise = M.noiseFlags(app.events);
    const hidden = noise.filter(Boolean).length;
    $("log-noise").textContent = hidden ? (log.classList.contains("all") ? `Hide ${hidden} routine agent lines` : `Show ${hidden} routine agent lines`) : "";
    log.innerHTML = app.events.map((e, i) => `<li data-i="${i}" class="${M.KEY_EVENTS.has(e.type) ? "key" : ""}${noise[i] ? " noise" : ""}"><span class="seq" title="${esc(`${e.timestamp} · step ${e.sequence}`)}">${esc(when(e))}</span><span>${esc(M.describe(e, app.final))}</span></li>`).join("");
  }
  [...log.children].forEach((li, i) => { li.classList.toggle("future", i >= app.cursor); li.classList.toggle("now", i === app.cursor - 1); });
  const now = log.children[app.cursor - 1];
  if (now && (now.offsetTop < log.scrollTop || now.offsetTop > log.scrollTop + log.clientHeight - 30)) log.scrollTo({ top: now.offsetTop - log.clientHeight / 2, behavior: app.timer ? "smooth" : "auto" });
}

$("log-noise").addEventListener("click", () => {
  const log = $("log"); log.classList.toggle("all");
  const n = log.querySelectorAll("li.noise").length;
  $("log-noise").textContent = log.classList.contains("all") ? `Hide ${n} routine agent lines` : `Show ${n} routine agent lines`;
});

function drawChrome(state) {
  const b = $("banner");
  if (state.scripted && app.kind !== "demo" && app.kind !== "sample" && !app.synthetic) { b.hidden = false; b.className = "scripted"; b.textContent = "Scripted proposals, live execution. Only the propose step was scripted."; }
  else b.hidden = true;
  $("pause-run").disabled = !(app.kind === "live" && app.controller && state.status === "running");
  document.querySelectorAll(".views button").forEach((btn) => btn.classList.toggle("on", btn.dataset.view === app.viewName));
}

// FLIP: cards that move between lanes or rows glide instead of jumping.
function withFlip(fn) {
  const root = $("view");
  const before = new Map([...root.querySelectorAll("[data-flip]")].map((el) => [el.dataset.flip, el.getBoundingClientRect()]));
  fn();
  for (const el of root.querySelectorAll("[data-flip]")) {
    const was = before.get(el.dataset.flip);
    if (!was) { if (before.size) { el.classList.add("fresh"); setTimeout(() => el.classList.remove("fresh"), 500); } continue; }
    const now = el.getBoundingClientRect();
    const dx = was.left - now.left, dy = was.top - now.top;
    if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
    el.style.transition = "none"; el.style.transform = `translate(${dx}px, ${dy}px)`;
    el.getBoundingClientRect();
    el.style.transition = "transform .5s cubic-bezier(.2,.7,.2,1), opacity .35s, background .3s"; el.style.transform = "";
  }
}

// The findings panel (top right of the map). Collapsible; each row opens that finding's card.
function drawFindings(state, ctx) {
  const box = $("findings");
  box.hidden = app.viewName !== "map" || state.discoveries.size === 0;
  if (box.hidden) { app.view.setFindingAnchors?.(new Map()); return; }
  const closed = localStorage.getItem("goalmap.findings") === "closed";
  box.classList.toggle("closed", closed);
  box.querySelector(".fh").setAttribute("aria-expanded", String(!closed));
  const ds = [...state.discoveries.values()].sort((a, b) => a.order - b.order);
  box.querySelector(".count").textContent = `${ds.length}`;
  const list = box.querySelector(".frows"); const sel = app.pinned ?? app.hover;
  const had = new Set([...list.children].map((li) => li.dataset.id));
  list.innerHTML = ds.map((d) => {
    const bits = [d.verified ? "verified" : "not verified yet"];
    if (d.saved) bits.push("saved to memory");
    if (d.recalled) bits.push(d.learned ? "recalled later" : "recalled from memory");
    const hits = state.links.filter((l) => l.discovery === d.id).length;
    if (hits) bits.push(`hit ${hits} plan${hits === 1 ? "" : "s"}`);
    const cls = [d.kind === "positive" ? "helps" : "", d.verified ? "" : "unverified", ctx.dimFindings && !ctx.dimFindings.has(d.id) ? "dim" : "",
      sel?.kind === "finding" && sel.id === d.id ? "on" : "", had.size && !had.has(d.id) ? "fresh" : ""].filter(Boolean).join(" ");
    return `<li data-kind="finding" data-id="${esc(d.id)}" class="${cls}"><span class="gem"></span><span><b>${esc(M.findingLabel(d))}</b><small>${esc(bits.join(" · "))}</small></span></li>`;
  }).join("");
  placeFindingAnchors();
}
// Tells the map where each finding's row is, so its lines start there (the header when collapsed).
function placeFindingAnchors() {
  const box = $("findings"), svg = $("view").querySelector("svg");
  if (box.hidden || !svg || !app.view.setFindingAnchors) return;
  const s = svg.getBoundingClientRect(), scale = s.width / app.view.width, head = box.querySelector(".fh .gem").getBoundingClientRect();
  const closed = box.classList.contains("closed"), anchors = new Map();
  app.view.setFindingLines?.(!closed);
  for (const li of box.querySelectorAll("li")) {
    const g = (closed ? head : li.querySelector(".gem").getBoundingClientRect());
    anchors.set(li.dataset.id, [(g.left - s.left) / scale, (g.top + g.height / 2 - s.top) / scale]);
  }
  app.view.setFindingAnchors(anchors);
}

function drawHow(state) {
  const btn = $("how"), panel = $("how-panel");
  btn.hidden = app.viewName !== "map";
  if (btn.hidden || panel.hidden || !app.view.geometry) return;
  const g = app.view.geometry();
  const pct = (x) => `${Math.round(x * 100)}%`;
  const teamRows = g.teams.map((t) => `<tr><td>${esc(M.teamName(t.id))}</td><td>${t.done}</td><td>${t.working}</td><td>${t.waiting}</td><td>${pct(t.share)}</td></tr>`).join("");
  panel.innerHTML = `
    <h3>The green goal</h3>
    <p>The green field is the goal. Its size is set by the scope, not by progress: it starts at a fixed size and only grows when someone sends a prompt that widens the goal (18% larger per prompt). This run has had ${g.prompts} such prompt${g.prompts === 1 ? "" : "s"}.</p>
    <h3>Team territories</h3>
    <p>Each team owns a slice of the goal, sized by the work it still has in play (stopped work no longer counts). A slice fills from the centre outwards in proportion to its plans that passed their checks (${g.doneAll} of ${g.liveTotal} plans in play so far); the translucent margin past that is work in progress. A thin rim of the goal stays open until a candidate is accepted.${g.finished ? " A candidate was accepted, so the rim has closed." : ""}</p>
    ${teamRows ? `<table><tr><th>Team</th><th>Passed</th><th>Running</th><th>Waiting</th><th>Slice</th></tr>${teamRows}</table>` : ""}
    <h3>Where each agent's dot sits</h3>
    <p>Finished work sits inside its territory, packed from the centre outwards in the order it was proposed. Running agents sit on the territory's edge, its frontier. Proposed work floats in the open next to its team until an agent claims it and pulls it in. Work stopped before any agent started pops out of the space.</p>
    <h3>How big each dot is</h3>
    <p>A dot's size follows how far its work has got (proposed dots are small and hollow). Dot sizes shrink overall as the run gets bigger, so a 240-agent swarm still fits.</p>
    <h3>Findings and memory</h3>
    <p>Findings are listed in the panel at the top right; lines run from each one to the work it hit (red: refuted, amber: needs reassessment, purple: delivered). Purple lines to the memory store mean a finding was saved or recalled.</p>
    <p class="note">Position inside the field means nothing on its own. Drag to pan, scroll to zoom, double-click to fit.</p>`;
}

function render() {
  const state = M.reduce(app.events.slice(0, app.cursor));
  const ctx = focusFor(state);
  withFlip(() => app.view.update(state, ctx));
  drawFindings(state, ctx);
  drawHow(state);
  drawKey(state); drawStory(state); drawContext(state); drawCaption(); drawTimeline(); drawLog(); drawChrome(state); drawCard(state); drawAgentBar(state);
  if (app.unknown.size) setConn(`Unknown event types: ${[...app.unknown].join(", ")}`, "error");
}

function setView(name) {
  if (!VIEWS[name]) name = "map";
  app.view?.unmount();
  app.viewName = name; app.view = VIEWS[name](); app.view.mount($("view"));
  localStorage.setItem("goalmap.view", name);
  const url = new URL(location.href); url.searchParams.set("view", name); history.replaceState(null, "", url);
  render();
}

// ---------- loading runs ----------
function setConn(text, kind = "") { const p = $("conn"); p.textContent = text; p.className = `pill ${kind}`; }
function setCtl(text, error = false) { const p = $("ctl-status"); p.textContent = text; p.classList.toggle("error", error); }

// Live runs come from GET /runs on the runtime. "Other run ID…" stays as a fallback
// for runtimes that predate that endpoint.
function liveRunOption(id, label = id) {
  const o = document.createElement("option"); o.value = `live:${id}`; o.textContent = label; return o;
}
function selectLiveRun(id) {
  const group = $("live-runs");
  if (![...group.children].some((o) => o.value === `live:${id}`)) group.prepend(liveRunOption(id));
  group.hidden = false; $("run-pick").value = `live:${id}`; $("run").hidden = true;
}
async function loadLiveRuns() {
  const group = $("live-runs"), keep = $("run-pick").value;
  app.api = $("api").value.trim().replace(/\/+$/, "");
  let runs;
  try { runs = (await getJson("/runs")).runs ?? []; } catch { return; }
  group.replaceChildren(...runs.map((r) => liveRunOption(r.run_id,
    `${r.run_id} · ${r.status} · ${r.event_count} events · ${(r.team_ids ?? []).length} teams`)));
  if (keep.startsWith("live:") && ![...group.children].some((o) => o.value === keep)) group.prepend(liveRunOption(keep.slice(5)));
  group.hidden = !group.children.length;
  $("run-pick").value = keep;
}

async function getJson(path, options) {
  let res;
  try { res = await fetch(app.api + path, options); }
  catch { throw new Error(`Cannot reach the runtime at ${app.api}. Is it running?`); }
  if (!res.ok) { let detail = ""; try { detail = (await res.json()).detail ?? ""; } catch { /* empty */ } throw new Error(`${res.status} ${detail || res.statusText}`); }
  return res.json();
}

function reset(kind, runId) {
  app.source?.close(); app.source = null; stopPlay();
  Object.assign(app, { kind, runId, events: [], seen: new Set(), final: M.emptyState(), cursor: 0, following: kind === "live", pinned: null, hover: null, synthetic: false, unknown: new Set(), lastCaption: -2, lastTally: null });
  const url = new URL(location.href); url.searchParams.set("run", runId); history.replaceState(null, "", url);
  render();
}

// Where a replay starts: ?at=N and ?pick=kind:id deep-link to a moment.
function startAt() {
  const at = Number(params.get("at"));
  app.cursor = at > 0 ? Math.min(at, app.events.length) : app.events.length;
  const pick = params.get("pick");
  if (pick && pick.includes(":")) { const i = pick.indexOf(":"); app.pinned = { kind: pick.slice(0, i), id: pick.slice(i + 1) }; }
  render();
}

async function openSample() {
  reset("sample", "sample");
  setConn("Loading sample…");
  try {
    const text = await (await fetch(SAMPLE_URL)).text();
    app.synthetic = true; app.following = false;
    addEvents(text.split("\n").filter((l) => l.trim()).map((l) => JSON.parse(l)));
    startAt(); setConn(`Sample · test harness, not live · ${app.events.length} events`);
  } catch (err) { setConn(`Could not load the sample: ${err.message}`, "error"); }
}

async function openDemo(name) {
  reset("demo", name);
  setConn("Loading…");
  try {
    const text = await (await fetch(DEMOS[name])).text();
    app.following = false;
    addEvents(text.split("\n").filter((l) => l.trim()).map((l) => JSON.parse(l)));
    setConn(`Walkthrough · synthetic · ${app.events.length} events`);
    if (params.get("at")) { startAt(); return; }
    app.cursor = 0; render();
    if (params.get("autoplay") !== "0") setTimeout(() => { if (!app.timer && app.cursor === 0) $("play").click(); }, 700);
  } catch (err) { setConn(`Could not load: ${err.message}`, "error"); }
}

async function openRun(runId) {
  reset(runId === "fixture" ? "fixture" : "live", runId);
  setConn(`Opening ${runId}…`);
  try {
    const health = await getJson("/health");
    app.controller = health.controller_attached === true;
    const graph = await getJson(`/runs/${encodeURIComponent(runId)}/graph`);
    app.synthetic = graph.synthetic === true || graph.snapshot?.synthetic === true;
    if (Array.isArray(graph.events)) {        // the fixture sends its whole log with the graph
      app.following = false; addEvents(graph.events); startAt();
      setConn(`Fixture · synthetic · ${app.events.length} events`); return;
    }
    setConn(`Live · ${runId} · waiting for events`, "live");
    const source = new EventSource(`${app.api}/runs/${encodeURIComponent(runId)}/events?after_sequence=0`);
    app.source = source;
    source.onmessage = (msg) => {
      let event; try { event = JSON.parse(msg.data); } catch { return; }
      addEvents([event]);
      setConn(`Live · ${runId} · ${app.events.length} events · ${app.final.status}`, "live");
      if (!app.controller) setCtl("Controls are off: the runtime has no run controller attached.");
    };
    source.onerror = () => {
      if (app.source !== source) return;
      if (["completed", "failed", "canceled"].includes(app.final.status)) { source.close(); setConn(`${runId} has ended · ${app.events.length} events`); }
      else setConn(`Lost the connection to ${runId}. Retrying…`, "error");
    };
  } catch (err) { setConn(err.message, "error"); }
}

function openFromForm() {
  app.api = $("api").value.trim().replace(/\/+$/, "");
  const choice = $("run-pick").value;
  if (DEMOS[choice]) openDemo(choice);
  else if (choice === "sample") openSample();
  else if (choice === "fixture") openRun("fixture");
  else if (choice.startsWith("live:")) openRun(choice.slice(5));
  else if ($("run").value.trim()) openRun($("run").value.trim());
  else { $("run").focus(); setConn("Type a run ID first", "error"); }
}

// ---------- playback ----------
function stopPlay() { clearTimeout(app.timer); app.timer = null; }
function step() {
  if (app.cursor >= app.events.length) { stopPlay(); app.following = app.kind === "live"; render(); return; }
  const key = (e) => e && M.KEY_EVENTS.has(e.type) && !(e.type === "memory.recalled" && !(e.payload?.discovery_ids ?? []).length);
  // Big swarms: move several ordinary events per frame, but always stop on a key event.
  const chunk = app.events.length > 400 ? Math.ceil(app.events.length / 160) : 1;
  let moved = 0;
  do { app.cursor += 1; moved += 1; } while (moved < chunk && app.cursor < app.events.length && !key(app.events[app.cursor - 1]) && !key(app.events[app.cursor]));
  render();
  const prev = app.events[app.cursor - 1], next = app.events[app.cursor];
  if (chunk > 1 && !key(prev)) { app.timer = setTimeout(step, (key(next) ? 500 : 220) / app.speed); return; }
  const wait = key(prev) ? 1400 : key(next) ? 600 : prev?.type === "agent.output" ? 520 : 260;
  app.timer = setTimeout(step, wait / app.speed);
}

// ---------- wiring ----------
async function post(path, body) { return getJson(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
const pick = (el) => { const t = el.closest?.("[data-kind]"); return t ? { kind: t.dataset.kind, id: t.dataset.id } : null; };

document.querySelectorAll(".views button").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
$("how").addEventListener("click", () => { const p = $("how-panel"); p.hidden = !p.hidden; $("how").setAttribute("aria-expanded", String(!p.hidden)); $("how").textContent = p.hidden ? "How is this drawn?" : "Close"; render(); });
$("run-pick").addEventListener("change", () => { $("run").hidden = $("run-pick").value !== "live"; if ($("run-pick").value !== "live") openFromForm(); else $("run").focus(); });
$("api").addEventListener("change", () => loadLiveRuns());
$("open-form").addEventListener("submit", (e) => { e.preventDefault(); openFromForm(); });
$("play").addEventListener("click", () => {
  if (app.timer) { stopPlay(); render(); return; }
  if (app.cursor >= app.events.length) app.cursor = 0;
  app.following = false; app.pinned = null; app.hover = null; step();
});
$("speed").addEventListener("change", (e) => { app.speed = Number(e.target.value); });
$("scrub").addEventListener("input", (e) => { stopPlay(); app.cursor = Number(e.target.value); app.following = app.kind === "live" && app.cursor === app.events.length; render(); });
$("latest").addEventListener("click", () => { stopPlay(); app.cursor = app.events.length; app.following = app.kind === "live"; render(); });
$("log").addEventListener("click", (e) => { const li = e.target.closest("li"); if (!li) return; stopPlay(); app.cursor = Number(li.dataset.i) + 1; app.following = false; render(); });

const POINTER_ZONES = ["view", "findings"];
const skip = (e) => e.target.closest?.("#card, #how, #how-panel, .fh");
POINTER_ZONES.slice(1).forEach((z) => {
  $(z).addEventListener("mousemove", (e) => { const box = $("stage").getBoundingClientRect(); app.mouse = { x: e.clientX - box.left, y: e.clientY - box.top }; placeCard(); });
  $(z).addEventListener("mouseover", (e) => { if (skip(e)) return; const sel = pick(e.target); if (!same(sel, app.hover)) { app.hover = sel; if (!app.pinned) render(); } });
  $(z).addEventListener("mouseleave", () => { if (app.hover) { app.hover = null; if (!app.pinned) render(); } });
  $(z).addEventListener("click", (e) => {
    if (e.target.closest(".fh")) { localStorage.setItem("goalmap.findings", $("findings").classList.contains("closed") ? "open" : "closed"); render(); setTimeout(placeFindingAnchors, 320); return; }
    const sel = pick(e.target); if (!sel) return; app.pinned = same(sel, app.pinned) ? null : sel; render();
  });
});
$("view").addEventListener("mousemove", (e) => {
  const box = $("stage").getBoundingClientRect();
  app.mouse = { x: e.clientX - box.left, y: e.clientY - box.top };
  placeCard();
});
$("view").addEventListener("mouseover", (e) => {
  const sel = pick(e.target); const next = sel?.kind === "goal" || app.viewName === "map" ? null : sel;
  if (!same(next, app.hover)) { app.hover = next; if (!app.pinned) render(); }
});
$("view").addEventListener("mouseleave", () => { if (app.hover) { app.hover = null; if (!app.pinned) render(); } });
$("view").addEventListener("click", (e) => { const sel = pick(e.target); app.pinned = same(sel, app.pinned) ? null : sel; render(); });
$("card").addEventListener("click", async (e) => {
  const action = e.target.dataset?.action;
  if (action === "close") { app.pinned = null; render(); }
  if (action === "adopt") { $("prompt-text").value = e.target.dataset.text; $("prompt-text").focus(); }
  if (action === "pause-agent") {
    e.target.disabled = true;
    try { await post(`/agents/${encodeURIComponent(e.target.dataset.id)}/pause`, { reason: "Paused from the goal map" }); setCtl("Pause requested."); }
    catch (err) { setCtl(err.message, true); }
  }
});
$("pause-run").addEventListener("click", async () => {
  try { await post(`/runs/${encodeURIComponent(app.runId)}/pause`, { reason: "Paused from the goal map" }); setCtl("Pause requested for the run."); }
  catch (err) { setCtl(err.message, true); }
});
$("start-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const objective = $("objective").value.trim();
  if (!objective) { setCtl("Write an objective first.", true); return; }
  app.api = $("api").value.trim().replace(/\/+$/, ""); setCtl("Starting…");
  try {
    const res = await post("/runs", { objective });
    setCtl(`Started ${res.run_id}.`); selectLiveRun(res.run_id); openRun(res.run_id); loadLiveRuns();
  } catch (err) { setCtl(err.message.startsWith("503") ? "The runtime has no run controller attached, so it cannot start runs. Start it with scripts/demo_run.py." : err.message, true); }
});
$("agent-pick").addEventListener("click", (e) => {
  e.stopPropagation();
  const menu = $("agent-menu"); menu.hidden = !menu.hidden;
  $("agent-pick").setAttribute("aria-expanded", String(!menu.hidden));
  if (!menu.hidden) drawAgentMenu(M.reduce(app.events.slice(0, app.cursor)));
});
$("agent-menu").addEventListener("click", (e) => {
  const b = e.target.closest("[data-pick]"); if (!b) return;
  app.pinned = b.dataset.pick === "none" ? null : { kind: b.dataset.pick, id: b.dataset.id };
  $("agent-menu").hidden = true; render();
});
document.addEventListener("click", (e) => { if (!e.target.closest("#agentbar")) $("agent-menu").hidden = true; });
$("prompt-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("prompt-text").value.trim(); if (!text) return;
  if (app.kind !== "live") { $("prompt-status").textContent = "Connect to a live runtime to send this. Prompts start a new swarm in the same project memory."; return; }
  $("prompt-status").textContent = "Sending…";
  try { const res = await post("/runs", { objective: text }); $("prompt-status").textContent = `Started ${res.run_id}.`; $("prompt-text").value = ""; openRun(res.run_id); }
  catch (err) { $("prompt-status").textContent = err.message.startsWith("503") ? "The runtime has no run controller attached." : err.message; }
});
$("agent-prev").addEventListener("click", () => stepAgent(-1));
$("agent-next").addEventListener("click", () => stepAgent(1));
window.addEventListener("resize", () => { placeFindingAnchors(); drawCard(M.reduce(app.events.slice(0, app.cursor))); });
document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select")) return;
  if (e.key === " ") { e.preventDefault(); $("play").click(); }
  if (e.key === "ArrowRight" && app.cursor < app.events.length) { stopPlay(); app.cursor += 1; render(); }
  if (e.key === "ArrowLeft" && app.cursor > 0) { stopPlay(); app.cursor -= 1; app.following = false; render(); }
  if (e.key === "Escape") { app.pinned = null; $("agent-menu").hidden = true; render(); }
  if (e.key === "]" ) stepAgent(1);
  if (e.key === "[") stepAgent(-1);
});

// Never fail silently: show page errors in the status pill.
window.addEventListener("error", (e) => setConn(`Page error: ${e.message}`, "error"));

// ---------- start ----------
// The runtime API only accepts http://localhost:5173 and :3000, so 127.0.0.1 would fail on CORS.
if (location.hostname === "127.0.0.1") location.replace(location.href.replace("//127.0.0.1", "//localhost"));
$("api").value = params.get("api") ?? "http://127.0.0.1:8000";
app.api = $("api").value;
const firstRun = params.get("run") ?? "demo-reroute";
if (firstRun === "sample" || firstRun === "fixture" || DEMOS[firstRun]) { $("run-pick").value = firstRun; $("run").hidden = true; }
else selectLiveRun(firstRun);
loadLiveRuns();
if (params.get("how") === "1") { $("how-panel").hidden = false; $("how").textContent = "Close"; }
setView(params.get("view") ?? localStorage.getItem("goalmap.view") ?? "map");
openFromForm();
