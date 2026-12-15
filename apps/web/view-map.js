// View "Map": the run as a space. The goal is a green field; each team owns a slice of it.
// A slice fills from the centre out as that team's work validates, until together they fill the goal.
// Each piece of work is a dot in its team's slice, sized by how far it got: settled work inside,
// running agents on the frontier, proposals in the open ground beyond.
// Work stopped by a verified finding pops out of the space. Almost no text: hover for detail.
import { look, neverStarted, progress, teamName, suggestions } from "./model.js";
import { teamColour, colourFor } from "./ui.js";

const NS = "http://www.w3.org/2000/svg";
const W = 1000, H = 660, CX = 500, CY = 340, RMAX = 300;
const MEM = [64, 604];
const REL = { pruned: "#c42b1c", direct_impact: "#c42b1c", downstream_impact: "#c98200", replanned: "#6a35c2", knowledge_transferred: "#6a35c2" };

function el(tag, attrs = {}, parent) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}
function hash(s) { let h = 2166136261; for (const ch of String(s)) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619); } return (h >>> 0) / 4294967295; }

// Smooth closed blob with a fixed number of points, so CSS can morph one into the next.
function blobPoints(cx, cy, r, seed, wobble) {
  const N = 14, pts = [];
  for (let i = 0; i < N; i++) {
    const a = (i / N) * Math.PI * 2;
    const k = 1 + wobble * Math.sin(a * 3 + seed * 6.28) + wobble * 0.6 * Math.cos(a * 2 + seed * 12.5);
    pts.push([cx + Math.cos(a) * r * k, cy + Math.sin(a) * r * k]);
  }
  return pts;
}
function blob(cx, cy, r, seed, wobble = 0.06) {
  const N = 14, pts = blobPoints(cx, cy, r, seed, wobble);
  let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < N; i++) {
    const p0 = pts[(i - 1 + N) % N], p1 = pts[i], p2 = pts[(i + 1) % N], p3 = pts[(i + 2) % N];
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C${c1[0].toFixed(1)},${c1[1].toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
  }
  return `${d} Z`;
}
// The goal's outline, as a radius multiplier at angle a. Same shape blob() draws for the goal.
const GOAL_SEED = 0.37, GOAL_WOBBLE = 0.045;
const goalEdge = (a) => 1 + GOAL_WOBBLE * Math.sin(a * 3 + GOAL_SEED * 6.28) + GOAL_WOBBLE * 0.6 * Math.cos(a * 2 + GOAL_SEED * 12.5);
// A team's slice of the goal: from the centre out to r (scaled by the goal's outline), between a0 and a1.
// Slices share edges, so together they tile the goal with no gaps and no overlaps.
function wedge(a0, a1, r) {
  const span = a1 - a0;
  if (r < 0.5 || span < 1e-3) return `M${CX},${CY}Z`;
  const full = span > Math.PI * 2 - 1e-3;
  const steps = Math.max(2, Math.ceil(span / 0.04));
  let d = full ? "" : `M${CX},${CY}`;
  for (let j = 0; j <= (full ? steps - 1 : steps); j++) {
    const a = a0 + (j / steps) * span, rr = r * goalEdge(a);
    d += `${d ? "L" : "M"}${(CX + Math.cos(a) * rr).toFixed(1)},${(CY + Math.sin(a) * rr).toFixed(1)}`;
  }
  return `${d}Z`;
}
const reducedMotion = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

export function createMapView() {
  let clip, edgeEl, dotsG, svg, zoom, goal, regions, links, nodes, finds, memG, lead, defs, labels, sugG, promptG;
  const sugEls = new Map();
  const nodeEls = new Map(), findEls = new Map(), linkEls = new Map(), labelEls = new Map();
  // Territories are tweened in polar terms (angles and radii), not by morphing path strings, so
  // neighbouring slices keep sharing an edge while they move and nothing restarts on each render.
  const terr = new Map();
  let raf = 0, lastT = 0;
  function drawTerr(tr) {
    const { a0, a1, r, rp } = tr.cur;
    tr.solid.setAttribute("d", wedge(a0, a1, r));
    tr.partial.setAttribute("d", wedge(a0, a1, Math.max(r, rp)));
  }
  function tick(t) {
    const dt = lastT ? Math.min(0.1, (t - lastT) / 1000) : 1 / 60;
    lastT = t;
    const k = 1 - Math.exp(-dt / 0.24);
    let moving = false;
    for (const tr of terr.values()) {
      for (const key of ["a0", "a1", "r", "rp"]) {
        const diff = tr.tgt[key] - tr.cur[key];
        if (Math.abs(diff) < (key[0] === "a" ? 1e-4 : 0.05)) tr.cur[key] = tr.tgt[key];
        else { tr.cur[key] += diff * k; moving = true; }
      }
      drawTerr(tr);
    }
    raf = moving ? requestAnimationFrame(tick) : 0;
    if (!moving) lastT = 0;
  }
  function animateTerr() {
    if (reducedMotion() || typeof requestAnimationFrame !== "function") {
      for (const tr of terr.values()) { tr.cur = { ...tr.tgt }; drawTerr(tr); }
      return;
    }
    if (!raf) raf = requestAnimationFrame(tick);
  }
  let anchors = new Map(), leadTarget = null, scaleNow = 1, lastCount = 0;
  let vb = { x: 0, y: 0, w: W, h: H }, wrap, dragged = false;
  // Findings are listed in the HTML panel at the top right; their lines start at the panel rows.
  let panelAnchors = new Map(), lastArgs = null, redrawQueued = false, geo = { G: 0, prompts: 0, teams: [], s: 0 };
  const redraw = () => { if (redrawQueued || !lastArgs) return; redrawQueued = true; requestAnimationFrame(() => { redrawQueued = false; if (lastArgs) update(...lastArgs); }); };
  const setVB = () => { svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`); drawLead(); if (panelAnchors.size) redraw(); };
  function zoomAt(f, ux, uy) {
    const nw = Math.max(W / 8, Math.min(W * 2.5, vb.w * f)), k = nw / vb.w;
    vb = { x: ux - (ux - vb.x) * k, y: uy - (uy - vb.y) * k, w: nw, h: vb.h * k }; setVB();
  }
  const toUser = (e) => { const r = svg.getBoundingClientRect(); return [vb.x + ((e.clientX - r.left) / r.width) * vb.w, vb.y + ((e.clientY - r.top) / r.height) * vb.h]; };
  function fit() { vb = { x: 0, y: 0, w: W, h: H }; svg.classList.add("easing"); setVB(); setTimeout(() => svg.classList.remove("easing"), 400); }

  function mount(container) {
    svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "space" });
    defs = el("defs", {}, svg);
    for (let i = 0; i < 7; i++) {
      const c = colourFor(i);
      const p = el("pattern", { id: `sp-stripe${i}`, width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
      el("rect", { width: 6, height: 6, fill: "#fff" }, p);
      el("line", { x1: 0, y1: 0, x2: 0, y2: 6, stroke: c.dark, "stroke-width": 3.5 }, p);
    }
    goal = el("path", { class: "sp-goal", "data-kind": "goal", "data-id": "goal" }, svg);
    dotsG = el("g", { class: "sp-dots" }, svg);
    sugG = el("g", { class: "sp-sugs" }, svg);
    zoom = el("g", { class: "sp-zoom" }, svg);
    const cp = el("clipPath", { id: "sp-goal-clip" }, defs);
    clip = el("path", {}, cp);
    regions = el("g", { "clip-path": "url(#sp-goal-clip)" }, zoom);
    // The goal's outline again, above the territories, so it still reads once they fill it.
    edgeEl = el("path", { class: "sp-edge" }, zoom);
    links = el("g", { class: "sp-links" }, zoom);
    nodes = el("g", {}, zoom); labels = el("g", { class: "sp-labels" }, zoom); finds = el("g", {}, zoom);
    memG = el("g", { class: "sp-mem", transform: `translate(${MEM[0]},${MEM[1]})` }, svg);
    el("ellipse", { cx: 0, cy: -12, rx: 22, ry: 7 }, memG);
    el("path", { d: "M-22,-12 V12 A22,7 0 0 0 22,12 V-12" }, memG);
    el("path", { class: "band", d: "M-22,0 A22,7 0 0 0 22,0" }, memG);
    const t = el("text", { x: 32, y: 4 }, memG); t.textContent = "memory";
    promptG = el("g", { class: "sp-prompt" }, svg);
    lead = el("line", { class: "sp-lead" }, svg);
    wrap = document.createElement("div"); wrap.className = "space-wrap";
    wrap.appendChild(svg);
    const tools = document.createElement("div"); tools.className = "space-tools";
    tools.innerHTML = '<button type="button" data-z="in" aria-label="Zoom in">+</button><button type="button" data-z="out" aria-label="Zoom out">−</button><button type="button" data-z="fit">Fit</button>';
    tools.addEventListener("click", (e) => {
      const z = e.target.dataset.z; if (!z) return; e.stopPropagation();
      if (z === "fit") fit(); else zoomAt(z === "in" ? 0.75 : 1.33, vb.x + vb.w / 2, vb.y + vb.h / 2);
    });
    wrap.appendChild(tools);
    container.appendChild(wrap);
    svg.addEventListener("wheel", (e) => { e.preventDefault(); const [ux, uy] = toUser(e); zoomAt(Math.exp(e.deltaY * 0.0015), ux, uy); }, { passive: false });
    let start = null;
    svg.addEventListener("pointerdown", (e) => { start = { x: e.clientX, y: e.clientY, vb: { ...vb } }; dragged = false; });
    window.addEventListener("pointermove", (e) => {
      if (!start) return;
      const dx = e.clientX - start.x, dy = e.clientY - start.y;
      if (!dragged && Math.hypot(dx, dy) < 4) return;
      dragged = true; svg.classList.add("grabbing");
      const r = svg.getBoundingClientRect();
      vb = { ...start.vb, x: start.vb.x - (dx / r.width) * start.vb.w, y: start.vb.y - (dy / r.height) * start.vb.h }; setVB();
    });
    window.addEventListener("pointerup", () => { start = null; svg.classList.remove("grabbing"); });
    // A drag is not a click: keep it from pinning whatever is under the pointer.
    svg.addEventListener("click", (e) => { if (dragged) { e.stopPropagation(); dragged = false; } }, true);
    svg.addEventListener("dblclick", (e) => { e.preventDefault(); fit(); });
  }
  function unmount() { if (raf) cancelAnimationFrame(raf); raf = 0; wrap?.remove(); }

  function update(state, ctx) {
    lastArgs = [state, ctx];
    const teams = state.teams;
    const all = [...state.candidates.values()];
    const total = all.length;
    const s = total > 60 ? 6.5 : total > 20 ? 10 : 15;
    const hasChild = new Set(all.flatMap((c) => c.parents));
    const gone = (c) => neverStarted(c) || ((c.paused || c.status === "paused") && hasChild.has(c.id));

    // ---- the goal and its territories. The green is the goal: its size is set by the scope, and
    // only a prompt that widens the goal makes it bigger. Each team owns a slice of it, sized by the
    // work it still has in play (stopped work no longer counts). A slice fills from the centre out
    // with validated work; in-progress work is a translucent margin past that. Until a candidate is
    // accepted a thin rim of the goal stays open; acceptance closes it. ----
    const G = 250 * Math.pow(1.18, state.prompts.length);
    const won = Boolean(state.accepted);
    const info = teams.map((t) => {
      const mine = all.filter((c) => c.team === t);
      const kept = mine.filter((c) => !gone(c));
      const by = { done: 0, working: 0, planned: 0, stopped: 0 };
      let partial = 0;
      for (const c of kept) { const l = look(state, c); by[l] += 1; if (l === "working") partial += progress(state, c); }
      const inPlay = by.done + by.working + by.planned;
      // A team whose remaining work was all stopped keeps a sliver, so its stopped work stays visible.
      const weight = inPlay || (by.stopped ? 0.5 : 0);
      return { t, mine, kept, ...by, inPlay, partial, weight };
    });
    const wsum = info.reduce((x, i) => x + i.weight, 0);
    const cap = won ? 1.03 : 0.95;
    let edge = -Math.PI / 2;
    for (const i of info) {
      i.span = wsum ? (2 * Math.PI * i.weight) / wsum : 0;
      i.a0 = edge; i.a1 = edge + i.span; i.a = edge + i.span / 2; edge = i.a1;
      const f = i.inPlay ? i.done / i.inPlay : 0;
      const fp = i.inPlay ? Math.min(1, (i.done + i.partial) / i.inPlay) : 0;
      i.r = G * Math.sqrt(f) * cap; i.rp = G * Math.sqrt(fp) * cap;
    }
    const doneAll = info.reduce((x, i) => x + i.done, 0);
    const liveTotal = info.reduce((x, i) => x + i.inPlay, 0);
    geo = { G, prompts: state.prompts.length, s, finished: won, doneAll, liveTotal,
      teams: info.map((i) => ({ id: i.t, done: i.done, working: i.working, waiting: i.planned, r: i.r, share: wsum ? i.weight / wsum : 0 })) };
    const R = G + 64;
    const z = Math.min(1, RMAX / R);
    scaleNow = z;
    zoom.style.transform = `translate(${CX}px,${CY}px) scale(${z}) translate(${-CX}px,${-CY}px)`;
    const goalPath = blob(CX, CY, G, GOAL_SEED, GOAL_WOBBLE);
    goal.style.d = `path("${goalPath}")`;
    goal.style.transform = zoom.style.transform;
    clip.style.d = `path("${goalPath}")`;
    edgeEl.style.d = `path("${goalPath}")`;
    goal.classList.toggle("won", won); edgeEl.classList.toggle("won", won);
    const gp = blobPoints(CX, CY, G, GOAL_SEED, GOAL_WOBBLE).map(([x, y]) => [CX + (x - CX) * z, CY + (y - CY) * z]);
    [...dotsG.children].forEach((c, i) => { const [x, y] = gp[i * 2]; c.style.transform = `translate(${x}px,${y}px)`; c.style.opacity = total ? 1 : 0; });
    drawSuggestions(state, G * z);
    drawPrompt(state);

    // ---- territories and team names ----
    const seen = new Set();
    info.forEach((i, idx) => {
      seen.add(i.t);
      i.idx = idx;
      const col = teamColour(state, i.t);
      let tr = terr.get(i.t);
      if (!tr) {
        const partialEl = el("path", { class: "sp-partial", fill: col.fill }, regions);
        regions.insertBefore(partialEl, regions.firstChild);
        const solid = el("path", { class: "sp-region", "data-kind": "team", "data-id": i.t, fill: col.fill }, regions);
        // A new slice opens from the edge its neighbour has now, so the two stay joined as they move.
        const prev = idx ? terr.get(info[idx - 1].t) : null;
        const start = prev ? prev.cur.a1 : -Math.PI / 2;
        tr = { solid, partial: partialEl, cur: { a0: start, a1: start, r: 0, rp: 0 } };
        terr.set(i.t, tr);
      }
      tr.tgt = { a0: i.a0, a1: i.a1, r: i.r, rp: Math.max(i.r, i.rp) };
      const dim = Boolean(ctx.focus && !i.mine.some((c) => ctx.focus.has(c.id)));
      tr.solid.classList.toggle("dim", dim); tr.partial.classList.toggle("dim", dim);
      let lb = labelEls.get(i.t);
      if (!lb) { lb = el("text", { class: "sp-team" }, labels); labelEls.set(i.t, lb); }
      lb.textContent = teamName(i.t);
      // Names sit inside the goal near its edge, on the middle of their slice, where it is widest.
      const lr = G * goalEdge(i.a) * 0.88;
      lb.style.transform = `translate(${(CX + Math.cos(i.a) * lr).toFixed(1)}px,${(CY + Math.sin(i.a) * lr + 4).toFixed(1)}px)`;
      lb.style.opacity = i.weight ? 1 : 0;
      lb.style.fill = col.dark;
    });
    for (const [k, tr] of terr) if (!seen.has(k)) { tr.solid.remove(); tr.partial.remove(); terr.delete(k); labelEls.get(k)?.remove(); labelEls.delete(k); }
    animateTerr();

    // ---- agents and proposed work ----
    // Each piece of work keeps the same angle in its slice for its whole life; its distance from the
    // centre follows its state: settled work inside, running agents on the frontier, proposals beyond.
    anchors = new Map();
    const fresh = total - lastCount;
    const quietEntrances = fresh > 40;
    const live = new Set();
    const RANK = { done: 0, stopped: 0, working: 1, planned: 2 };
    for (const i of info) {
      const col = teamColour(state, i.t);
      const pos = new Map();
      const seq = [...i.kept].sort((a, b) => RANK[look(state, a)] - RANK[look(state, b)] || a.order - b.order);
      const slot = new Map(i.mine.map((c, k) => [c.id, k]));
      const r0 = Math.min(G * 0.45, Math.max(G * 0.1, (2 * s + 6) / Math.max(i.span, 0.05)));
      const r1 = G * 0.95 - s - 3;
      seq.forEach((c, k) => {
        const rr = Math.sqrt(r0 * r0 + ((k + 0.5) / seq.length) * Math.max(0, r1 * r1 - r0 * r0));
        const pad = Math.min(i.span * 0.45, (s + 3) / rr);
        const th = i.a0 + pad + ((0.5 + slot.get(c.id) * 0.618034) % 1) * Math.max(0, i.span - 2 * pad);
        pos.set(c.id, [CX + Math.cos(th) * rr, CY + Math.sin(th) * rr]);
      });
      for (const c of i.mine) {
        live.add(c.id);
        const p = pos.get(c.id) ?? [CX, CY];
        let g = nodeEls.get(c.id);
        if (!g) {
          g = el("g", { class: "sp-node", "data-kind": "work", "data-id": c.id }, nodes);
          const pop = el("g", { class: `sp-pop${quietEntrances ? "" : " enter"}` }, g);
          const fl = el("g", { class: "sp-float" }, pop);
          fl.style.animationDelay = `${-hash(c.id) * 4}s`;
          el("circle", { class: "halo", r: s }, fl);
          el("circle", { class: "body", r: s }, fl);
          setTimeout(() => pop.classList.remove("enter"), 700);
          nodeEls.set(c.id, g);
          g.style.transform = `translate(${p[0]}px,${p[1]}px)`;
        }
        const l = look(state, c);
        const isGone = gone(c);
        if (!isGone) anchors.set(c.id, p);
        else if (!g.dataset.gx) { g.dataset.gx = 1; }
        if (!isGone) delete g.dataset.gx;
        if (!isGone) g.style.transform = `translate(${p[0]}px,${p[1]}px)`;
        const prog = l === "planned" ? 0.55 : progress(state, c);
        const r = (l === "planned" ? s * 0.7 : s * (0.55 + 0.45 * prog));
        const body = g.querySelector(".body"), halo = g.querySelector(".halo");
        body.setAttribute("r", r.toFixed(1)); halo.setAttribute("r", (r + 3).toFixed(1));
        const failed = c.status === "failed";
        g.setAttribute("class", `sp-node ${l}${isGone ? " gone" : ""}${failed ? " failed" : ""}${state.accepted === c.id ? " accepted" : ""}` +
          `${ctx.focus && !ctx.focus.has(c.id) ? " dim" : ""}`);
        body.style.fill = l === "planned" ? "#fff" : l === "stopped" && !failed ? `url(#sp-stripe${Math.max(0, Math.min(6, i.idx))})` : failed ? col.fill : col.dark;
        body.style.stroke = failed ? "#c42b1c" : l === "done" ? "#111" : col.dark;
        halo.style.stroke = col.dark;
      }
    }
    for (const [k, g] of nodeEls) if (!live.has(k)) { g.remove(); nodeEls.delete(k); }
    lastCount = total;

    // ---- findings: a diamond next to whoever found it, or out of memory ----
    const ds = [...state.discoveries.values()].sort((a, b) => a.order - b.order);
    const dset = new Set();
    let memN = 0;
    const perTeam = new Map();
    for (const d of ds) {
      dset.add(d.id);
      let at;
      const f = d.finder && state.candidates.get(d.finder);
      const fi = d.learned && f && nodeEls.has(f.id) ? info.find((x) => x.t === f.team) : null;
      if (fi) {
        // Learned by a team: just outside the goal, at the leading edge of that team's slice.
        const k = perTeam.get(fi.t) ?? 0; perTeam.set(fi.t, k + 1);
        const ang = fi.a0 + Math.min(0.3, fi.span * 0.22) + k * 0.12;
        const rr = G * goalEdge(ang) + 30;
        at = [CX + Math.cos(ang) * rr, CY + Math.sin(ang) * rr];
      } else {
        // Recalled from memory: sits on the field's edge nearest the memory store.
        const k = memN++;
        const a = Math.PI * 0.78 + k * 0.22;
        at = [CX + Math.cos(a) * (R - 18), CY + Math.sin(a) * (R - 18)];
      }
      const pa = panelAnchors.get(d.id);
      if (pa) { const ux = vb.x + pa[0] * (vb.w / W), uy = vb.y + pa[1] * (vb.h / H); at = [CX + (ux - CX) / scaleNow, CY + (uy - CY) / scaleNow]; }
      let g = findEls.get(d.id);
      if (!g) {
        g = el("g", { class: "sp-find", "data-kind": "finding", "data-id": d.id }, finds);
        const pop = el("g", { class: "sp-pop enter" }, g);
        el("circle", { class: "ring", r: 10 }, pop);
        el("rect", { class: "gem", x: -9, y: -9, width: 18, height: 18, transform: "rotate(45)" }, pop);
        setTimeout(() => pop.classList.remove("enter"), 1200);
        findEls.set(d.id, g);
        g.style.transform = `translate(${at[0]}px,${at[1]}px)`;
      }
      g.style.transform = `translate(${at[0]}px,${at[1]}px)`;
      g.setAttribute("class", `sp-find${d.verified ? " verified" : ""}${!d.learned ? " recalled" : ""}${ctx.dimFindings && !ctx.dimFindings.has(d.id) ? " dim" : ""}`);
      anchors.set(`f:${d.id}`, at);
    }
    for (const [k, g] of findEls) if (!dset.has(k)) { g.remove(); findEls.delete(k); }
    finds.style.display = panelAnchors.size ? "none" : "";

    // ---- faint links: finding to the work it touched, finding to memory ----
    const want = new Map();
    const fpos = (id) => anchors.get(`f:${id}`);
    const memIn = [(MEM[0] - CX) / z + CX + 26 / z, (MEM[1] - CY) / z + CY - 10 / z];
    for (const d of ds) {
      const a = fpos(d.id); if (!a) continue;
      if (d.saved || d.recalled) want.set(`m|${d.id}`, { a: d.learned ? a : memIn, b: d.learned ? memIn : a, col: "#6a35c2", cls: "mem" });
      if (d.finder && anchors.has(d.finder)) want.set(`f|${d.id}`, { a: anchors.get(d.finder), b: a, col: "#111", cls: "found" });
    }
    const posOf = (id) => {
      if (anchors.has(id)) return anchors.get(id);
      const g = nodeEls.get(id); if (!g) return null;
      const m = /translate\(([-\d.]+)px,\s*([-\d.]+)px\)/.exec(g.style.transform); return m ? [Number(m[1]), Number(m[2])] : null;
    };
    for (const l of state.links) {
      const a = fpos(l.discovery), b = posOf(l.candidate);
      if (!a || !b) continue;
      const c = state.candidates.get(l.candidate);
      want.set(`c|${l.discovery}|${l.candidate}`, { a, b, col: REL[l.relation] ?? "#c42b1c", cls: `hit${c && gone(c) ? " fade" : ""}` });
    }
    for (const [k, w] of want) {
      let ln = linkEls.get(k);
      if (!ln) {
        ln = el("line", {}, links); linkEls.set(k, ln);
        ln.setAttribute("x1", w.a[0]); ln.setAttribute("y1", w.a[1]); ln.setAttribute("x2", w.a[0]); ln.setAttribute("y2", w.a[1]);
        ln.getBoundingClientRect();
        if (!quietEntrances) {
          const dot = el("circle", { class: "sp-pulse", r: 3.5, fill: w.col }, links);
          dot.style.offsetPath = `path("M${w.a[0]},${w.a[1]} L${w.b[0]},${w.b[1]}")`;
          setTimeout(() => dot.remove(), 1000);
        }
      }
      ln.setAttribute("class", `sp-link ${w.cls}${state.accepted && state.status === "completed" ? " fade" : ""}`); ln.style.stroke = w.col;
      ln.setAttribute("x1", w.a[0]); ln.setAttribute("y1", w.a[1]); ln.setAttribute("x2", w.b[0]); ln.setAttribute("y2", w.b[1]);
    }
    for (const [k, ln] of linkEls) if (!want.has(k)) { ln.remove(); linkEls.delete(k); }
    drawLead();
  }

  // Next tests and pathways wait just outside the explored field, as places the swarm could go.
  function drawSuggestions(state, fieldR) {
    const list = suggestions(state);
    const keep = new Set();
    list.forEach((sg, i) => {
      keep.add(sg.id);
      const a = -Math.PI * 0.08 + i * 0.42;
      const rr = Math.min(fieldR + 34, 420);
      const x = Math.max(70, Math.min(W - 240, CX + Math.cos(a) * rr * 1.25));
      const y = Math.max(40, Math.min(H - 40, CY + Math.sin(a) * rr * 0.85));
      let g = sugEls.get(sg.id);
      if (!g) {
        g = el("g", { class: "sp-sug", "data-kind": "suggestion", "data-id": sg.id }, sugG);
        const pop = el("g", { class: "sp-pop enter" }, g);
        el("circle", { r: 13 }, pop);
        el("path", { d: "M-5,0 H5 M0,-5 V5" }, pop);
        const t = el("text", { x: 20, y: -2 }, pop);
        const t2 = el("text", { x: 20, y: 12, class: "sub" }, pop);
        t.textContent = sg.kind === "test" ? "suggested test" : "possible pathway";
        t2.textContent = sg.title.length > 30 ? `${sg.title.slice(0, 29)}…` : sg.title;
        setTimeout(() => pop.classList.remove("enter"), 800);
        sugEls.set(sg.id, g);
        g.style.transform = `translate(${x}px,${y}px)`;
      }
      g.style.transform = `translate(${x}px,${y}px)`;
      g.setAttribute("class", `sp-sug ${sg.kind}`);
      anchors.set(`s:${sg.id}`, [x, y]);
    });
    for (const [k, g] of sugEls) if (!keep.has(k)) { g.remove(); sugEls.delete(k); }
  }
  // The latest human prompt that widened the goal, as a quiet note at the top of the field.
  function drawPrompt(state) {
    const p = [...state.prompts].reverse().find((x) => x.text);
    promptG.textContent = "";
    if (!p) return;
    const g = el("g", { transform: "translate(18,22)" }, promptG);
    if (state.count - p.at < 6) g.setAttribute("class", "fresh");
    const t = el("text", { x: 12, y: 0 }, g); t.textContent = `“${p.text}”`;
    const t2 = el("text", { x: 12, y: 16, class: "sub" }, g); t2.textContent = `${p.by} widened the goal · v${p.version}`;
    el("rect", { x: 0, y: -12, width: 4, height: 32 }, g);
  }

  // Anchors are in field coordinates; the card wants viewBox coordinates after the zoom.
  const toBase = ([x, y]) => [(x - vb.x) * (W / vb.w), (y - vb.y) * (H / vb.h)];
  const toView = ([x, y]) => toBase([CX + (x - CX) * scaleNow, CY + (y - CY) * scaleNow]);
  function anchorOf(sel) {
    if (!sel) return null;
    if (sel.kind === "work" && anchors.has(sel.id)) return toView(anchors.get(sel.id));
    if (sel.kind === "finding" && anchors.has(`f:${sel.id}`)) return toView(anchors.get(`f:${sel.id}`));
    if (sel.kind === "suggestion" && anchors.has(`s:${sel.id}`)) return toBase(anchors.get(`s:${sel.id}`));
    if (sel.kind === "team") { const r = terr.get(sel.id)?.solid; if (r) { const b = r.getBBox(); return toView([b.x + b.width / 2, b.y]); } }
    return null;
  }
  function drawLead() {
    // While hovering, the line starts at the cursor; when pinned, at the thing itself.
    const a = leadTarget && (leadTarget.from ?? anchorOf(leadTarget.sel));
    if (!a) { lead.style.visibility = "hidden"; return; }
    lead.style.visibility = "visible";
    const u = ([x, y]) => [vb.x + x * (vb.w / W), vb.y + y * (vb.h / H)];
    const [x1, y1] = u(a), [x2, y2] = u([leadTarget.x, leadTarget.y]);
    lead.setAttribute("x1", x1); lead.setAttribute("y1", y1); lead.setAttribute("x2", x2); lead.setAttribute("y2", y2);
  }
  function setLead(target) { leadTarget = target; drawLead(); }
  function setFindingAnchors(map) { const changed = map.size !== panelAnchors.size || [...map].some(([k, v]) => { const o = panelAnchors.get(k); return !o || Math.abs(o[0] - v[0]) > 0.5 || Math.abs(o[1] - v[1]) > 0.5; }); panelAnchors = map; if (changed) redraw(); }
  // When the findings panel is collapsed, the lines that start at findings fade out.
  function setFindingLines(visible) { svg?.classList.toggle("hide-find", !visible); }
  function geometry() { return geo; }

  return { mount, unmount, update, anchorOf, setLead, setFindingAnchors, setFindingLines, geometry, width: W, height: H };
}
