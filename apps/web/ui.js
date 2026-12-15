// Small helpers shared by the three views.
export const esc = (v) => String(v ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export const GOAL_GREEN = { fill: "#c2f5b8", dot: "#18a62b", dark: "#12801f" };
const COLOURS = [
  { fill: "#dbb766", dot: "#ee6a12", dark: "#a8650d" },
  { fill: "#90c0f6", dot: "#0b4fae", dark: "#0b4aa6" },
  { fill: "#cbb6ee", dot: "#6a35c2", dark: "#5126a0" },
  { fill: "#a6e0d6", dot: "#0f8577", dark: "#0b6459" },
  { fill: "#f2b9cf", dot: "#c2306f", dark: "#97204f" },
  { fill: "#d9d9d9", dot: "#555555", dark: "#3d3d3d" },
  { fill: "#f6c39a", dot: "#d2601a", dark: "#a54812" },
];
export const colourFor = (i) => (i < 0 ? GOAL_GREEN : COLOURS[Math.min(i, COLOURS.length - 1)]);
export const colourCount = COLOURS.length;
export const teamColour = (state, teamId) => colourFor(state.teams.indexOf(teamId));

// Keeps DOM nodes alive between renders so CSS transitions run instead of restarting.
export function keyed(parent, items, keyOf, create, update) {
  const old = new Map();
  for (const child of [...parent.children]) if (child.dataset.k !== undefined) old.set(child.dataset.k, child);
  items.forEach((item, i) => {
    const k = String(keyOf(item));
    let node = old.get(k);
    if (node) old.delete(k); else { node = create(item); node.dataset.k = k; }
    update(node, item);
    if (parent.children[i] !== node) parent.insertBefore(node, parent.children[i] ?? null);
  });
  for (const node of old.values()) node.remove();
}

export function html(markup) {
  const t = document.createElement("template"); t.innerHTML = markup.trim(); return t.content.firstElementChild;
}
