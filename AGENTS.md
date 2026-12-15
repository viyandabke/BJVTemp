# Agent operating guide

This repository is the shared foundation for a three-person hackathon team. The product name is intentionally undecided.

## Read in this order

1. `docs/PROJECT_CONTEXT.md` — locked product definition and vertical slice.
2. `docs/coordination/STATUS.md` — current branch state, blockers, and next integration gate.
3. Your workstream brief in `docs/coordination/`.
4. `InitialSpec.md` — exhaustive product and architecture specification.
5. `docs/HACKATHON.md` — eligibility and submission requirements.

## Non-negotiable rules

- Traditional parallel computing shares memory; this system makes parallel intelligence share discoveries.
- The runtime is domain-agnostic. The concurrent key-value store is an evaluation environment, not the product.
- LLMs may propose discoveries and relationships; deterministic evaluators decide hard applicability and enforcement.
- Only verified, scoped contradictions can automatically pause or prune candidates. Unverified findings are hypotheses or scheduling signals.
- Cognee must be called at runtime, persist across a fresh process, and materially change agent behavior.
- Live UI events must correspond to real runtime activity. Synthetic fixtures must retain `synthetic: true` and never enter measured results.
- Worktrees separate files but are not a security sandbox. Never expose host secrets to untrusted agent code.
- Do not claim checkpoint provenance, benchmark results, or features that were not actually observed.

## Ownership

- Core owner: `engine/`, `apps/server/`, runtime integration, Cognee, shared integration.
- Evaluation owner: `evals/`, benchmark workloads, deterministic verifiers, baselines, Snyk evidence.
- Frontend owner: `apps/web/`, graph visualization, multiplayer workspace, controls, memory and metrics views.
- Facilitator-owned shared surfaces: `engine/models/`, `packages/contracts/`, `fixtures/`, and `docs/coordination/`.

Do not change facilitator-owned contracts without documenting the proposed change in `docs/coordination/DECISIONS.md` and notifying every consumer. Prefer adapters over edits across ownership boundaries.

## Development protocol

- Work on a dedicated branch/worktree; never develop directly on `main`.
- Before work, run `entire status` and ensure it reports Enabled.
- Follow tests-first development for runtime behavior.
- Keep commits cohesive and report the exact verification commands used.
- Do not push, merge to the primary branch, publish, or submit without Jay's explicit authorization.
- Put secrets only in ignored local environment files. Never paste them into fixtures, logs, Entire checkpoints, or commits.

## Foundation verification

```bash
python3 scripts/generate_schemas.py --check
pytest -q
python3 -m compileall -q apps engine evals scripts
git diff --check
```

If a command does not exist yet, consult `docs/coordination/STATUS.md`; the foundation branch may still be establishing it.
