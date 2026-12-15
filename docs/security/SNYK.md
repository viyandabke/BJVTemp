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

**Status: not remediated before the 3:00 freeze.** Fixing them means upgrading or overriding `cognee`'s transitive pins
(pillow ≥ 13, litellm ≥ 1.108, pypdf ≥ 7.2, cryptography ≥ 50, filelock ≥ 4.2.12), and that hasn't been tested against
Cognee Cloud. We haven't assessed reachability, so we don't claim that any issue is unreachable. Context, not a mitigation
claim: the runtime uses Cognee as a client of Cognee Cloud and doesn't run a LiteLLM proxy server.

## `snyk code test` (static analysis): not run

The scan returned "Snyk Code is not supported for your current organization" at 13:45 PST. Snyk Code has to be enabled in
the org settings. See the update below if it was enabled and re-run.

## Related controls (existing, not new)

- The secret scan in `docs/coordination/CORE_HANDOFF.md` runs before every push.
- Agents get an allowlisted environment (PATH/HOME/LANG/USER/LOGNAME), with no API keys passed through.
- Worktrees isolate files. They are **not** a security sandbox (see `docs/submission/DISCLOSURES.md`).
