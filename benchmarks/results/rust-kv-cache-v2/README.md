# Rust KV-cache V2 CPU experiments

The primary comparisons use these eight separate process runs:

- `final-v1-pool-1`, `final-v1-pool-2`
- `final-v2-pool-1`, `final-v2-pool-2`
- `final-v1-manager-1`, `final-v1-manager-2`
- `final-v2-manager-1`, `final-v2-manager-2`

Each has `raw.csv`, `summary.csv`, and `environment.json`. All use release
extensions, two warm-ups, nine measured trials, and sizes 1, 4, 8, 32, 128.
The V2 result-directory Git attribute preserves artifact bytes across operating
systems, so evidence checksums survive newline conversion on checkout.
Pool cases use 1,000 iterations; manager cases use 300 workflows with two decode
steps. Source/binary hashes distinguish the actual implementations. The V1
extension and checkout were read without changing them.

The earlier `matched-v1-*` and `iteration1-*` datasets document the optimization
process; they are not pooled into the final comparisons. The `*-profile-*`
JSON files contain diagnostic cProfile call counts and instrumented timings,
which must not be treated as performance trials.

`comparison-pool/` and `comparison-manager/` contain derived CSV, JSON, and
Markdown. Each central time is the median of process medians. Per-process
quartiles and ranges remain labeled. No confidence intervals or significance
claims are inferred. The unmeasured V1 eviction phase is listed explicitly.
Regressions remain in the comparisons.

These are Windows/Python 3.14 limited source-harness measurements of actual
cache-manager/pool method definitions with prepared hashes. They do not measure
normal package imports, real request hashing, model inference, or GPU idle
time. Normal Linux/GPU validation is recorded separately under `validation/`.
Use the [report](../../../docs/rust-kv-cache-v2-report.md) for interpretation
and [Victor's guide](../../../docs/VICTOR-RUST-KV-V2-MORNING.md) for inference.

From the project root, choose new output names for another V2 run:

```bash
python -B rust_kv_cache/benchmark_pool.py --source-harness --iterations 1000 \
    --batches 1 4 8 32 128 --warmups 2 --trials 9 --seed 263 \
    --output benchmarks/results/rust-kv-cache-v2/pool-NEW
python -B rust_kv_cache/benchmark_manager.py --source-harness --iterations 300 \
    --blocks 1 4 8 32 128 --decode-steps 2 --warmups 2 --trials 9 --seed 263 \
    --output benchmarks/results/rust-kv-cache-v2/manager-NEW
```

Repeat in a separate process with seed 264 and a new directory. To rerun V1,
use its preserved checkout and release extension with the same arguments and
absolute output paths outside that checkout. Keep each version's native
extension isolated. Do not reuse an already loaded module across versions.

Recreate the saved manager comparison into a new directory:

```bash
python -B rust_kv_cache/summarize_v2.py --kind manager \
    --v1 benchmarks/results/rust-kv-cache-v2/final-v1-manager-1 \
    --v1 benchmarks/results/rust-kv-cache-v2/final-v1-manager-2 \
    --v2 benchmarks/results/rust-kv-cache-v2/final-v2-manager-1 \
    --v2 benchmarks/results/rust-kv-cache-v2/final-v2-manager-2 \
    --output benchmarks/results/rust-kv-cache-v2/comparison-manager-NEW
```

For pool results use `--kind pool` and the four corresponding pool directories.
These files have a different schema from Victor's HTTP workload CSVs and must
not be supplied to the existing Grafana workload loader.
