import {
  KNOWN_TYPES, KEY_EVENTS, reduce, describe, teamName, agentForCandidate, agentTeam,
} from "./model.js";

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---------- geometry (shapes follow the owner's sketch) ----------
const W = 1100, H = 790;
const fromSketch = (pts) => pts.map(([x, y]) => [x * 1.111 - 280, y * 1.111 - 110]);
const GOAL = fromSketch([[549, 240], [826, 234], [1198, 537], [1163, 640], [793, 694], [548, 595], [385, 479], [408, 315]]);
const TEAM_SHAPES = [
  fromSketch([[549, 247], [668, 348], [655, 395], [572, 432], [460, 527], [394, 480], [414, 319]]),
  fromSketch([[725, 318], [885, 340], [960, 400], [958, 520], [785, 560], [567, 495], [570, 435], [660, 395], [680, 352]]),
];
const EXTRA_TEAM_SPOTS = [[842, 532, 105], [520, 575, 70], [665, 205, 48], [930, 430, 55]];
const TEAM_RADIUS = [112, 128];
const COLOURS = [
  { fill: "#dbb766", dot: "#ee6a12", dark: "#a8650d" },
  { fill: "#90c0f6", dot: "#0b4fae", dark: "#0b4aa6" },
  { fill: "#cbb6ee", dot: "#6a35c2", dark: "#5126a0" },
  { fill: "#a6e0d6", dot: "#0f8577", dark: "#0b6459" },
  { fill: "#f2b9cf", dot: "#c2306f", dark: "#97204f" },
  { fill: "#d9d9d9", dot: "#555555", dark: "#3d3d3d" },
];
const colourFor = (i) => COLOURS[Math.min(i, COLOURS.length - 1)];

function seeded(text) {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); }
  return () => {
    h += 0x6d2b79f5; let t = h;
    t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const centre = (pts) => [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length];
const scaleAbout = (pts, f) => { const [cx, cy] = centre(pts); return pts.map(([x, y]) => [cx + (x - cx) * f, cy + (y - cy) * f]); };
// An uneven polygon, stable for a given id.
function blob(id, cx, cy, r, sides = 6, squash = 0.72) {
  const rnd = seeded(id); const turn = rnd() * Math.PI * 2; const pts = [];
  for (let i = 0; i < sides; i++) {
    const a = turn + (i / sides) * Math.PI * 2; const k = 0.78 + rnd() * 0.34;
    pts.push([cx + Math.cos(a) * r * k, cy + Math.sin(a) * r * k * squash]);
  }
  return pts;
}
const points = (pts) => pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
// Size grows with finished steps and levels off, so one busy agent cannot swamp the map.
const growth = (steps, rate) => 1 - Math.exp(-steps / rate);

function layout(state) {
  const teams = state.teams.map((id, i) => {
    const members = [...state.agents.values()].filter((a) => agentTeam(state, a) === id);
    const waiting = [...state.candidates.values()].filter((c) => c.team === id && !agentForCandidate(state, c.id));
    const steps = members.reduce((s, a) => s + a.steps, 0);
    const f = 0.62 + 0.38 * growth(steps + members.length + waiting.length * 0.5, 5);
    let shape, radius;
    if (i < TEAM_SHAPES.length) { shape = scaleAbout(TEAM_SHAPES[i], f); radius = TEAM_RADIUS[i] * f; }
    else {
      const [x, y, r] = EXTRA_TEAM_SPOTS[(i - TEAM_SHAPES.length) % EXTRA_TEAM_SPOTS.length];
      shape = blob(id, x, y, r * f, 7, 0.8); radius = r * f * 0.8;
    }
    return { id, index: i, colour: colourFor(i), shape, radius, centre: centre(shape), members, waiting, steps };
  });
  const agents = new Map(); const waiting = new Map();
  for (const t of teams) {
    const items = [...t.members.map((a) => ({ a })), ...t.waiting.map((c) => ({ c }))];
    const n = items.length;
    items.forEach((item, j) => {
      const id = item.a ? item.a.id : item.c.id; const rnd = seeded(id);
      const angle = (j / n) * Math.PI * 2 + rnd() * 0.6 - 0.9;
      const dist = n === 1 ? 0 : t.radius * (n > 4 ? 0.55 : 0.45);
      const cx = t.centre[0] + Math.cos(angle) * dist, cy = t.centre[1] + Math.sin(angle) * dist * 0.7;
      const size = n === 1 ? 1 : n > 4 ? 0.55 : 0.75;
      if (item.a) {
        const r = t.radius * size * (0.3 + 0.3 * growth(item.a.steps, 4));
        agents.set(id, { agent: item.a, team: t, cx, cy, r, shape: blob(id, cx, cy, r) });
      } else {
        const r = t.radius * size * 0.26;
        waiting.set(id, { candidate: item.c, team: t, cx, cy, r, shape: blob(id, cx, cy, r) });
      }
    });
  }
  const perFinder = new Map(); const discoveries = new Map();
  for (const d of state.discoveries.values()) {
    const home = agents.get(d.by); const k = perFinder.get(d.by) ?? 0; perFinder.set(d.by, k + 1);
    let x, y;
    if (home) {
      const a = -1.0 + k * 1.1;
      x = home.cx + Math.cos(a) * (home.r + 22); y = home.cy + Math.sin(a) * (home.r * 0.72 + 22);
    } else { x = 250 + discoveries.size * 34; y = 250; }
    discoveries.set(d.id, { discovery: d, x: Math.max(20, Math.min(W - 20, x)), y: Math.max(20, Math.min(H - 20, y)) });
  }
  return { teams, agents, waiting, discoveries };
}

// ---------- app state ----------
const app = {
  api: "", runId: "", events: [], seen: new Set(), synthetic: false, live: false,
  cursor: 0, following: true, source: null, timer: null, pinned: null, hover: null,
  unknown: new Set(), controller: false,
};

function shown() { return reduce(app.events.slice(0, app.cursor)); }

function addEvents(list) {
  let added = 0;
  for (const e of list) {
    if (!e || !e.event_id || app.seen.has(e.event_id)) continue;
    app.seen.add(e.event_id); app.events.push(e); added += 1;
    if (!KNOWN_TYPES.has(e.type)) app.unknown.add(e.type);
  }
  if (added) {
    app.events.sort((a, b) => a.sequence - b.sequence);
    if (app.following) app.cursor = app.events.length;
    render();
  }
}

// ---------- drawing ----------
function agentLook(state, a) {
  const c = state.candidates.get(a.candidate);
  if (a.status === "paused" || c?.status === "pruned" || c?.status === "paused") return "paused";
  if (c?.status === "validated" || (state.accepted && a.history.includes(state.accepted))) return "finished";
  return "working";
}

function drawMap(state, lay) {
  const out = [];
  out.push("<defs>");
  out.push(`<clipPath id="clip-goal"><polygon points="${points(GOAL)}"/></clipPath>`);
  for (const t of lay.teams) {
    out.push(`<clipPath id="clip-team-${t.index}"><polygon points="${points(t.shape)}"/></clipPath>`);
    out.push(`<pattern id="stripe-${t.index}" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
      `<rect width="9" height="9" fill="${t.colour.dark}"/><line x1="0" y1="0" x2="0" y2="9" stroke="${t.colour.fill}" stroke-width="5"/></pattern>`);
  }
  out.push("</defs>");
  out.push(`<polygon data-kind="goal" data-id="goal" points="${points(GOAL)}" fill="#c2f5b8"/>`);
  out.push(GOAL.map(([x, y]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="6" fill="#18a62b"/>`).join(""));
  out.push('<g clip-path="url(#clip-goal)">');
  for (const t of lay.teams) {
    out.push(`<polygon data-kind="team" data-id="${esc(t.id)}" points="${points(t.shape)}" fill="${t.colour.fill}"/>`);
  }
  out.push("</g>");
  for (const [id, pos] of lay.agents) {
    const look = agentLook(state, pos.agent);
    const fill = look === "paused" ? `url(#stripe-${pos.team.index})` : pos.team.colour.dark;
    const outline = look === "finished" ? ' stroke="#111" stroke-width="4" stroke-linejoin="round"' : "";
    out.push(`<g clip-path="url(#clip-team-${pos.team.index})"><polygon data-kind="agent" data-id="${esc(id)}" points="${points(pos.shape)}" fill="${fill}"${outline}/></g>`);
  }
  for (const [id, pos] of lay.waiting) {
    const st = pos.candidate.status;
    const stopped = st === "pruned" || st === "failed" || st === "canceled";
    const fill = stopped ? `url(#stripe-${pos.team.index})` : st === "validated" ? pos.team.colour.dark : "none";
    const stroke = st === "validated" ? "#111" : pos.team.colour.dark;
    out.push(`<g clip-path="url(#clip-team-${pos.team.index})"><polygon data-kind="candidate" data-id="${esc(id)}" points="${points(pos.shape)}" fill="${fill}" stroke="${stroke}" stroke-width="3" stroke-linejoin="round"${stopped || st === "validated" ? "" : ' stroke-dasharray="6 5"'} pointer-events="all"/></g>`);
  }
  for (const l of state.links) {
    const from = lay.discoveries.get(l.discovery);
    const target = agentForCandidate(state, l.candidate);
    const to = (target && lay.agents.get(target.id)) ?? lay.waiting.get(l.candidate);
    if (!from || !to) continue;
    const dash = l.relation === "downstream_impact" ? ' stroke-dasharray="9 7"'
      : l.relation === "knowledge_transferred" ? ' stroke-dasharray="2 6" stroke-linecap="round"' : "";
    out.push(`<line x1="${from.x.toFixed(1)}" y1="${from.y.toFixed(1)}" x2="${to.cx.toFixed(1)}" y2="${to.cy.toFixed(1)}" stroke="#111" stroke-width="2.5"${dash} pointer-events="none"/>`);
    out.push(`<circle cx="${to.cx.toFixed(1)}" cy="${to.cy.toFixed(1)}" r="4.5" fill="#111" pointer-events="none"/>`);
  }
  for (const [id, pos] of lay.discoveries) {
    const helps = pos.discovery.kind === "positive";
    const s = 10;
    out.push(`<polygon data-kind="discovery" data-id="${esc(id)}" points="${pos.x},${pos.y - s} ${pos.x + s},${pos.y} ${pos.x},${pos.y + s} ${pos.x - s},${pos.y}" ` +
      `fill="${helps ? "#fff" : "#111"}" stroke="#111" stroke-width="2.5"${pos.discovery.verified ? "" : ' stroke-dasharray="3 3"'}/>`);
  }
  const sel = app.pinned ?? app.hover;
  const anchor = sel && anchorOf(sel, lay);
  if (anchor) {
    const box = cardBox(anchor);
    out.push(`<line x1="${anchor[0].toFixed(1)}" y1="${anchor[1].toFixed(1)}" x2="${box.lineX}" y2="${box.lineY}" stroke="#444" stroke-width="2.5" pointer-events="none"/>`);
  }
  $("map").innerHTML = out.join("");
}

function anchorOf(sel, lay) {
  if (sel.kind === "agent") { const p = lay.agents.get(sel.id); return p && [p.cx, p.cy]; }
  if (sel.kind === "candidate") { const p = lay.waiting.get(sel.id); return p && [p.cx, p.cy]; }
  if (sel.kind === "team") { const t = lay.teams.find((x) => x.id === sel.id); return t && [t.shape[0][0] * 0.5 + t.centre[0] * 0.5, t.shape[0][1] * 0.5 + t.centre[1] * 0.5]; }
  if (sel.kind === "discovery") { const p = lay.discoveries.get(sel.id); return p && [p.x, p.y]; }
  if (sel.kind === "goal") return [GOAL[4][0], GOAL[4][1] - 40];
  return null;
}

// The card sits on whichever side of the picked shape has more room.
function cardBox(anchor) {
  // Kept against a side edge so it covers as little of the map as possible.
  const cw = 300, right = anchor[0] < W * 0.62;
  const x = right ? W - cw - 14 : 14;
  const y = Math.max(14, Math.min(anchor[1] - 120, H - 470));
  return { x, y, lineX: right ? x : x + cw, lineY: Math.max(y + 40, Math.min(anchor[1], y + 300)) };
}

const STATUS_WORDS = {
  running: "Working", leased: "Reserved, about to start", paused: "Paused",
  replanned: "Working on a new plan", waiting: "Waiting",
};
const RELATION_WORDS = {
  direct_impact: "contradicts", downstream_impact: "affects, through a dependency,",
  pruned: "stopped", replanned: "led to the new plan", knowledge_transferred: "was passed to",
};

function row(label, value) { return value === null || value === undefined || value === "" ? "" : `<dt>${esc(label)}</dt><dd>${esc(value)}</dd>`; }

function cardHtml(sel, state, lay) {
  if (sel.kind === "agent") {
    const a = state.agents.get(sel.id); if (!a) return null;
    const team = agentTeam(state, a); const c = state.candidates.get(a.candidate);
    const canPause = app.live && app.controller && a.status !== "paused";
    return `<h3>Subagent: ${esc(a.id)}</h3><dl>` +
      row("Problem it is working on", c?.strategy ?? `${teamName(team)} work for goal ${state.goalId ?? "(not set)"}`) +
      row("It is betting that", (c?.hypotheses ?? []).join("; ")) +
      row("Relies on", (c?.assumptions ?? []).join(", ")) +
      row("Part of", teamName(team)) +
      row("State", STATUS_WORDS[a.status] ?? a.status) +
      row("Paused because", a.status === "paused" ? a.pauseReason : null) +
      row("Current candidate", a.candidate ? `${a.candidate}${c ? ` (${c.status})` : ""}` : null) +
      row("Earlier candidates", a.history.length > 1 ? a.history.slice(0, -1).join(", ") : null) +
      row("New plan must respect", a.constraints.join("; ")) +
      row("Steps finished", a.steps) +
      row("Latest output", a.lastOutput) +
      row("Model", a.model ? `${a.provider} / ${a.model}` : null) + "</dl>" +
      (app.live ? `<button type="button" data-action="pause-agent" data-id="${esc(a.id)}"${canPause ? "" : " disabled"}>Pause this subagent</button>` : "");
  }
  if (sel.kind === "candidate") {
    const c = state.candidates.get(sel.id); if (!c) return null;
    const words = { proposed: "Proposed, not started", queued: "Queued, not started", pruned: "Stopped before it started",
      validated: "Passed its checks", failed: "Failed its checks", canceled: "Canceled" };
    const why = state.links.filter((l) => l.candidate === c.id).map((l) => `${l.discovery} ${RELATION_WORDS[l.relation] ?? l.relation} it`);
    return `<h3>Planned work: ${esc(c.id)}</h3><dl>` +
      row("Problem it would work on", c.strategy ?? `${teamName(c.team)} work for goal ${state.goalId ?? "(not set)"}`) +
      row("It is betting that", c.hypotheses.join("; ")) + row("Relies on", c.assumptions.join(", ")) +
      row("Part of", teamName(c.team)) + row("State", words[c.status] ?? c.status) +
      row("Findings that touch it", why.join("; ")) + row("Based on", c.parents.join(", ")) + "</dl>";
  }
  if (sel.kind === "team") {
    const t = lay.teams.find((x) => x.id === sel.id); if (!t) return null;
    const cands = [...state.candidates.values()].filter((c) => c.team === t.id);
    return `<h3>Team: ${esc(teamName(t.id))}</h3><dl>` +
      row("Subagents", t.members.length ? t.members.map((a) => a.id).join(", ") : "none yet") +
      row("Steps finished", t.steps) +
      row("Candidates", cands.map((c) => `${c.id} (${c.status})`).join(", ") || "none yet") + "</dl>";
  }
  if (sel.kind === "discovery") {
    const d = state.discoveries.get(sel.id); if (!d) return null;
    const affects = state.links.filter((l) => l.discovery === d.id)
      .map((l) => `${RELATION_WORDS[l.relation] ?? l.relation} ${l.candidate}`);
    const kind = d.kind === "negative" ? "Blocks other work" : d.kind === "positive" ? "Helps other work"
      : d.kind === "complementary" ? "Can be combined with other work" : d.kind;
    return `<h3>Finding</h3><dl>` + row("What was found", d.summary || d.id) + row("Kind", kind) +
      row("Checked", d.verified ? "Yes, verified" : `Not yet (${d.status})`) +
      row("Found by", d.by) + row("Evidence items", d.evidence || null) +
      row("Saved to memory", d.saved ? `Yes (${d.saved})` : "Not yet") +
      row("Effect", affects.length ? `This finding ${affects.join("; ")}` : "None recorded") +
      row("ID", d.id) + "</dl>";
  }
  if (sel.kind === "goal") {
    const recalls = state.recalls.map((r) => `${r.query}: ${r.ids.join(", ") || "nothing"} (${r.applicability}, ${Math.round(r.latency ?? 0)} ms)`);
    return `<h3>Goal</h3><dl>` + row("Run", state.runId) + row("Goal", state.goalId ? `${state.goalId}, version ${state.goalVersion ?? 1}` : null) +
      row("State", state.status) + row("Teams", state.teams.map(teamName).join(", ")) +
      row("Recalled from memory", recalls.length ? recalls.join(" | ") : "Nothing recalled yet") +
      row("Accepted candidate", state.accepted) + row("Summary", state.summary) +
      row("Entire checkpoints", state.checkpoints.map((c) => c.id).join(", ")) + "</dl>";
  }
  return null;
}

function drawCard(state, lay) {
  const card = $("card"); const sel = app.pinned ?? app.hover;
  const anchor = sel && anchorOf(sel, lay); const html = sel && anchor && cardHtml(sel, state, lay);
  if (!html) { card.hidden = true; return; }
  const box = cardBox(anchor);
  card.style.left = `${(box.x / W) * 100}%`; card.style.top = `${(box.y / H) * 100}%`;
  card.innerHTML = (app.pinned ? '<button type="button" class="close" data-action="close" aria-label="Close">×</button>' : "") + html;
  card.hidden = false;
}

function drawKey(lay) {
  const rows = ['<li>Goal <span class="dot" style="background:#18a62b"></span></li>'];
  for (const t of lay.teams) rows.push(`<li>${esc(teamName(t.id))} <span class="dot" style="background:${t.colour.dot}"></span></li>`);
  rows.push('<li><span>Subagent<span class="note">darker shape, grows with finished steps</span></span><span class="swatch" style="background:#0b4aa6"></span></li>');
  rows.push('<li><span>Planned, not started</span><span class="swatch" style="border:2px dashed #0b4aa6;background:none"></span></li>');
  rows.push('<li><span>Paused or stopped</span><span class="swatch" style="background:repeating-linear-gradient(45deg,#0b4aa6 0 4px,#90c0f6 4px 8px)"></span></li>');
  rows.push('<li><span>Finding that blocks<span class="note">line shows who it affects</span></span><span class="diamond" style="background:#111"></span></li>');
  rows.push('<li>Finding that helps <span class="diamond" style="background:#fff"></span></li>');
  $("key-rows").innerHTML = rows.join("");
}

function drawLog() {
  const items = app.events.map((e, i) =>
    `<li class="${i >= app.cursor ? "future" : ""}${KEY_EVENTS.has(e.type) ? " key-event" : ""}"><span class="seq">${esc(e.sequence)}</span><span>${esc(describe(e))}</span></li>`);
  const log = $("log"); log.innerHTML = items.join("");
  const current = log.children[app.cursor - 1];
  if (current) log.scrollTop = Math.max(0, current.offsetTop - log.offsetTop - log.clientHeight + current.offsetHeight + 8);
}

function drawChrome(state) {
  const banner = $("banner");
  if (app.synthetic) { banner.hidden = false; banner.textContent = "SYNTHETIC FIXTURE. This is made-up example data, not a real run."; }
  else banner.hidden = true;
  const n = app.events.length;
  $("scrub").max = n; $("scrub").value = app.cursor; $("scrub").disabled = n === 0;
  $("play").disabled = n === 0; $("latest").disabled = n === 0 || app.cursor === n;
  $("play").textContent = app.timer ? "Stop" : "Play";
  $("scrub-label").textContent = `${app.cursor} / ${n}`;
  $("empty").hidden = n > 0;
  $("pause-run").disabled = !(app.live && app.controller && state.status === "running");
  if (app.unknown.size) setStatus(`This run has event types the page does not know: ${[...app.unknown].join(", ")}`, true);
}

function render() {
  const state = shown(); const lay = layout(state);
  drawMap(state, lay); drawCard(state, lay); drawKey(lay); drawLog(); drawChrome(state);
}

// ---------- network ----------
function setStatus(text, error = false) { const el = $("status"); el.textContent = text; el.classList.toggle("error", error); }

async function getJson(path, options) {
  let res;
  try { res = await fetch(app.api + path, options); }
  catch { throw new Error(`Cannot reach the server at ${app.api}. Is it running?`); }
  if (!res.ok) {
    let detail = ""; try { detail = (await res.json()).detail ?? ""; } catch { /* no body */ }
    throw new Error(`${res.status} ${detail || res.statusText}`);
  }
  return res.json();
}

function closeStream() { if (app.source) { app.source.close(); app.source = null; } }

async function openRun(runId) {
  closeStream(); stopPlay();
  Object.assign(app, { runId, events: [], seen: new Set(), cursor: 0, following: true, pinned: null, hover: null, synthetic: false, live: false, unknown: new Set() });
  render(); setStatus(`Opening ${runId}…`);
  try {
    const health = await getJson("/health");
    app.controller = health.controller_attached === true;
    const graph = await getJson(`/runs/${encodeURIComponent(runId)}/graph`);
    app.synthetic = graph.synthetic === true || graph.snapshot?.synthetic === true;
    const url = new URL(location.href); url.searchParams.set("run", runId); url.searchParams.set("api", app.api); history.replaceState(null, "", url);
    if (Array.isArray(graph.events)) {            // fixture: the whole log arrives at once
      app.following = false; addEvents(graph.events); app.cursor = app.events.length; applyLink(); render();
      setStatus(`Showing ${runId}: ${app.events.length} events, all synthetic. Press Play to watch it step by step.`);
      return;
    }
    app.live = true;
    setStatus(`Live: ${runId}. Waiting for events…`);
    const source = new EventSource(`${app.api}/runs/${encodeURIComponent(runId)}/events?after_sequence=0`);
    app.source = source;
    source.onmessage = (msg) => {
      try { addEvents([JSON.parse(msg.data)]); } catch { return; }
      const state = reduce(app.events);
      setStatus(`Live: ${runId}. ${app.events.length} events, run is ${state.status}.` + (app.controller ? "" : " Controls are off: no controller attached."));
    };
    source.onerror = () => {
      if (app.source !== source) return;
      const ended = ["completed", "failed", "canceled"].includes(reduce(app.events).status);
      if (ended) { source.close(); setStatus(`${runId} has ended. ${app.events.length} events.`); }
      else setStatus(`Connection to ${runId} dropped. Retrying…`, true);
    };
  } catch (err) { setStatus(err.message, true); }
}

async function post(path, body) {
  return getJson(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

// ---------- controls ----------
function stopPlay() { if (app.timer) { clearInterval(app.timer); app.timer = null; } }

$("open-form").addEventListener("submit", (e) => {
  e.preventDefault(); app.api = $("api").value.trim().replace(/\/+$/, "");
  const id = $("run").value.trim(); if (id) openRun(id);
});

$("start-form").addEventListener("submit", async (e) => {
  e.preventDefault(); const out = $("start-status"); out.classList.remove("error");
  const objective = $("objective").value.trim();
  if (!objective) { out.textContent = "Write an objective first."; out.classList.add("error"); return; }
  app.api = $("api").value.trim().replace(/\/+$/, ""); out.textContent = "Starting…";
  try {
    const res = await post("/runs", { objective });
    out.textContent = `Started ${res.run_id}.`; $("run").value = res.run_id; openRun(res.run_id);
  } catch (err) {
    out.textContent = err.message.startsWith("503") ? "The server has no run controller attached, so it cannot start runs yet." : err.message;
    out.classList.add("error");
  }
});

$("pause-run").addEventListener("click", async () => {
  try { await post(`/runs/${encodeURIComponent(app.runId)}/pause`, { reason: "Paused from the goal map" }); setStatus("Pause requested for the run."); }
  catch (err) { setStatus(err.message, true); }
});

$("scrub").addEventListener("input", (e) => {
  stopPlay(); app.cursor = Number(e.target.value); app.following = app.live && app.cursor === app.events.length; render();
});
$("latest").addEventListener("click", () => { stopPlay(); app.cursor = app.events.length; app.following = app.live; render(); });
$("play").addEventListener("click", () => {
  if (app.timer) { stopPlay(); render(); return; }
  if (app.cursor >= app.events.length) app.cursor = 0;
  app.following = false;
  app.timer = setInterval(() => {
    if (app.cursor >= app.events.length) { stopPlay(); app.following = app.live; } else app.cursor += 1;
    render();
  }, 900);
  render();
});

const pick = (el) => { const t = el.closest?.("[data-kind]"); return t ? { kind: t.dataset.kind, id: t.dataset.id } : null; };
$("map").addEventListener("mousemove", (e) => {
  const sel = pick(e.target); const same = (a, b) => a?.kind === b?.kind && a?.id === b?.id;
  if (!same(sel, app.hover)) { app.hover = sel?.kind === "goal" ? null : sel; if (!app.pinned) render(); }
});
$("map").addEventListener("mouseleave", () => { if (app.hover) { app.hover = null; if (!app.pinned) render(); } });
$("map").addEventListener("click", (e) => { app.pinned = pick(e.target); render(); });
$("card").addEventListener("click", async (e) => {
  const action = e.target.dataset?.action;
  if (action === "close") { app.pinned = null; render(); }
  if (action === "pause-agent") {
    e.target.disabled = true;
    try { await post(`/agents/${encodeURIComponent(e.target.dataset.id)}/pause`, { reason: "Paused from the goal map" }); setStatus(`Pause requested for ${e.target.dataset.id}.`); }
    catch (err) { setStatus(err.message, true); }
  }
});

// ---------- start ----------
// Optional deep link: ?at=16&pick=agent:agent-performance opens that step with that card.
function applyLink() {
  const at = Number(params.get("at")); const pick = params.get("pick");
  if (at > 0) app.cursor = Math.min(at, app.events.length);
  if (pick && pick.includes(":")) { const i = pick.indexOf(":"); app.pinned = { kind: pick.slice(0, i), id: pick.slice(i + 1) }; }
}
const params = new URLSearchParams(location.search);
$("api").value = params.get("api") ?? "http://127.0.0.1:8000";
$("run").value = params.get("run") ?? "fixture";
app.api = $("api").value;
render();
openRun($("run").value);
