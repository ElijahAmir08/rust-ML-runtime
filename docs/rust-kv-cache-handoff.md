# Rust KV-cache review handoff

> Historical V1 instructions. For current setup use [Reproducing results](REPRODUCING-RESULTS.md); for GPU/serving use [Victor's V2 guide](VICTOR-RUST-KV-V2-MORNING.md).

Use parent review branch `codex/rust-kv-cache-manager`. Its `vllm/` submodule
records commit `5fa5d20152deb8ef97cb066e54ed74348eba9d0a` from companion branch
`codex/vllm-rust-kv-cache-manager` in the same GitHub repository:

```text
https://github.com/ElijahAmir08/rust-ML-runtime.git
```

These are two independent Git histories with different root directory trees.
The parent branch contains the class project; the companion branch contains
the vLLM tree. Do not merge the companion branch into the parent project.
Publishing rights to Victor's fork were unavailable, so the existing class
repository hosts the companion history without creating another repository
or fork. The companion commit was pushed there on December 8.

Victor should follow the [partner quickstart](victor-rust-kv-quickstart.md) for
the safe existing-checkout procedure, Linux build, tests, Slurm, local GPU, and
Grafana commands. Keep the working CUDA/PyTorch installation and its ignored
vLLM build artifacts. A fresh source clone does not supply those artifacts.

## Source history

| Stage | Parent project | vLLM |
| --- | --- | --- |
| Original development base | `edb037312f9e828a958ba0eb111db4f90ec62ef4` | `a26e8dc7ff2111a005144d775ecf9cebf56c45b2` |
| First Rust implementation | `97922ced770782bd1d9afbf35c192e3a6dee0ce2` | `374fdcd41cd38ff73b3406ee3305cc189bc4f075` |
| December 8 review preparation | Started at `finalizing-report` commit `7384c64`, merging the complete feature through `85b00a0` | `5fa5d20152deb8ef97cb066e54ed74348eba9d0a`, merging Rust work and Victor's metrics commit `6257033` |

The review changes are on separate branches; `main` and `finalizing-report`
were not reset or merged into. The December 7 measured datasets and their
source/binary hashes remain unchanged. They describe the recorded implementation
versions, rather than a new performance measurement of the publication merge.

## Retrieve the review source

For a separate source-only review checkout, choose a new destination directory:

```bash
git clone --single-branch --branch codex/rust-kv-cache-manager \
    --recurse-submodules https://github.com/ElijahAmir08/rust-ML-runtime.git \
    rust-ML-runtime-rust-kv-review
cd rust-ML-runtime-rust-kv-review
git submodule status
git -C vllm rev-parse HEAD
git ls-tree HEAD vllm
```

The submodule HEAD and parent gitlink must both identify
`5fa5d20152deb8ef97cb066e54ed74348eba9d0a`. The companion branch carries vLLM's
history, so retrieval is larger than the small parent project alone. The
quickstart provides a shallow source-clone alternative and the safer workflow
for Victor's existing GPU installation.

Use `submodule update --init --recursive` for the recorded pin. Avoid
`submodule update --remote`, which follows a tracking branch instead of the
parent's recorded commit. Source retrieval does not establish that normal
imports, CUDA artifacts, tests, or inference work on the receiving machine.

## Validation and remaining work

Start with the [integration report](rust-kv-cache-integration-report.md) and
[build/test guide](../rust_kv_cache/README.md). The six primary CPU datasets and
test records are under
[`benchmarks/results/rust-kv-cache`](../benchmarks/results/rust-kv-cache/).

Recorded December 7 checks passed: 15 Rust tests, 46 limited CPU source-harness
checks, and 44 legacy FIFO checks. After the December 8 vLLM merge, the 15 Rust
tests and 46 limited CPU checks were rerun and passed, and Ruff passed. These
reruns are not additional distinct test groups. Normal vLLM package tests and
V100 inference remain unverified; the source harness does not replace them.

Local commits retain AI-assistance attribution. Installed-tool offline hooks ran
Ruff checks and formatting; the full upstream pre-commit/mypy suite was not run.
Rust formatting and Clippy were checked separately. Team review and target
environment validation are still needed before merge or submission claims.

Normal vLLM collection on the Windows/Python 3.14 host stopped at missing `gguf`.
Its network-backed installation was blocked by automatic approval review during
the earlier local session. No workaround was attempted. A supported platform,
Python version, existing CUDA/PyTorch environment, and V100 testing remain
necessary; installing one dependency alone would not establish compatibility.

## Historical offline package

The [December 7 ZIP](../handoff/rust-kv-cache/README.md) is preserved unchanged.
Its parent payload is `382c1b5a1ac831f01a865ea4621b556ae9f4d919` and its vLLM
payload is `374fdcd41cd38ff73b3406ee3305cc189bc4f075`. Its manifest records those
creation-time commits, not the latest review branch tip.

The bundles remain useful for reproducing that earlier snapshot. They do not
contain the December 8 merge with Victor's newer metrics work or the later
GitHub checkout instructions. Follow the current quickstart for the review
branches. Do not overwrite the old ZIP or measured results to make their
metadata appear current.
