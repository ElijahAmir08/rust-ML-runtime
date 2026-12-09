# Finalization reproduction checks: Linux Python 3.12

A fresh isolated Ubuntu WSL environment used Python 3.12.3, Maturin 1.16.0,
and an isolated Zig 0.14.1 linker because the host has no system C compiler.
Existing V2 and GPU environments were not modified.

Passed:

- Release develop installation; native metadata `0.2.0`, API `2`, `release`.
- Installed `demo-kv --help` without CUDA.
- Installed and portable quick demos from an unrelated working directory.
- All 16 launcher tests.
- Complete Python suite: all 103 passed, no skips, including the real Bash
  runner test that skips on Windows.
- Both quick outputs: 32 raw rows/eight summaries, exact quick arguments,
  actual Python/Rust pool classes, and verified native binary SHA-256.

`commands.json` records command lines, working directories and exit statuses;
`logs/` retains the actual tool output; `validation.json` records data checks.
`installed-results/` and `portable-results/` contain the measured files.
`manifest.json` checksums this evidence, excluding itself.

The initial unactivated build detected the source checkout's Windows venv.
Explicitly selecting the new Linux `VIRTUAL_ENV` resolved that setup error.
The successful build used `maturin develop --uv`; its venv has no pip.
This is the uv variant documented in the reproduction guide, not a transfer
of a Windows extension to Linux.

These are quick CPU source-harness reproduction checks. No normal-package,
GPU or target V100 serving test was added to this finalization run. The prior
V2 correctness evidence is preserved separately. Do not interpret these short
timings as a new performance study.
