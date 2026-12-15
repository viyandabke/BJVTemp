// View 3, "Assumptions": groups every piece of work by the assumption it relies on.
// When a finding proves an assumption wrong, that whole row is crossed out at once,
// which is the core idea of the tool: one discovery changes everyone who depended on it.
import { assumptions, look, neverStarted, workLabel, findingLabel, stateWord, teamName } from "./model.js";
import { esc, teamColour, keyed, html } from "./ui.js";

export function createBetsView() {
  let root;

  function mount(container) {
    root = html(`<div class="bets"><p class="bets-intro">Each row is something a plan relies on being true. Every piece of work that relies on it sits in that row.</p><div class="rows"></div></div>`);
    container.appendChild(root);
  }
  function unmount() { root?.remove(); }

  function update(state, ctx) {
    const groups = assumptions(state);
    const none = [...state.candidates.values()].filter((c) => !c.assumptions.length);
    if (none.length) groups.push({ key: null, candidates: none.map((c) => c.id), contradictedBy: null });
    root.querySelector(".bets-intro").hidden = groups.length === 0;

    keyed(root.querySelector(".rows"), groups, (g) => g.key ?? "__none",
      () => html(`<section class="bet"><header></header><div class="bet-cards"></div></section>`),
      (row, g) => {
        const d = g.contradictedBy && state.discoveries.get(g.contradictedBy);
        row.classList.toggle("broken", Boolean(d));
        row.classList.toggle("dim", Boolean(ctx.dimFindings && d && !ctx.dimFindings.has(d.id)));
        const stopped = g.candidates.filter((id) => look(state, state.candidates.get(id)) === "stopped").length;
        row.querySelector("header").innerHTML = g.key
          ? `<code>${esc(g.key)}</code><span class="verdict">${d ? "Proved false" : "Not contradicted"}</span>` +
            (d ? `<button type="button" class="find-chip" data-kind="finding" data-id="${esc(d.id)}"><span class="gem"></span><span>${esc(findingLabel(d))}</span></button>` : "") +
            `<small>${g.candidates.length} piece${g.candidates.length === 1 ? "" : "s"} of work rely on this${d ? `, ${stopped} stopped` : ""}</small>`
          : `<span class="verdict plain">Relies on nothing the runtime can check</span>`;
        keyed(row.querySelector(".bet-cards"), g.candidates, (id) => id,
          () => html(`<button type="button" class="work-card" data-kind="work"></button>`),
          (card, id) => {
            const c = state.candidates.get(id); const l = look(state, c); const colour = teamColour(state, c.team);
            card.dataset.id = id; card.dataset.flip = `${g.key}|${id}`;
            card.className = `work-card ${l}${neverStarted(c) ? " never" : ""}${ctx.focus && !ctx.focus.has(id) ? " dim" : ""}`;
            card.style.setProperty("--team", colour.fill); card.style.setProperty("--team-dark", colour.dark);
            card.innerHTML = `<b>${esc(workLabel(c))}</b><span class="team-tag">${esc(teamName(c.team))}</span><span class="state">${esc(stateWord(state, c))}</span>`;
          });
      });
  }

  return { mount, unmount, update, anchorOf: () => null, setLead: () => {} };
}
