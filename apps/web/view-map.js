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
const scaleAbout = (pts, f) => { const [cx, cy] = centre(pts); return pts.map(([x, y]) => [cx + (x - cx) * f, cy + (y - cy) * f]); };
const str = (pts) => pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
const cut = (text, n) => (text.length > n ? `${text.slice(0, n - 1)}…` : text);

// Picks n well-spread points inside a polygon (labels are wide, so sideways distance counts for less), each as far from the edge as possible,
// so shapes and their labels stay inside their own team's region.
function inside([x, y], pts) {
  let hit = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [xi, yi] = pts[i], [xj, yj] = pts[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) hit = !hit;
  }
  return hit;
}
function edgeDistance([x, y], pts) {
  let best = Infinity;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [ax, ay] = pts[j], [bx, by] = pts[i], dx = bx - ax, dy = by - ay;
    const t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)));
    best = Math.min(best, Math.hypot(x - ax - t * dx, y - ay - t * dy));
  }
  return best;
}
function spotsInside(shape, n) {
  const xs = shape.map((p) => p[0]), ys = shape.map((p) => p[1]);
  const grid = [];
  for (let x = Math.min(...xs); x <= Math.max(...xs); x += 7) {
    for (let y = Math.min(...ys); y <= Math.max(...ys); y += 7) {
      // labels hang below a shape, so leave a little extra room underneath
      if (inside([x, y], shape) && inside([x, y + 26], shape)) grid.push({ x, y, edge: Math.min(edgeDistance([x, y], shape), edgeDistance([x, y + 26], shape) + 14) });
    }
  }
  const chosen = [];
  for (let k = 0; k < n; k++) {
    let best = null, bestScore = -1;
    for (const g of grid) {
      const near = chosen.reduce((m, c) => Math.min(m, Math.hypot((g.x - c.x) / 1.7, g.y - c.y) / 2), Infinity);
      const score = Math.min(g.edge, near);
      if (score > bestScore) { bestScore = score; best = g; }
    }
    if (!best) break;
    chosen.push({ x: best.x, y: best.y, room: Math.max(10, bestScore) });
  }
  for (const c of chosen) {
    c.room = Math.min(c.room, ...chosen.filter((o) => o !== c).map((o) => Math.hypot((c.x - o.x) / 1.7, c.y - o.y) / 2));
  }
  // left to right, top to bottom, so the order is stable and readable
  return chosen.sort((a, b) => a.y - b.y || a.x - b.x);
}

// Points in the goal area that are clear of every team region, for work with no team.
function freeSpots(regionShapes, n, goal) {
  const GOAL = goal;
  const xs = GOAL.map((p) => p[0]), ys = GOAL.map((p) => p[1]);
  const grid = [];
  for (let x = Math.min(...xs); x <= Math.max(...xs); x += 8) {
    for (let y = Math.min(...ys); y <= Math.max(...ys); y += 8) {
      if (!inside([x, y], GOAL) || !inside([x, y + 26], GOAL)) continue;
      if (regionShapes.some((r) => inside([x, y], r))) continue;
      const clear = Math.min(edgeDistance([x, y], GOAL), ...regionShapes.map((r) => edgeDistance([x, y], r)));
      grid.push({ x, y, edge: clear });
    }
  }
  const chosen = [];
  for (let k = 0; k < n; k++) {
    let best = null, bestScore = -1;
    for (const g of grid) {
      const near = chosen.reduce((m, c) => Math.min(m, Math.hypot(g.x - c.x, g.y - c.y) / 2), Infinity);
      const score = Math.min(g.edge, near);
      if (score > bestScore) { bestScore = score; best = g; }
    }
    if (!best) break;
    chosen.push({ x: best.x, y: best.y, room: Math.max(12, bestScore) });
  }
  return chosen;
}

// ---------- how the goal outline is generated from the run ----------
export const GOAL_MARGIN = 46;      // map units between the outermost team region and the goal edge
const GOAL_POINTS = 72;             // the outline is resampled to this many points so it can glide
export const regionScale = (plans) => 0.62 + 0.33 * (1 - Math.exp(-plans / 2.5));

function hull(points) {             // convex hull, monotone chain
  const p = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (p.length < 3) return p;
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [], upper = [];
  for (const q of p) { while (lower.length >= 2 && cross(lower.at(-2), lower.at(-1), q) <= 0) lower.pop(); lower.push(q); }
  for (const q of p.reverse()) { while (upper.length >= 2 && cross(upper.at(-2), upper.at(-1), q) <= 0) upper.pop(); upper.push(q); }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}
// Samples a convex outline at fixed angles from its centre.
function resample(poly) {
  const [cx, cy] = centre(poly); const out = [];
  for (let k = 0; k < GOAL_POINTS; k++) {
    const a = -Math.PI + (k / GOAL_POINTS) * Math.PI * 2, dx = Math.cos(a), dy = Math.sin(a);
    let best = 0;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [ax, ay] = poly[j], [bx, by] = poly[i], ex = bx - ax, ey = by - ay;
      const den = dx * ey - dy * ex; if (Math.abs(den) < 1e-9) continue;
      const t = ((ax - cx) * ey - (ay - cy) * ex) / den, u = ((ax - cx) * dy - (ay - cy) * dx) / den;
      if (t > 0 && u >= 0 && u <= 1) best = Math.max(best, t);
    }
    out.push([cx + dx * best, cy + dy * best]);
  }
  return out;
}
// The goal: the smallest convex outline around every team region, pushed out by a margin.
function goalOutline(regionShapes) {
  if (!regionShapes.length) return resample(GOAL);
  const h = hull(regionShapes.flat());
  const [cx, cy] = centre(h);
  const padded = h.map(([x, y]) => { const d = Math.hypot(x - cx, y - cy) || 1; return [x + ((x - cx) / d) * GOAL_MARGIN, y + ((y - cy) / d) * GOAL_MARGIN]; });
  return resample(padded);
}

function regionFor(teamId, index) {
  if (index < TEAM_SHAPES.length) return TEAM_SHAPES[index];
  const [x, y, r] = EXTRA_SPOTS[(index - TEAM_SHAPES.length) % EXTRA_SPOTS.length];
  return unitBlob(teamId, 7, 0.82).map(([ux, uy]) => [x + ux * r, y + uy * r]);
}

export function createMapView() {
  let svg, layer = {}, raf = 0, clock = 0, dt = 0.016;
  const regions = new Map(), nodes = new Map(), finds = new Map(), links = new Map(), trails = new Map();
  let lead = null, leadTarget = null, freeCache = { key: null, spots: [] };
  let goalEl = null, goalCur = resample(GOAL), goalTgt = goalCur;

  function mount(container) {
    svg = mk("svg", { viewBox: `0 0 ${W} ${H}`, class: "map", role: "img", "aria-label": "Goal map" });
    const defs = mk("defs", {}, svg);
    for (let i = -1; i < colourCount; i++) {
      const c = colourFor(i);
      const p = mk("pattern", { id: `stripe${i}`, width: 9, height: 9, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
      mk("rect", { width: 9, height: 9, fill: c.dark }, p);
      mk("line", { x1: 0, y1: 0, x2: 0, y2: 9, stroke: c.fill, "stroke-width": 5 }, p);
    }
    goalEl = mk("polygon", { points: str(goalCur), fill: GOAL_GREEN.fill, "data-kind": "goal", "data-id": "goal" }, svg);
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
      let r = regions.get(id);
      if (!r) {
        const base = regionFor(id, i);
        r = { base, el: mk("polygon", { fill: colourFor(i).fill, class: "region", "data-kind": "team", "data-id": id }, layer.regions), spots: new Map(), scaleCur: 0.4 };
        regions.set(id, r);
      }
      // A team's region grows with the number of plans it has proposed (62% to 95% of its full outline).
      r.plans = [...state.candidates.values()].filter((c) => c.team === id).length;
      r.scale = regionScale(r.plans);
      r.shape = scaleAbout(r.base, r.scale); r.centre = centre(r.shape);
      const xs = r.shape.map((p) => p[0]), ys = r.shape.map((p) => p[1]);
      r.bw = Math.max(...xs) - Math.min(...xs); r.bh = Math.max(...ys) - Math.min(...ys);
    });
    goalTgt = goalOutline([...regions.values()].map((r) => r.shape));

    // where each piece of work sits
    const want = new Map();
    for (const teamId of state.teams) {
      const reg = regions.get(teamId);
      const items = [...state.candidates.values()].filter((c) => c.team === teamId).sort((a, b) => a.order - b.order);
      const n = items.length;
      const key = `${n}|${reg.scale.toFixed(3)}`;
      if (!reg.spots.has(key)) reg.spots.set(key, spotsInside(reg.shape, n));
      const spots = reg.spots.get(key);
      items.forEach((c, i) => {
        const s = spots[i];
        want.set(c.id, { c, x: s.x, y: s.y - 8, r: Math.min(70, s.room * 0.78) * progress(state, c), index: state.teams.indexOf(teamId) });
      });
    }
    // work with no team (for example a combined candidate) sits between its parents
    const loose = [...state.candidates.values()].filter((c) => !c.team && !want.has(c.id)).sort((a, b) => a.order - b.order);
    if (loose.length) {
      const key = `${loose.length}|${[...regions.values()].map((r) => r.scale.toFixed(3)).join(",")}`;
      if (freeCache.key !== key) freeCache = { key, spots: freeSpots([...regions.values()].map((r) => r.shape), loose.length, goalTgt) };
      loose.forEach((c, i) => {
        const s = freeCache.spots[i] ?? { x: 620, y: 640, room: 30 };
        want.set(c.id, { c, x: s.x, y: s.y, r: Math.min(42, s.room * 0.75) * progress(state, c), index: -1 });
      });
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
      n.body.setAttribute("stroke-width", l === "done" ? 2 : l === "planned" || never ? 2.5 : 0);
      n.body.setAttribute("stroke-dasharray", l === "planned" || never ? "7 6" : "none");
      n.name.textContent = cut(workLabel(w.c), 16) + (l === "done" ? " ✓" : "");
      n.name.setAttribute("fill", l === "planned" ? col.dark : "#fff");
      n.name.setAttribute("stroke", l === "planned" ? col.fill : col.dark);
      n.cap.textContent = cut(w.c.assumptions[0] ?? "", 26) + (w.c.assumptions.length > 1 ? ` +${w.c.assumptions.length - 1}` : "");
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
    for (const r of regions.values()) {
      if (r.scale === undefined) continue;
      r.scaleCur += (r.scale - r.scaleCur) * slow;
      r.el.setAttribute("points", str(scaleAbout(r.base, r.scaleCur)));
    }
    for (let k = 0; k < goalCur.length; k++) {
      goalCur[k] = [goalCur[k][0] + (goalTgt[k][0] - goalCur[k][0]) * slow, goalCur[k][1] + (goalTgt[k][1] - goalCur[k][1]) * slow];
    }
    goalEl.setAttribute("points", str(goalCur));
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
    // While hovering, the line starts at the cursor; when pinned, at the shape.
    const a = leadTarget && (leadTarget.from ?? anchorOf(leadTarget.sel));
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
    if (sel.kind === "goal") { const low = goalTgt.reduce((m, p) => (p[1] > m[1] ? p : m)); return [low[0], low[1] - 24]; }
    return null;
  }

  function setLead(target) { leadTarget = target; }

  // Live numbers for the "How is this drawn?" panel.
  function geometry() {
    return {
      teams: [...regions.entries()].map(([id, r]) => ({ id, plans: r.plans ?? 0, scale: r.scale ?? 0 })),
      margin: GOAL_MARGIN,
      work: [...nodes.entries()].map(([id, n]) => ({ id, room: n.tgt ? n.tgt.r : 0 })),
    };
  }

  return { mount, unmount, update, anchorOf, setLead, geometry, width: W, height: H };
}
