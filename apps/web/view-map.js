// View 1, "Map": the owner's sketch. The goal is one green area, each team a coloured
// region inside it, each piece of work a darker shape that grows as it gets further.
import { look, progress, neverStarted, workLabel, findingLabel, linksByPair } from "./model.js";
import { colourFor, colourCount, GOAL_GREEN } from "./ui.js";

export const W = 1100, H = 790;
const NS = "http://www.w3.org/2000/svg";
const fromSketch = (pts) => pts.map(([x, y]) => [x * 1.111 - 280, y * 1.111 - 110]);
const GOAL = fromSketch([[549, 240], [826, 234], [1198, 537], [1163, 640], [793, 694], [548, 595], [385, 479], [408, 315]]);
const TEAM_SHAPES = [
  fromSketch([[549, 247], [668, 348], [655, 395], [572, 432], [460, 527], [394, 480], [414, 319]]),
  fromSketch([[725, 318], [885, 340], [960, 400], [958, 520], [785, 560], [567, 495], [570, 435], [660, 395], [680, 352]]),
];
const EXTRA_SPOTS = [[848, 528, 104], [655, 208, 52], [560, 600, 50]];
const FINDING_SPOTS = [[46, 640], [46, 690], [46, 740], [46, 590], [46, 540]];
const INK = "#111";

function mk(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
function seeded(text) {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); }
  return () => {
    h += 0x6d2b79f5; let t = h;
    t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
// An uneven polygon of radius 1, stable for a given id.
function unitBlob(id, sides = 6, squash = 0.8) {
  const rnd = seeded(id); const turn = rnd() * Math.PI * 2; const pts = [];
  for (let i = 0; i < sides; i++) {
    const a = turn + (i / sides) * Math.PI * 2; const k = 0.84 + rnd() * 0.28;
    pts.push([Math.cos(a) * k, Math.sin(a) * k * squash]);
  }
  return pts;
}
const centre = (pts) => [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length];
const str = (pts) => pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
const cut = (text, n) => (text.length > n ? `${text.slice(0, n - 1)}…` : text);

function regionFor(teamId, index) {
  if (index < TEAM_SHAPES.length) return TEAM_SHAPES[index];
  const [x, y, r] = EXTRA_SPOTS[(index - TEAM_SHAPES.length) % EXTRA_SPOTS.length];
  return unitBlob(teamId, 7, 0.82).map(([ux, uy]) => [x + ux * r, y + uy * r]);
}

export function createMapView() {
  let svg, layer = {}, raf = 0, clock = 0, dt = 0.016;
  const regions = new Map(), nodes = new Map(), finds = new Map(), links = new Map(), trails = new Map();
  let lead = null, leadTarget = null;

  function mount(container) {
    svg = mk("svg", { viewBox: `0 0 ${W} ${H}`, class: "map", role: "img", "aria-label": "Goal map" });
    const defs = mk("defs", {}, svg);
    for (let i = -1; i < colourCount; i++) {
      const c = colourFor(i);
      const p = mk("pattern", { id: `stripe${i}`, width: 9, height: 9, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
      mk("rect", { width: 9, height: 9, fill: c.dark }, p);
      mk("line", { x1: 0, y1: 0, x2: 0, y2: 9, stroke: c.fill, "stroke-width": 5 }, p);
    }
    mk("polygon", { points: str(GOAL), fill: GOAL_GREEN.fill, "data-kind": "goal", "data-id": "goal" }, svg);
    for (const [x, y] of GOAL) mk("circle", { cx: x, cy: y, r: 6, fill: GOAL_GREEN.dot, "pointer-events": "none" }, svg);
    for (const name of ["regions", "trails", "links", "nodes", "finds", "lead"]) layer[name] = mk("g", {}, svg);
    layer.findHead = mk("text", { x: 34, y: 604, class: "find-head" }, layer.finds);
    lead = mk("line", { stroke: "#444", "stroke-width": 2.5, "pointer-events": "none", visibility: "hidden" }, layer.lead);
    container.appendChild(svg);
    // Easing is based on elapsed time, so motion is the same speed at any frame rate.
    const loop = (ms) => { const now = ms / 1000; dt = Math.min(0.25, clock ? now - clock : 0.016); clock = now; frame(); raf = requestAnimationFrame(loop); };
    raf = requestAnimationFrame(loop);
  }

  function unmount() { cancelAnimationFrame(raf); svg?.remove(); }

  // Works out where everything should be; the frame loop glides it there.
  function update(state, ctx) {
    // regions
    const liveTeams = new Set(state.teams);
    for (const [id, r] of regions) if (!liveTeams.has(id)) { r.el.remove(); regions.delete(id); }
    state.teams.forEach((id, i) => {
      if (regions.has(id)) return;
      const shape = regionFor(id, i);
      const el = mk("polygon", { points: str(shape), fill: colourFor(i).fill, class: "region", "data-kind": "team", "data-id": id }, layer.regions);
      const xs = shape.map((p) => p[0]), ys = shape.map((p) => p[1]);
      regions.set(id, { el, shape, centre: centre(shape), bw: Math.max(...xs) - Math.min(...xs), bh: Math.max(...ys) - Math.min(...ys) });
    });

    // where each piece of work sits
    const want = new Map();
    for (const teamId of state.teams) {
      const reg = regions.get(teamId);
      const items = [...state.candidates.values()].filter((c) => c.team === teamId).sort((a, b) => a.order - b.order);
      const n = items.length;
      const maxR = Math.min(reg.bw, reg.bh) * [0.34, 0.27, 0.235, 0.205, 0.18][Math.min(n, 5) - 1];
      const start = reg.bw >= reg.bh * 1.2 ? Math.PI : -Math.PI / 2;
      items.forEach((c, i) => {
        const a = start + (i / n) * Math.PI * 2;
        const x = reg.centre[0] + (n === 1 ? 0 : Math.cos(a) * reg.bw * 0.27);
        const y = reg.centre[1] + (n === 1 ? 0 : Math.sin(a) * reg.bh * 0.25);
        want.set(c.id, { c, x, y, r: maxR * progress(state, c), index: state.teams.indexOf(teamId) });
      });
    }
    // work with no team (for example a combined candidate) sits between its parents
    for (const c of state.candidates.values()) {
      if (c.team || want.has(c.id)) continue;
      const ps = c.parents.map((p) => want.get(p)).filter(Boolean);
      const x = ps.length ? ps.reduce((s, p) => s + p.x, 0) / ps.length : 620;
      const y = ps.length ? ps.reduce((s, p) => s + p.y, 0) / ps.length + 20 : 560;
      want.set(c.id, { c, x, y, r: 40 * progress(state, c), index: -1 });
    }

    const focus = ctx.focus;       // a set of work ids to keep bright, or null
    for (const [id, n] of nodes) if (!want.has(id)) { n.g.remove(); nodes.delete(id); }
    for (const [id, w] of want) {
      let n = nodes.get(id);
      if (!n) {
        const g = mk("g", { class: "node", "data-kind": "work", "data-id": id }, layer.nodes);
        n = { g, body: mk("polygon", { "stroke-linejoin": "round" }, g), name: mk("text", { class: "node-name" }, g),
          cap: mk("text", { class: "node-cap" }, g), unit: unitBlob(id), phase: seeded(id)() * 6, cur: { x: w.x, y: w.y, r: 0 } };
        nodes.set(id, n);
      }
      n.tgt = w; const col = colourFor(w.index); const l = look(state, w.c); n.look = l;
      const never = neverStarted(w.c);
      n.body.setAttribute("fill", l === "stopped" ? `url(#stripe${w.index})` : col.dark);
      n.body.setAttribute("fill-opacity", l === "planned" ? 0.001 : 1);
      n.body.setAttribute("stroke", l === "done" ? INK : col.dark);
      n.body.setAttribute("stroke-width", l === "done" ? 4.5 : l === "planned" || never ? 3 : 0);
      n.body.setAttribute("stroke-dasharray", l === "planned" || never ? "7 6" : "none");
      n.name.textContent = cut(workLabel(w.c), 16) + (l === "done" ? " ✓" : "");
      n.name.setAttribute("fill", l === "planned" ? col.dark : "#fff");
      n.name.setAttribute("stroke", l === "planned" ? col.fill : col.dark);
      n.cap.textContent = cut(w.c.assumptions.join(", "), 36);
      n.g.style.opacity = focus && !focus.has(id) ? 0.22 : 1;
    }

    // findings
    const liveFinds = [...state.discoveries.values()].sort((a, b) => a.order - b.order);
    const liveIds = new Set(liveFinds.map((d) => d.id));
    layer.findHead.textContent = liveFinds.length ? "Findings" : "";
    layer.findHead.setAttribute("y", 604 - Math.max(0, liveFinds.length - 3) * 50);
    for (const [id, f] of finds) if (!liveIds.has(id)) { f.g.remove(); finds.delete(id); }
    liveFinds.forEach((d, i) => {
      let f = finds.get(d.id);
      if (!f) {
        const g = mk("g", { class: "find", "data-kind": "finding", "data-id": d.id }, layer.finds);
        f = { g, ring: mk("circle", { r: 0, fill: "none", stroke: INK, "stroke-width": 2, "pointer-events": "none" }, g),
          gem: mk("polygon", { points: "0,-12 12,0 0,12 -12,0", "stroke-width": 2.5, stroke: INK }, g),
          t1: mk("text", { class: "find-title", x: 20, y: -1 }, g), t2: mk("text", { class: "find-sub", x: 20, y: 15 }, g), s: 0, pulse: 0 };
        finds.set(d.id, f);
      }
      const spot = FINDING_SPOTS[i % FINDING_SPOTS.length];
      f.x = spot[0] + 12; f.y = spot[1] + Math.floor(i / FINDING_SPOTS.length) * 24; f.d = d;
      f.gem.setAttribute("fill", d.kind === "positive" ? "#fff" : INK);
      f.gem.setAttribute("stroke-dasharray", d.verified ? "none" : "3 3");
      f.t1.textContent = cut(findingLabel(d), 44);
      const bits = [d.verified ? "verified" : "not verified yet"];
      if (d.saved) bits.push("saved to memory");
      if (d.recalled) bits.push(d.learned ? "recalled later" : "recalled from memory");
      f.t2.textContent = bits.join(" · ");
      f.g.style.opacity = ctx.dimFindings && !ctx.dimFindings.has(d.id) ? 0.25 : 1;
    });

    // lines from a finding to the work it touched
    const pairs = linksByPair(state).filter((l) => finds.has(l.discovery) && nodes.has(l.candidate));
    const liveLinks = new Set(pairs.map((l) => `${l.discovery}|${l.candidate}`));
    for (const [k, l] of links) if (!liveLinks.has(k)) { l.line.remove(); l.dot.remove(); links.delete(k); }
    for (const p of pairs) {
      const k = `${p.discovery}|${p.candidate}`; let l = links.get(k);
      if (!l) {
        l = { line: mk("line", { stroke: INK, "stroke-width": 2.5, "pointer-events": "none", "stroke-linecap": "round" }, layer.links),
          dot: mk("circle", { r: 4.5, fill: INK, "pointer-events": "none" }, layer.links), t: 0 };
        links.set(k, l);
      }
      l.from = p.discovery; l.to = p.candidate;
      l.line.setAttribute("stroke-dasharray", p.relation === "downstream_impact" ? "9 7" : p.relation === "knowledge_transferred" ? "2 7" : "none");
      const off = (ctx.dimFindings && !ctx.dimFindings.has(p.discovery)) || (focus && !focus.has(p.candidate));
      l.line.style.opacity = l.dot.style.opacity = off ? 0.12 : 1;
    }

    // thin lines: who found a finding, and which plan replaced which
    const wantTrails = new Map();
    for (const d of liveFinds) if (d.finder && nodes.has(d.finder)) wantTrails.set(`found|${d.id}`, { a: ["node", d.finder], b: ["find", d.id], dash: "2 6" });
    for (const c of state.candidates.values()) {
      for (const p of c.parents) if (nodes.has(p) && nodes.has(c.id)) wantTrails.set(`from|${p}|${c.id}`, { a: ["node", p], b: ["node", c.id], dash: "none" });
    }
    for (const [k, t] of trails) if (!wantTrails.has(k)) { t.line.remove(); trails.delete(k); }
    for (const [k, t] of wantTrails) {
      let cur = trails.get(k);
      if (!cur) { cur = { line: mk("line", { stroke: "#555", "stroke-width": 1.6, "pointer-events": "none", "stroke-linecap": "round" }, layer.trails) }; trails.set(k, cur); }
      cur.a = t.a; cur.b = t.b; cur.line.setAttribute("stroke-dasharray", t.dash);
    }
  }

  function pos(ref) {
    if (ref[0] === "node") { const n = nodes.get(ref[1]); return n && [n.cur.x, n.cur.y]; }
    const f = finds.get(ref[1]); return f && [f.x, f.y];
  }

  function frame() {
    const ease = 1 - Math.exp(-dt * 8), slow = 1 - Math.exp(-dt * 4.5);
    for (const n of nodes.values()) {
      const c = n.cur, t = n.tgt; if (!t) continue;
      c.x += (t.x - c.x) * ease; c.y += (t.y - c.y) * ease; c.r += (t.r - c.r) * ease;
      const breathe = n.look === "working" ? 1 + 0.035 * Math.sin(clock * 3.2 + n.phase) : 1;
      const r = Math.max(0, c.r * breathe);
      n.body.setAttribute("points", str(n.unit.map(([ux, uy]) => [c.x + ux * r, c.y + uy * r])));
      n.name.setAttribute("x", c.x); n.name.setAttribute("y", c.y + 5);
      n.name.setAttribute("font-size", r < 26 ? 12 : 16);
      n.cap.setAttribute("x", c.x); n.cap.setAttribute("y", c.y + r * 0.86 + 15);
    }
    for (const f of finds.values()) {
      f.s += (1 - f.s) * ease; f.pulse = Math.min(1, f.pulse + dt * 1.1);
      f.g.setAttribute("transform", `translate(${f.x},${f.y})`);
      f.gem.setAttribute("transform", `scale(${f.s.toFixed(3)})`);
      f.ring.setAttribute("r", 12 + f.pulse * 58); f.ring.setAttribute("opacity", (1 - f.pulse).toFixed(3));
    }
    for (const l of links.values()) {
      const a = pos(["find", l.from]), b = pos(["node", l.to]); if (!a || !b) continue;
      l.t += (1 - l.t) * slow;
      const x = a[0] + (b[0] - a[0]) * l.t, y = a[1] + (b[1] - a[1]) * l.t;
      l.line.setAttribute("x1", a[0]); l.line.setAttribute("y1", a[1]); l.line.setAttribute("x2", x); l.line.setAttribute("y2", y);
      l.dot.setAttribute("cx", x); l.dot.setAttribute("cy", y);
    }
    for (const t of trails.values()) {
      const a = pos(t.a), b = pos(t.b); if (!a || !b) continue;
      t.line.setAttribute("x1", a[0]); t.line.setAttribute("y1", a[1]); t.line.setAttribute("x2", b[0]); t.line.setAttribute("y2", b[1]);
    }
    const a = leadTarget && anchorOf(leadTarget.sel);
    if (a) {
      lead.setAttribute("visibility", "visible");
      lead.setAttribute("x1", a[0]); lead.setAttribute("y1", a[1]); lead.setAttribute("x2", leadTarget.x); lead.setAttribute("y2", leadTarget.y);
    } else lead.setAttribute("visibility", "hidden");
  }

  // Where a selected thing is on the map, in map units.
  function anchorOf(sel) {
    if (!sel) return null;
    if (sel.kind === "work") { const n = nodes.get(sel.id); return n?.tgt ? [n.tgt.x, n.tgt.y] : null; }
    if (sel.kind === "finding") { const f = finds.get(sel.id); return f ? [f.x, f.y] : null; }
    if (sel.kind === "team") { const r = regions.get(sel.id); return r ? [(r.shape[0][0] + r.centre[0]) / 2, (r.shape[0][1] + r.centre[1]) / 2] : null; }
    if (sel.kind === "goal") return [GOAL[4][0], GOAL[4][1] - 24];
    return null;
  }

  function setLead(target) { leadTarget = target; }

  return { mount, unmount, update, anchorOf, setLead, width: W, height: H };
}
