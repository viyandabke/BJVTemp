# Frontend mockups

Design drafts for the homepage, redrawn from the frontend owner's hand sketch.
All four images use invented example data. None of it comes from a real run.

The idea: the goal is one large green area. Each team is a coloured region
inside it, and each subagent is a darker shape inside its team's region. Shapes
grow as tasks get finished.

| File | Shows |
|---|---|
| `01-homepage.png` | The homepage: key, goal area, team regions, one subagent with its black detail card |
| `02-growth.png` | The same map early, midway and later, showing regions growing |
| `03-hierarchy.png` | Zooming into a team to see its subagents, and a helper inside a subagent |
| `04-subagent-card.png` | What the detail card holds, and how a shape shows working, paused and finished |

Each PNG has an editable `.svg` source beside it. An earlier dark "goal orbit"
set was replaced by these; it is still in git history at commit `e2e57b2`.

## Provenance disclosure

The current images were made with Entire recording. The earlier set they
replaced was produced on 2026-12-15 in a Claude Code session running inside
WSL. At that time the Entire CLI was installed only on Windows, so the session
hooks did not fire and **Entire was not recording while the files were made**.
The Linux Entire CLI (0.14.1) was installed in WSL afterwards and the same
conversation was resumed with hooks active. Checkpoint
`01M9XPXHJJBRYN925CP9VDTHKA` (commit `e2e57b2`) therefore contains the full
transcript of that conversation, captured after the fact rather than live.

## Open points for the team

- A shape's size is meant to be tasks finished out of tasks planned. The
  contracts have no task count yet, so the engine owner needs to agree what a
  "task" is (for example, one passed `evaluation.completed`).
- The contracts have no parent-agent field (`Agent` only has `team_id`), so
  the helper-inside-a-subagent level needs a `parent_agent_id`.
- The sketch has two teams (Frontend, Core system). The demo plan in
  `docs/SPEC.md` has three (infrastructure, performance, security). Team names
  and colours should come from the run, not be fixed in the page.
