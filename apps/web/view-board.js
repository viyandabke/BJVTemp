// View 2, "Board": one column per team, one card per piece of work, cards move
// left to right as work goes from planned to done. Findings sit in a strip on top.
import { look, neverStarted, workLabel, findingLabel, stateWord, linksByPair } from "./model.js";
import { esc, teamColour, keyed, html } from "./ui.js";
import { teamName } from "./model.js";

const LANES = [
  ["planned", "Waiting"], ["working", "Being worked on"], ["done", "Passed checks"], ["stopped", "Stopped"],
];

export function createBoardView() {
  let root;

  function mount(container) {
    root = html(`<div class="board"><div class="board-finds"></div><div class="board-cols"></div></div>`);
    container.appendChild(root);
  }
  function unmount() { root?.remove(); }

  function update(state, ctx) {
    const touched = new Map();
    for (const l of linksByPair(state)) {
      if (!touched.has(l.candidate)) touched.set(l.candidate, []);
      touched.get(l.candidate).push(l);
    }

    const strip = root.querySelector(".board-finds");
    const ds = [...state.discoveries.values()].sort((a, b) => a.order - b.order);
    strip.hidden = ds.length === 0;
    keyed(strip, ds, (d) => d.id,
      () => html(`<button type="button" class="find-chip" data-kind="finding"></button>`),
      (el, d) => {
        el.dataset.id = d.id; el.dataset.flip = `chip|${d.id}`;
        el.classList.toggle("helps", d.kind === "positive");
        el.classList.toggle("unverified", !d.verified);
        el.classList.toggle("dim", Boolean(ctx.dimFindings && !ctx.dimFindings.has(d.id)));
        const n = state.links.filter((l) => l.discovery === d.id).length;
        el.innerHTML = `<span class="gem"></span><span><b>${esc(findingLabel(d))}</b><br>` +
          `<small>${d.verified ? "verified" : "not verified yet"}${d.saved ? " · saved to memory" : ""}` +
          `${d.recalled ? " · recalled" : ""}${n ? ` · touched ${n} piece${n > 1 ? "s" : ""} of work` : ""}</small></span>`;
      });

    const cols = root.querySelector(".board-cols");
    keyed(cols, state.teams, (t) => t,
      () => html(`<section class="col"><h3></h3><div class="lanes"></div></section>`),
      (col, teamId) => {
        const colour = teamColour(state, teamId);
        col.style.setProperty("--team", colour.fill); col.style.setProperty("--team-dark", colour.dark);
        const items = [...state.candidates.values()].filter((c) => c.team === teamId).sort((a, b) => a.order - b.order);
        col.querySelector("h3").innerHTML = `<span class="dot"></span>${esc(teamName(teamId))} <small>${items.length} piece${items.length === 1 ? "" : "s"} of work</small>`;
        col.dataset.kind = "team"; col.dataset.id = teamId;
        const lanes = col.querySelector(".lanes");
        keyed(lanes, LANES, (l) => l[0],
          ([key, label]) => html(`<div class="lane lane-${key}"><h4>${esc(label)}</h4><div class="cards"></div></div>`),
          (lane, [key]) => {
            const mine = items.filter((c) => look(state, c) === key);
            lane.classList.toggle("empty", mine.length === 0);
            keyed(lane.querySelector(".cards"), mine, (c) => c.id,
              () => html(`<button type="button" class="work-card" data-kind="work"></button>`),
              (card, c) => {
                card.dataset.id = c.id; card.dataset.flip = c.id;
                const l = look(state, c);
                card.className = `work-card ${l}${neverStarted(c) ? " never" : ""}${ctx.focus && !ctx.focus.has(c.id) ? " dim" : ""}`;
                const why = (touched.get(c.id) ?? []).map((t) => findingLabel(state.discoveries.get(t.discovery)));
                card.innerHTML = `<b>${esc(workLabel(c))}</b><span class="state">${esc(stateWord(state, c))}</span>` +
                  (c.assumptions.length ? `<span class="relies">relies on ${esc(c.assumptions.join(", "))}</span>` : "") +
                  (why.length && l === "stopped" ? `<span class="why">because ${esc(why[0])}</span>` : "") +
                  (c.parents.length ? `<span class="relies">replaces ${esc(c.parents.map((p) => workLabel(state.candidates.get(p))).join(", "))}</span>` : "");
              });
          });
      });
  }

  return { mount, unmount, update, anchorOf: () => null, setLead: () => {} };
}
