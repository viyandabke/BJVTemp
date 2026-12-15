# Adding a workload
Create `workloads/<name>/workload.json` using the existing manifests as examples.
List every file agents must not see in `hidden`.
List evaluator-owned files in `trusted_files`.
Use argument arrays for `unit_command` and `probe_command`.
Use `{python}` for the interpreter and `{key}` for the predicate key.
Define proposal context files and per-team objectives.
Keep predicates in `predicates.json`.
Make probes deterministic: exit 0 holds; exit 1 prints final JSON with `holds: false`.
Add contract tests and neutral scripted proposals.
