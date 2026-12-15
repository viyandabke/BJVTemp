# Snyk scans (core lead, 2026-12-15)

Times come from `date`. Snyk CLI 1.1309.1, org `jay-thpr`. Scanned commit: `core` at `4d8e6bf`. Raw JSON isn't committed because it
contains local paths. These are summaries only.

## `snyk test` (open-source dependencies): ran 13:49 PST

Command: `snyk test --file=requirements.txt --package-manager=pip --command=.venv/bin/python` against the installed `.venv`.
Snyk needs pip, so we added it with `python -m ensurepip` (pip 26.1.2). No dependency versions changed.

| | |
|---|---|
| Dependencies scanned | 169 |
| Unique issues | **120**: 10 critical, 67 high, 38 medium, 5 low (208 vulnerable paths) |
| Introduced through | `cognee` 1.6.2 (206 paths). `httpx` direct (2 paths, no fix released) |
| No fix available | 17 of 120 |

By package (unique issues): pillow 60, litellm 19, filelock 14, pypdf 12, orjson 4, cryptography 3, httpx 2, loguru 1,
gunicorn 1, setuptools 1, onnxruntime 1, pyyaml 1, diskcache 1.

Critical issues: litellm 1.96.2 (2 auth issues, fixed in 1.100.4+ / 1.103.10+), orjson 3.13.0 (2 memory-safety issues, no fix),
pillow 11.3.0 (6 memory-safety issues, fixed in 13.0.0). All are transitive through `cognee` 1.6.2 (litellm directly,
orjson via dlt, pillow via fastembed).

### Remediation: 120 → 17 (re-scanned 15:55 PST)

Cognee 1.6.13 relaxed the pins that blocked the fixes (LiteLLM `<2`, PyPDF `<8`, filelock uncapped, FastEmbed 0.9 allows
Pillow `<14`). `requirements.txt` now requires `cognee>=1.6.13` plus security floors: cryptography ≥ 50, pillow ≥ 13,
litellm ≥ 1.108, pypdf ≥ 7.2, filelock ≥ 4.2.12. The resolved set (cognee 1.6.13, pillow 13.0.0, litellm 1.113.5, pypdf 7.4.0,
filelock 4.6.1, onnxruntime 1.32.0, cryptography 50.0.2) passes `pip check`, and the suite passes (303 passed, 5 skipped).

`snyk test` on that environment: **17 unique issues: 2 critical, 5 high, 9 medium, 1 low.** 16 have no fixed release
(orjson 4, litellm 6, httpx 2, pillow 1, pyyaml 1, loguru 1, setuptools 1). The remaining one is gunicorn (fixed in 27.0.0;
Cognee still requires `<24`). The app serves with Uvicorn and doesn't run Gunicorn or a LiteLLM proxy. That's context, not
a reachability claim.

**Platform note:** the new wheels (lancedb 0.39, onnxruntime ≥ 1.24) are arm64-only on macOS. On Apple Silicon, create the
venv with a native arm64 Python (e.g. `uv venv --python cpython-3.12-macos-aarch64`); an x86_64/Rosetta Python can't resolve them.

## `snyk code test` (static analysis): final scan 15:47 PST

**0 high, 0 medium, 28 low.** The 3 mediums from the 15:40 scan are fixed: `python/CommandInjection` (the AsynCodeBench runner
now uses a constant `bash -c` program and passes CLI values as positional args), `javascript/OR` (the web app's
127.0.0.1 → localhost redirect is gone; the API allows 127.0.0.1 origins), and `python/TarSlip` (every tar member is checked
to stay inside the destination before `extractall`). The 28 lows are `python/PT` and test-only command-injection notes on
local operator-chosen paths in `evals/`, `scripts/` and `tests/`; none of them is a remote API input.

## Related controls (existing, not new)

- The secret scan in `docs/coordination/CORE_HANDOFF.md` runs before every push.
- Agents get an allowlisted environment (PATH/HOME/LANG/USER/LOGNAME), with no API keys passed through.
- Worktrees isolate files. They are **not** a security sandbox (see `docs/submission/DISCLOSURES.md`).
