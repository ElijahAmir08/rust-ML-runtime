# Reproduction after incorporating current main

During finalization, main advanced externally to
`c69d940952d4ae6d564cdd993e9b271c5b49c3f9`, including V2 plus newer FIFO,
mock-model, serving, and Grafana work. That commit was incorporated into the
Codex finalization branch. Main itself was not modified by this task.

This directory distinguishes checks of the integrated code from the earlier
`finalization-python312-windows` and `finalization-python312-linux` records.
No historical result is overwritten or pooled into a new performance claim.

## Passed

- Windows KV-cache Python suite: 104 executed, 102 passed, two Linux-only skips.
- Linux KV-cache Python suite: 104 passed, no skips, including real Bash tests.
- Installed/portable CPU demo still produces equivalent outputs and a measured
  Python/Rust table after integration; see `demo/` and `installed-demo.txt`.
- `run.sh` and `_job.slurm` Bash syntax; nine updated guide blocks; scheduler
  dry runs for `smoke` and `baseline_v1`. No jobs or GPU workloads launched.
- Relocated FIFO Rust tests: six scheduler and two native-example tests.
- Relocated FIFO Python tests: 52 extension and 19 benchmark tests, with
  NumPy 2.5.5 enabling the buffer checks.
- Relocated FIFO quick study: nine successful commands, 684 raw rows and
  150 summaries, source/native binary hashes verified.

The Rust KV-cache source and the published vLLM child pin remain unchanged.
No additional normal-package or GPU test is claimed by this record.

## Compatibility fixes and preserved failures

The Slurm template now preserves a supplied `VLLM_KV_CACHE_ATTESTATION_DIR`.
Without one it retains main's per-run `kv_backend` default. A real Bash test
checks both behaviors without starting a server.

The relocated FIFO runner initially failed on Windows because importing
`utils.py` eagerly loaded `ffi_probe`, locking the native binary before
Maturin rebuilt it. Native imports are now deferred until queue construction
or binary-identity inspection. Queue construction remains outside operation
timers. The benchmark test suite includes a fresh-interpreter regression test.

`fifo-attempt-1/` preserves the DLL-lock failure. `fifo-attempt-2/` preserves
the subsequent metadata-import failure. `fifo-quick-success/` is the successful
run after both were corrected; the failed attempts are not successful trials.
`fifo-windows-validation/` contains build/test/runner logs and the final check.
`linux/` contains the updated syntax, dry-run and complete-test records.

`manifest.json` checksums all files except itself. Absolute paths in raw
metadata describe the validation machines, rather than portable defaults.
For commands and scope, see [Reproducing results](../../../../docs/REPRODUCING-RESULTS.md)
and [Merge readiness](../../../../docs/MAIN-MERGE-READINESS.md).
