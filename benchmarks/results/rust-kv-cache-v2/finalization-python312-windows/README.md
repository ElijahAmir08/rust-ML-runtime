# Finalization reproduction checks: Windows Python 3.12

These records verify the demo, installation, documented CPU commands, and
original FIFO workflow. They do not replace the historical matched Python
3.14 V1/V2 experiments or establish a GPU inference speedup.

## Executed checks

| Check | Outcome |
| --- | --- |
| Clean CPython 3.12.10 / Maturin 1.16.0 release develop install | `0.2.0`, API `2`, profile `release` |
| Installed and portable quick demos, invoked outside the checkout | Both passed; 32 raw rows and eight summaries each |
| Native Rust tests | 20 passed |
| Complete Python suite | 103 executed: 102 passed, one Linux-only Bash check skipped; includes 16 launcher tests |
| Noneditable wheel build/install and `demo-kv --repo PATH` | Passed in another clean environment |
| Missing extension and existing-output errors | Clear diagnostics, exit status 1 |
| Full manager experiment through `demo-kv --full` | Passed; 220 raw rows, 20 summaries |
| Full pool experiment | Passed; 1,210 raw rows, 110 summaries |
| Fresh recursive GitHub clone of implementation `fa1dfea532c355d403cee6c59b8b82f2f46287eb` | Pinned child retrieved; new release build, installed demo, and complete Python suite passed |
| Original FIFO tests | Six scheduler + two native-example Rust tests; 23 extension + 13 benchmark Python tests passed |
| Original FIFO quick study | All nine commands succeeded; source/binary hashes and result files verified |

`demo-installed/` and `demo-portable/` use blocks 1 and 128, 20 workflows,
one warm-up, three trials, seed 263, and two decode steps. The printed live
timings can favor either implementation; these short runs check execution.

`full-manager/` uses blocks 1, 4, 8, 32, 128; 300 workflows; two warm-ups;
nine trials; seed 263; and two decode steps. `full-pool/` uses those batch
sizes, warm-ups, trials and seed, with 1,000 iterations. These are single
reproduction runs on Python 3.12, not another matched V1/V2 study. Do not
pool their trials with the historical process repeats or compare across
Python versions as though the implementation were the only changed variable.

## Files and provenance

- Each KV-cache run contains raw/summary CSV and `environment.json`.
- `result-check.json` records row counts and verified native/source hashes.
- `logs/` records actual build, test, launcher and fresh-clone output.
- `python-packages.txt` records the Windows validation environment.
- `fifo-validation.json` and `fifo-quick/` preserve the original study smoke.
- `manifest.json` checksums the copied records, excluding itself.

The first two quick runs preceded addition of the optional pytest dependency
group. Their measured `pyproject.toml` is preserved in
`source-snapshots/quick-demo-pyproject.toml`; its bytes match the source hash
already recorded by those runs. The benchmark and native code did not change.
Full runs used the final packaging metadata. Metadata files retain their
original absolute environment paths; these are observations, not setup defaults.

An initial full Python test run lacked pytest and raised three errors in
selected original vLLM test bodies. Installing the documented test dependency
resolved them. This does not change the dependency-free demo workload.

The [Linux checks](../finalization-python312-linux/README.md) separately verify
cross-platform installation and all 103 tests without skips. See
[reproduction instructions](../../../../docs/REPRODUCING-RESULTS.md) for commands
and [merge readiness](../../../../docs/MAIN-MERGE-READINESS.md) for scope.
