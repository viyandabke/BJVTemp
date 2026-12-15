# Goal map (web frontend)

One page that draws a run as a map: the goal is the big green area, each team
is a coloured region inside it, and each subagent is a darker shape inside its
team. Shapes grow as the subagent finishes steps. Black diamonds are findings;
a line from a finding shows which work it affected.

No build step and no dependencies: plain HTML, CSS and JavaScript.

## Run it

Two terminals, both from the repository root:

```bash
.venv/bin/python -m uvicorn apps.server.main:app --port 8000   # the runtime API
sh apps/web/serve.sh                                           # the page
```

Then open <http://localhost:5173>. Use `localhost`, not `127.0.0.1`: the API
only accepts requests from `http://localhost:5173` and `http://localhost:3000`.

The page opens the `fixture` run first. That run is synthetic and the page says
so in a yellow bar. To watch a real run, put its run ID in the **Run ID** box
and press **Open run**, or open `http://localhost:5173/?run=<run id>`.

## Using it

- **Hover or click a shape** for its black card. Click pins the card.
- **Play / slider** steps through the run one event at a time. **Latest** jumps
  back to the newest event; live runs follow new events on their own.
- **What happened** lists every event in plain words. Bold lines are the ones
  that carry the story (findings, pauses, new plans, memory).
- **Pause run**, **Pause this subagent** and **Start run** call the API. They
  only work when the server has a run controller attached (`scripts/demo_run.py`).
- Click the green area for the goal card, which lists what was recalled from
  memory.

Deep link for demos: `?run=fixture&at=16&pick=agent:agent-performance` opens
step 16 with that subagent's card. `pick` also takes `team:`, `discovery:` and
`candidate:`.

## How data becomes the picture

| On the map | Comes from |
|---|---|
| Team regions | `run.started` team list, `candidate.created` |
| Subagent shape | `agent.started` / `agent.leased` |
| Shape size | Count of `agent.output`, `evaluation.completed` and `discovery.learned` for that subagent. Growth levels off. |
| Dashed outline shape | A candidate no subagent has picked up yet |
| Striped shape | `agent.paused`, or a candidate that was pruned, failed or canceled |
| Black outline | Candidate validated, or accepted when the run completed |
| Diamond | `discovery.learned` (black blocks work, white helps; dotted edge until verified) |
| Lines from a diamond | `impact.analyzed`, `frontier.pruned`, `agent.replanned`, `knowledge.transferred` |

Position on the map carries no meaning. Size is a count of finished steps, not
a measure of quality or of how close the goal is.

## Files

- `index.html`, `style.css`: the page.
- `model.js`: turns the event log into state. No DOM or network code.
- `app.js`: layout, drawing, the API client and the controls.

## Known gaps

- No automated tests yet.
- Events are read from sequence 0 on every open, which is fine for demo-sized runs.
- A fused candidate with no team (as in the fixture) is listed on the goal card but not drawn.
- `reviewDiscovery` and `forkCandidate` are not offered because the API has no endpoints for them yet.
