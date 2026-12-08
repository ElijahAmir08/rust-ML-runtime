# rust-ML-runtime

Disclaimer from Victor: Much of my code is generated via Claude. However, I verify it myself.


**Team:** Elijah-Amir Hodges and Victor Nardi
UCSB CMPSC 263 Runtime Systems project investigating Rust/Python interoperability with vLLM

## Research Question

Can moving related CPU-side bookkeeping into Rust improve the runtime after
including Python/Rust conversion costs?

## Rust KV-cache prototype

The V2 review branch is
[`codex/rust-kv-cache-manager-v2`](https://github.com/ElijahAmir08/rust-ML-runtime/tree/codex/rust-kv-cache-manager-v2).
Start with [Victor's V2 morning guide](docs/VICTOR-RUST-KV-V2-MORNING.md) for
the release build, correctness gates, matching serving runs, and Grafana.
The [V2 report](docs/rust-kv-cache-v2-report.md) explains the optimizations,
measured CPU comparisons, and remaining inference validation.
Its pinned vLLM source is on the same repository's
`codex/vllm-rust-kv-cache-manager-v2` companion branch. Python is the default;
Rust is selected with `VLLM_KV_CACHE_BACKEND=rust`.

### V1 history

An optional Rust-backed block pool is integrated into the pinned vLLM source.
Python remains the default. The implementation has local CPU correctness and
benchmark coverage; normal vLLM tests and V100 inference remain unverified.
See the [integration report](docs/rust-kv-cache-integration-report.md) and
[build/test guide](rust_kv_cache/README.md) for scope, results, and reproduction.
For GitHub review, use the parent branch
[`codex/rust-kv-cache-manager`](https://github.com/ElijahAmir08/rust-ML-runtime/tree/codex/rust-kv-cache-manager).
Its pinned vLLM submodule uses the independent vLLM history on the same
repository's [`codex/vllm-rust-kv-cache-manager`](https://github.com/ElijahAmir08/rust-ML-runtime/tree/codex/vllm-rust-kv-cache-manager)
companion branch. The two branches have different root directory trees; do not
merge the companion branch into the parent project.

The [Victor quickstart](docs/victor-rust-kv-quickstart.md) gives the checkout,
GPU validation, workload, and Grafana steps. The
[December 7 partner package](handoff/rust-kv-cache/README.md) remains available
as a historical offline snapshot; it predates the December 8 publication merge.

