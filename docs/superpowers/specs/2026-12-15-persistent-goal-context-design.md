# Persistent Goal Context Design

## Intent

Make every frontend view immediately answer two questions: what is this swarm trying to accomplish, and what is happening right now? This supports the product story that agents explore a shared solution space and redirect active work when verified knowledge arrives.

## Goals

- Show the run objective and goal version persistently above Search, Map, Team board, and Assumptions.
- Summarize active work from server-authoritative candidate state.
- Keep the latest important runtime event visible as the explanation for recent change.
- Use an honest fallback when an older run did not record an objective.

## Non-goals and anti-goals

- Do not change runtime contracts or invent missing objectives.
- Do not replace the detailed timeline, agent navigator, or per-view explanations.
- Do not present synthetic activity as live or imply that spatial position proves progress.

## Constraints

- Plain HTML, CSS, and JavaScript; no new runtime dependency.
- Derive all counts and copy from the existing reduced runtime state.
- Preserve the existing synthetic/live banners and controls.

## Approaches

1. Add goal text separately inside each view. Rejected because it duplicates logic and disappears when switching views.
2. Replace the current event caption with only the goal. Rejected because the event caption is useful for explaining causal runtime behavior.
3. Add one shared Goal / Now context panel above every view, with the latest key event nested under Now. Chosen because it gives persistent orientation while retaining the event narrative.

## Design

The shared panel contains a Goal row with the objective, version, and run status. Missing objectives display `Objective not recorded for this run`; a goal ID may appear as supporting metadata but never masquerades as prose. A Now row reports counts of agents working, work waiting, work being evaluated, and work still open. The latest key event remains visible as a short explanation below those counts. The selected team or agent navigator stays immediately beneath the panel as contextual drill-down.

