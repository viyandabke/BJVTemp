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

## Three views

Pick one with the buttons at the top. The choice is remembered.

- **Map**: the owner's sketch. Goal area, a region per team, a shape per piece
  of work that grows as it gets further. Findings sit bottom left with lines to
  the work they hit.
- **Team board**: a column per team. Cards move from Waiting to Being worked on
  to Passed checks or Stopped.
- **Assumptions**: one row per assumption a plan relies on (for example
  `kv.batch_write.atomic`). When a verified finding proves it false, the row is
  crossed out and every plan in it is shown stopped. This is the clearest view
  of what the runtime does.

## Using it

- **Hover or click** any shape or card for its black card. Click pins it; Esc closes.
- **Play** (or Space) replays the run. It slows down on the important steps.
  Arrow keys step one event. Click a line in **What happened** to jump there.
- The Goal / Now panel above every view keeps the objective, current work counts,
  and latest important event visible while you move between views.
- **So far** counts plans, how many were stopped before any subagent started,
  how many passed, and how many memory lookups returned an earlier finding.
- Runs: **Sample** is recorded from the runtime's test harness (fake agents,
  real checks and pruning) and is labelled as such. **Fixture** is the synthetic
  reactive run. **Live run by ID** reads the runtime API.
- Deep link: `?run=sample&view=map&at=34&pick=work:<candidate id>`.

## Files

- `index.html`, `style.css`: the page.
- `model.js`: turns the event log into state and plain sentences. No DOM or network code.
- `view-map.js`, `view-board.js`, `view-bets.js`: the three views.
- `ui.js`: shared colours and DOM helpers.
- `app.js`: loading runs, playback, the black card, controls.
- `samples/frontier-test-harness.jsonl`: the sample run, every event marked `synthetic: true`.

## Known gaps

- The shared run-context summary is covered by `node --test apps/web/model.test.js`.
- Events are read from sequence 0 on every open, which is fine for demo-sized runs.
- A fused candidate with no team (as in the fixture) is listed on the goal card but not drawn.
- `reviewDiscovery` and `forkCandidate` are not offered because the API has no endpoints for them yet.
