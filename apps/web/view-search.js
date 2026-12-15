// View "Search": the run as a search, in two layers.
// Top: the knowledge band. Findings appear there, above the lane of the work that found them,
// or out of the memory rail when they were recalled from an earlier run.
// Below: one lane per team. Each strategy is a node; edges show ancestry (solid grey) and
// causal propagation from a finding (coloured, dashed). Stopped work collapses to a ghost.
import { look, neverStarted, workLabel, stateWord, linksByPair, teamName } from "./model.js";
import { esc, teamColour, keyed, html } from "./ui.js";

const SVG = "http://www.w3.org/2000/svg";
const MEM_W = 230, GOAL_H = 48, BAND_Y = 64, BAND_H = 118, HEAD_H = 40, NODE_H = 104, GHOST_H = 34, GAP = 14, PAD = 16;
const EDGE = {
  pruned: { c: "#c42b1c", w: "pruned before start" }, direct_impact: { c: "#c42b1c", w: "assumption refuted" },
  downstream_impact: { c: "#c98200", w: "reassess: depends on hit work" }, replanned: { c: "#6a35c2", w: "constraint given to the replan" },
  knowledge_transferred: { c: "#6a35c2", w: "finding delivered at start" },
};

const setHtml = (el, markup) => { if (el.__h !== markup) { el.innerHTML = markup; el.__h = markup; } };
const svgEl = (tag, cls) => { const n = document.createElementNS(SVG, tag); if (cls) n.setAttribute("class", cls); return n; };
const curve = (x1, y1, x2, y2) => { const m = (y2 - y1) * 0.5; return `M${x1},${y1} C${x1},${y1 + m} ${x2},${y2 - m} ${x2},${y2}`; };
// Down from the finding, along the gutter above the lanes, then straight down into the node.
function ortho(x1, y1, x2, y2, yb) {
  const r = Math.min(10, Math.abs(x2 - x1) / 2);
  if (r < 1) return `M${x1},${y1} V${y2}`;
  const s = x2 > x1 ? 1 : -1;
  return `M${x1},${y1} V${yb - r} Q${x1},${yb} ${x1 + s * r},${yb} H${x2 - s * r} Q${x2},${yb} ${x2},${yb + r} V${y2}`;
}
const side = (x1, y1, x2, y2) => { const m = Math.abs(x2 - x1) * 0.5; return `M${x1},${y1} C${x1 + m},${y1} ${x2 - m},${y2} ${x2},${y2}`; };

// Parents first, each followed by its replans, so a child sits under the node it replaced.
function laneOrder(items) {
  const ids = new Set(items.map((c) => c.id));
  const kids = new Map();
  const roots = [];
  for (const c of items) {
    const p = c.parents.find((x) => ids.has(x));
    if (p) { if (!kids.has(p)) kids.set(p, []); kids.get(p).push(c); } else roots.push(c);
  }
  const out = [];
  const walk = (c) => { out.push(c); (kids.get(c.id) ?? []).sort((a, b) => a.order - b.order).forEach(walk); };
  roots.sort((a, b) => a.order - b.order).forEach(walk);
  return out;
}

export function createSearchView() {
  let root, headsEl, lanesEl, edgesEl, nodesEl, diasEl, memEl, goalEl, pulseEl, ro, last = null, width = 0;

  function mount(container) {
    root = html(`<div class="search">
      <div class="s-lanes"></div>
      <svg class="s-edges"></svg>
      <div class="s-heads"></div>
      <div class="s-goal" data-kind="goal" data-id="goal"></div>
      <div class="s-band"><span class="s-band-label">Knowledge</span></div>
      <div class="s-mem"><h4>Memory <small>Cognee</small></h4><div class="s-mem-stats"></div><div class="s-mem-rows"></div></div>
      <div class="s-dias"></div>
      <div class="s-nodes"></div>
      <div class="s-pulses"></div>
    </div>`);
    container.appendChild(root);
    lanesEl = root.querySelector(".s-lanes"); headsEl = root.querySelector(".s-heads"); edgesEl = root.querySelector(".s-edges");
    nodesEl = root.querySelector(".s-nodes"); diasEl = root.querySelector(".s-dias");
    memEl = root.querySelector(".s-mem"); goalEl = root.querySelector(".s-goal"); pulseEl = root.querySelector(".s-pulses");
    ro = new ResizeObserver(() => { if (last && Math.abs(root.clientWidth - width) > 2) update(last.state, last.ctx, true); });
    ro.observe(root);
  }
  function unmount() { ro?.disconnect(); root?.remove(); }

  function pulse(path, colour) {
    const dot = document.createElement("i");
    dot.className = "s-pulse"; dot.style.offsetPath = `path("${path}")`; dot.style.background = colour;
    pulseEl.appendChild(dot);
    setTimeout(() => dot.remove(), 1300);
  }

  function update(state, ctx, quiet = false) {
    last = { state, ctx };
    width = root.clientWidth;
    const W = Math.max(720, width);
    const teams = state.teams.length ? state.teams : ["—"];
    const lanesW = W - MEM_W - PAD * 3;
    const laneW = lanesW / teams.length;
    const nodeW = Math.min(laneW - 24, 250);
    const laneX = (i) => PAD + i * laneW;
    const memX = W - MEM_W - PAD;
    const top = BAND_Y + BAND_H + 18;

    // ---- place nodes ----
    const pos = new Map();
    let bottom = top + HEAD_H + 80;
    const hasChild = new Set([...state.candidates.values()].flatMap((c) => c.parents));
    const ghostOf = (c) => neverStarted(c) || ((c.paused || c.status === "paused") && hasChild.has(c.id));
    const perTeam = teams.map((t) => [...state.candidates.values()].filter((c) => c.team === t).length);
    const dense = Math.max(0, ...perTeam) > 10;
    root.classList.toggle("dense", dense);
    const CS = 20, CG = 5;
    teams.forEach((t, i) => {
      let y = top + HEAD_H + 8;
      const lane = laneOrder([...state.candidates.values()].filter((c) => c.team === t));
      if (dense) {
        // One small tile per agent, packed in a grid: live work first, then finished, then stopped.
        const rank = (c) => (ghostOf(c) ? 3 : look(state, c) === "working" ? 0 : look(state, c) === "planned" ? 1 : 2);
        const cols = Math.max(4, Math.floor((laneW - 24) / (CS + CG)));
        const x0 = laneX(i) + (laneW - cols * (CS + CG) + CG) / 2;
        [...lane].sort((a, b) => a.order - b.order).forEach((c, k) => {
          pos.set(c.id, { x: x0 + (k % cols) * (CS + CG), y: y + Math.floor(k / cols) * (CS + CG), w: CS, h: CS, ghost: ghostOf(c), lane: i, rank: rank(c) });
        });
        bottom = Math.max(bottom, y + Math.ceil(lane.length / cols) * (CS + CG) + 16);
        return;
      }
      for (const c of lane) {
        const ghost = ghostOf(c);
        const h = ghost ? GHOST_H : NODE_H;
        pos.set(c.id, { x: laneX(i) + (laneW - nodeW) / 2, y, w: nodeW, h, ghost, lane: i });
        y += h + GAP;
      }
      bottom = Math.max(bottom, y + 10);
    });
    // Fused or team-less work goes in the first lane's foot so it is still drawn.
    for (const c of state.candidates.values()) {
      if (pos.has(c.id)) continue;
      pos.set(c.id, { x: laneX(0) + (laneW - nodeW) / 2, y: bottom, w: nodeW, h: NODE_H, ghost: false, lane: 0 });
      bottom += NODE_H + GAP;
    }

    // ---- place findings in the band ----
    const dpos = new Map();
    const perLane = new Map();
    const ds = [...state.discoveries.values()].sort((a, b) => a.order - b.order);
    const memRows = ds.filter((d) => d.saved || d.recalled > 0);
    for (const d of ds) {
      const fromMem = !d.learned || !d.finder || !pos.has(d.finder);
      const lane = fromMem ? -1 : pos.get(d.finder).lane;
      const n = perLane.get(lane) ?? 0; perLane.set(lane, n + 1);
      const cx = fromMem ? memX - 330 - n * 300 : laneX(lane) + laneW / 2 + n * 60;
      dpos.set(d.id, { x: cx, y: BAND_Y + 40, fromMem });
    }
    const memRowY = (i) => BAND_Y + 76 + i * 64;
    const H = Math.max(bottom + PAD, BAND_Y + 90 + memRows.length * 64 + 40);
    root.style.height = `${H}px`;
    edgesEl.setAttribute("viewBox", `0 0 ${W} ${H}`); edgesEl.setAttribute("width", W); edgesEl.setAttribute("height", H);

    // ---- goal ----
    const acc = state.accepted && state.candidates.get(state.accepted);
    goalEl.style.cssText = `left:${PAD}px;top:${PAD - 4}px;width:${lanesW}px;height:${GOAL_H - 8}px`;
    goalEl.classList.toggle("won", Boolean(acc));
    setHtml(goalEl, `<b>Goal</b><span>${esc(state.objective ?? state.goalId ?? "waiting for the run to start")}${state.goalVersion ? ` · v${state.goalVersion}` : ""}</span>` +
      `<span class="s-goal-state">${acc ? `Accepted <b>${esc(workLabel(acc))}</b>` : esc(state.status)}</span>`);
    const band = root.querySelector(".s-band");
    band.style.cssText = `left:${PAD}px;top:${BAND_Y}px;width:${lanesW}px;height:${BAND_H - 20}px`;

    // ---- lanes ----
    keyed(lanesEl, teams, (t) => t, () => html(`<div class="s-lane" data-kind="team"></div>`), (el, t) => {
      const i = teams.indexOf(t); const col = teamColour(state, t);
      const items = [...state.candidates.values()].filter((c) => c.team === t);
      el.dataset.id = t;
      el.style.cssText = `left:${laneX(i) + 4}px;top:${top}px;width:${laneW - 8}px;height:${H - top - PAD}px;--team:${col.fill};--team-dark:${col.dark}`;
      el.classList.toggle("dim", Boolean(ctx.focus && !items.some((c) => ctx.focus.has(c.id))));
    });
    keyed(headsEl, teams, (t) => t, () => html(`<h3 class="s-head"></h3>`), (el, t) => {
      const i = teams.indexOf(t); const col = teamColour(state, t);
      const items = [...state.candidates.values()].filter((c) => c.team === t);
      const running = items.filter((c) => look(state, c) === "working").length;
      const doneN = items.filter((c) => look(state, c) === "done").length;
      const prunedN = items.filter((c) => neverStarted(c)).length;
      if (dense) {
        setHtml(el, `<span class="dot"></span>${esc(teamName(t))}<small><b>${running}</b> running · ${doneN} done${prunedN ? ` · <span class="pr">${prunedN} pruned</span>` : ""}</small>`);
        el.style.cssText = `left:${laneX(i) + 4}px;top:${top + 4}px;width:${laneW - 8}px;--team:${col.fill};--team-dark:${col.dark}`;
        return;
      }
      el.style.cssText = `left:${laneX(i) + 4}px;top:${top + 4}px;width:${laneW - 8}px;--team:${col.fill};--team-dark:${col.dark}`;
      setHtml(el, `<span class="dot"></span>${esc(teamName(t))}` +
        `<small>${items.length ? `${items.length} strateg${items.length === 1 ? "y" : "ies"}` : ""}${running ? ` · <b>${running} running</b>` : ""}</small>`);
    });

    // ---- nodes ----
    const fresh = [];
    const refuted = new Set([...state.discoveries.values()].filter((d) => d.verified && d.key && d.kind === "negative").map((d) => d.key));
    const items = [...state.candidates.values()].sort((a, b) => a.order - b.order);
    keyed(nodesEl, items, (c) => c.id,
      (c) => { const n = html(`<div class="sn" data-kind="work"></div>`); fresh.push(n); return n; },
      (el, c) => {
        const p = pos.get(c.id); const l = look(state, c); const col = teamColour(state, c.team);
        const a = c.agent && state.agents.get(c.agent);
        const failed = c.status === "failed";
        const cls = `sn ${l}${p.ghost ? " ghost" : ""}${failed ? " failed" : ""}${c.status === "evaluating" ? " checking" : ""}` +
          `${state.accepted === c.id ? " accepted" : ""}${ctx.focus && !ctx.focus.has(c.id) ? " dim" : ""}`;
        const prev = el.dataset.look;
        const sig = `${l}|${p.ghost}|${failed}`;
        el.className = cls;
        if (prev && prev !== sig) { el.classList.add(p.ghost ? "dying" : "bump"); setTimeout(() => el.classList.remove("dying", "bump"), 700); }
        el.dataset.look = sig; el.dataset.id = c.id;
        el.style.cssText = `left:${p.x}px;top:${p.y}px;width:${p.w}px;height:${p.h}px;--team:${col.fill};--team-dark:${col.dark}`;
        const glyph = state.accepted === c.id ? "★" : l === "done" ? "✓" : failed ? "✕" : neverStarted(c) ? "⊘" : l === "stopped" ? "❚❚" : "";
        const keys = c.assumptions.map((k) => `<code class="${refuted.has(k) ? "bad" : ""}">${esc(k)}</code>`).join("") ||
          (c.hypotheses.length ? `<span class="hyp">${esc(c.hypotheses[0])}</span>` : `<span class="hyp">no registered assumption</span>`);
        const who = a?.model ? `${esc(a.model.replace(/^claude-/, "").replace(/-\d.*$/, ""))}${c.outputs ? ` · ${c.outputs} step${c.outputs > 1 ? "s" : ""}` : ""}` : "";
        if (dense) { setHtml(el, glyph && l === "done" ? "" : ""); return; }
        setHtml(el, p.ghost
          ? `<div class="sn-top"><b>${esc(workLabel(c))}</b><span class="sn-state">${esc(neverStarted(c) ? "never ran" : "replaced")}</span><span class="g">${glyph}</span></div>`
          : `<div class="sn-top"><b>${esc(workLabel(c))}</b><span class="g">${glyph}</span></div>` +
            `<div class="sn-keys">${keys}</div>` +
            `<div class="sn-foot"><span class="sn-state">${esc(stateWord(state, c))}</span><span class="sn-who">${who}</span></div>` +
            `<div class="sn-out">${esc(c.lastOutput ?? "")}</div><i class="sn-bar"></i>`);
      });

    // ---- findings ----
    keyed(diasEl, ds, (d) => d.id,
      (d) => { const n = html(`<div class="sd" data-kind="finding"><i class="sd-gem"></i><div class="sd-txt"></div></div>`); fresh.push(n); return n; },
      (el, d) => {
        const p = dpos.get(d.id);
        el.dataset.id = d.id;
        el.className = `sd${d.verified ? " verified" : ""}${d.kind === "positive" ? " helps" : ""}${p.fromMem ? " recalled" : ""}` +
          `${ctx.dimFindings && !ctx.dimFindings.has(d.id) ? " dim" : ""}`;
        el.style.cssText = `transform:translate(${p.x}px,${p.y}px)`;
        const head = d.key ? `<code>${esc(d.key)}</code> <b>is false</b>` : esc(d.summary || "finding");
        const tags = [d.verified ? "verified" : "checking…", d.saved ? "in memory" : null, p.fromMem ? "recalled" : null].filter(Boolean);
        setHtml(el.querySelector(".sd-txt"), `${head}<small>${tags.map(esc).join(" · ")}</small>`);
      });

    // ---- memory rail ----
    memEl.style.cssText = `left:${memX}px;top:${BAND_Y - 50}px;width:${MEM_W}px;min-height:${BAND_H + 50}px`;
    const hits = state.recalls.filter((r) => r.ids.length).length;
    memEl.querySelector(".s-mem-stats").innerHTML = `<span><b>${state.recalls.length}</b> lookups</span><span><b>${hits}</b> hits</span>`;
    keyed(memEl.querySelector(".s-mem-rows"), memRows, (d) => d.id,
      (d) => { const n = html(`<div class="sm" data-kind="finding"></div>`); fresh.push(n); return n; },
      (el, d) => {
        el.dataset.id = d.id;
        const prev = Number(el.dataset.r ?? d.recalled);
        if (d.recalled > prev) { el.classList.remove("glow"); void el.offsetWidth; el.classList.add("glow"); }
        el.dataset.r = d.recalled;
        setHtml(el, `<code>${esc(d.key ?? d.id)}</code><small>${d.saved ? "persisted" : "from an earlier run"}${d.recalled ? ` · recalled ${d.recalled}×` : ""}</small>`);
      });

    // ---- edges ----
    const edges = [];
    const top_ = (id) => { const p = pos.get(id); return [p.x + p.w / 2, p.y]; };
    const bot = (id) => { const p = pos.get(id); return [p.x + p.w / 2, p.y + p.h]; };
    if (!dense) for (const c of items) for (const par of c.parents) {
      if (!pos.has(par)) continue;
      const [x1, y1] = bot(par); const [x2, y2] = top_(c.id);
      edges.push({ k: `a|${par}|${c.id}`, d: curve(x1, y1, x2, y2), cls: "e-anc", col: "#555" });
    }
    for (const d of ds) {
      const p = dpos.get(d.id);
      if (!p.fromMem && pos.has(d.finder)) {
        const [x1, y1] = top_(d.finder);
        edges.push({ k: `f|${d.id}`, d: curve(x1, y1, p.x, p.y + 14), cls: "e-found", col: "#111" });
      }
      const i = memRows.indexOf(d);
      if (i >= 0) {
        const ry = memRowY(i) + 20;
        edges.push({ k: `m|${d.id}`, d: p.fromMem ? side(memX + 2, ry, p.x + 14, p.y) : side(p.x + 14, p.y, memX + 2, ry), cls: p.fromMem ? "e-recall" : "e-persist", col: "#6a35c2" });
      }
    }
    for (const l of linksByPair(state)) {
      const d = state.discoveries.get(l.discovery); const p = dpos.get(l.discovery);
      if (!d || !p || !pos.has(l.candidate) || d.finder === l.candidate) continue;
      const [x2, y2] = top_(l.candidate); const e = EDGE[l.relation] ?? EDGE.direct_impact;
      const lane = pos.get(l.candidate).lane; const slot = (lane * 3 + (l.relation === "downstream_impact" ? 1 : 0)) % 4;
      const xs = x2 + (l.relation === "downstream_impact" ? 18 : l.relation === "replanned" || l.relation === "knowledge_transferred" ? -18 : 0);
      edges.push({ k: `c|${l.discovery}|${l.candidate}`, d: ortho(p.x, p.y + 16, dense ? x2 : xs, y2, top - 15 + slot * 4), cls: `e-causal r-${l.relation}`, col: e.c,
        dim: ctx.focus && !ctx.focus.has(l.candidate) });
    }
    const newEdges = [];
    keyed(edgesEl, edges, (e) => e.k,
      (e) => { const n = svgEl("path"); newEdges.push([n, e]); return n; },
      (el, e) => {
        el.setAttribute("d", e.d); el.setAttribute("class", `${e.cls}${e.dim ? " dim" : ""}`); el.style.stroke = e.col;
      });

    // Entrances: animate only a handful of new things at once, so jumping to the end does not explode.
    const animate = !quiet && fresh.length + newEdges.length <= (dense ? 140 : 9);
    for (const n of fresh) if (animate) { n.classList.add("enter"); setTimeout(() => n.classList.remove("enter"), 800); }
    for (const [n, e] of newEdges) {
      if (!animate) continue;
      n.setAttribute("pathLength", "1"); n.classList.add("draw");
      setTimeout(() => { n.classList.remove("draw"); n.removeAttribute("pathLength"); }, 800);
      if ((e.cls.startsWith("e-causal") && (!dense || Math.random() < 0.25)) || e.cls === "e-persist" || e.cls === "e-recall") pulse(e.d, e.col);
    }
  }

  return { mount, unmount, update, anchorOf: () => null, setLead: () => {} };
}
