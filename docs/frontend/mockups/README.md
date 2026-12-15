# Frontend mockups

Design drafts for the workspace UI. All four images are illustrative: the data in
them is invented and none of it comes from a real run.

| File | Shows |
|---|---|
| `01-goal-orbit.png` | The end-product goal as a central circle, team supervisors around it, subagents whose disks grow with verified work |
| `02-node-anatomy.png` | How one subagent node is read, and which runtime event drives each visual |
| `03-discovery-ripple.png` | Storyboard: discover, propagate, replan |
| `04-workspace-layout.png` | Teams and controls, orbit canvas, evidence inspector, event timeline |

Each PNG has an editable `.svg` source beside it.

## Provenance disclosure

These files were produced on 2026-12-15 in a Claude Code session running inside
WSL. At that time the Entire CLI was installed only on Windows, so the session
hooks did not fire and **Entire was not recording while the files were made**.
The Linux Entire CLI (0.14.1) was installed in WSL afterwards and the same
conversation was resumed with hooks active. Checkpoint
`01M9XPXHJJBRYN925CP9VDTHKA` (commit `e2e57b2`) therefore contains the full
transcript of that conversation, captured after the fact rather than live.

## Open points for the team

- The contracts have no parent-agent field (`Agent` only has `team_id`), so
  nesting below a team supervisor needs a `parent_agent_id` agreed with the
  engine owner.
- There is no "tasks completed" count. The disk is meant to grow on passed
  `evaluation.completed` events; the ring shows `usage` against `budget`.
