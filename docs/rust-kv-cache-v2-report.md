# Rust KV-cache V2: implementation and measured CPU results

**Project:** Analyzing Rust and vLLM for Inference Optimization

**Team:** Elijah-Amir Hodges and Victor Nardi

**Course:** UCSB CMPSC 263, Chandra Krintz

**Date:** December 8, 2026

V2 reduces the cost of the existing Rust block pool's Python interface. It
retains Python's scheduler, request mappings, and higher-level cache manager.
Rust continues to own block metadata, reference counts, free-list order, and
prefix-cache lookup state. Python remains the default backend.

The final CPU comparisons show a smaller improvement for one-block manager
workflows and a larger improvement for long shared prefixes. These are measured
CPU bookkeeping results. They do not establish a V100 inference speedup.

For the executable handoff, use [Victor's morning guide](VICTOR-RUST-KV-V2-MORNING.md).
The [original report](rust-kv-cache-integration-report.md) records V1.

## What changed and why

The V1 profile of a warm 128-block request workflow showed about 139 native
calls. Of these, 128 read individual block reference counts from Rust while
Python calculated how many cached blocks would consume free capacity. The
native pool already had a batch count operation, but this manager path did not
use it. V2 connects that operation to the capacity check. The final profile
shows about 11 calls for the same complete workflow.

The one-block workflow still makes about 11 calls. Its improvement comes from
less work around those calls: scalar allocation, touch, release, hash insertion,
and lookup avoid constructing temporary batch vectors and nested result lists.
The adapter keeps the canonical Python block objects; it does not create new
block views for each allocation.

The second optimization iteration changes prefix lookup for ordinary Python
lists. Rust borrows each visited `bytes` hash directly from the list and stops
at the first miss. It reuses a packed-key buffer instead of copying the entire
candidate hash list and allocating a key for every lookup. A one-block lookup
keeps the scalar path. Other sequence types retain the general path so custom
indexing behavior is respected. Eviction also moves its owned hash buffer
instead of cloning and immediately dropping a copy.
Packing a visited hash with its group ID still copies bytes into the reusable
key buffer; the interface work is reduced, rather than eliminated.

Both iterations were tested before further measurement. The first iteration's
results remain under `iteration1-*`; the original matched V1 measurements are
also retained. The final comparisons use the eight `final-v1-*` and
`final-v2-*` process runs, rather than mixing those earlier experiments into
the final summaries.

Correctness still includes allocation order, null-block behavior, shared
references, duplicate-hash lookup order, cache eviction and reset, and rejection
of invalid inputs before partial mutation. The constructor requires native API
2 and the final borrowed-prefix method, making an old release binary an
explicit setup error.

## Experimental setup

The final Windows CPU runs use the same Python 3.14.3 host and release native
builds for both versions. Each version has two separate pool runs and two
separate manager runs. Within each process, Python and Rust trial order is
shuffled. Seeds 263 and 264, two warm-up trials, and nine measured trials are
used. Heavy Linux dependency installation was paused during these final runs.

Pool cases use 1,000 iterations at sizes 1, 4, 8, 32, and 128. Manager cases use
300 complete request workflows at those prompt-block counts, with two decode
steps per request. Both use a 4,097-block pool with block 0 reserved and a
16-token block size. The manager cases cover cold requests and reuse of a
seeded shared prefix. They execute one active request at a time.

Timers include Python-facing calls, PyO3 conversion, native bookkeeping, and
intermediate object destruction. Fixture generation, precomputed hashes,
construction, validation, and warm-prefix preparation are outside timing.
Cyclic garbage collection is temporarily disabled; reference counting remains
active. Complete outputs and pool states are compared outside timers.

These runs use the limited source harness, executing the checked-out Python
manager/coordinator/pool definitions with lightweight prehashed requests.
Python 3.14 is not a supported normal vLLM runtime for this revision. The CPU
measurements do not cover normal imports, production request hashing, tensors,
model execution, GPU scheduling, or the HTTP serving path.

Every process saves raw samples, summaries, parameters, source hashes, and the
actual native binary path and SHA-256. V2 also records checkout revisions and
native API/version metadata. V1 and V2 have intentionally different source and
binary hashes. The original V1 checkout and extension were read without
modifying them.

## Complete manager workflows

Times below are microseconds per complete request workflow. Each central value
is the median of the two process medians. Trials are not pooled. The separate
Python columns expose drift in the control measurements.

| Workflow | Prompt blocks | Python V1 | Rust V1 | Python V2 | Rust V2 | Python V2 / Rust V2 | Rust V1 / Rust V2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 1 | 27.07 | 25.91 | 28.73 | 24.75 | 1.16x | 1.05x |
| Warm shared prefix | 1 | 25.93 | 25.51 | 26.49 | 24.24 | 1.09x | 1.05x |
| Warm shared prefix | 4 | 30.78 | 29.81 | 32.59 | 26.06 | 1.25x | 1.14x |
| Warm shared prefix | 8 | 36.72 | 34.59 | 36.83 | 29.21 | 1.26x | 1.18x |
| Warm shared prefix | 32 | 66.41 | 56.17 | 69.36 | 45.56 | 1.52x | 1.23x |
| Warm shared prefix | 128 | 190.92 | 144.31 | 184.56 | 103.69 | 1.78x | 1.39x |
| Cold | 128 | 193.74 | 163.01 | 192.42 | 160.58 | 1.20x | 1.02x |

The one-block warm Python/Rust ratio was 1.06x in one V2 process and 1.13x in
the other. Its cross-version central Rust ratio is about 1.05x. This is a
modest local improvement with visible variability, not proof of a stable
production latency reduction. The cold 128-block cross-version difference is
also small. All ten complete-workflow central Rust V2 medians were below both
Rust V1 and their matched Python V2 controls.

The [full manager comparison](../benchmarks/results/rust-kv-cache-v2/comparison-manager/comparison.md)
includes every size, each process's median and Q1-Q3, process-median ranges,
and ratio ranges. These descriptive ranges are not confidence intervals or
significance tests. The runs are separate processes, not paired experiments.

## Component results and tradeoffs

| Case | Python V2 / Rust V2 | Rust V1 / Rust V2 |
| --- | ---: | ---: |
| Allocate one block | 2.56x | 1.59x |
| Touch one block | 1.10x | 1.68x |
| Lookup one cached hash | 1.49x | 1.52x |
| Allocate/cache/free one-block cycle | 2.25x | 1.81x |
| Scan a 128-block fully cached prefix | 9.66x | 3.00x |
| Allocate 128 blocks | 2.92x | 0.92x |
| Free four blocks | 1.08x | 0.88x |

V2 does not improve every individual operation. The central 128-block
allocation time was about 9% higher than V1, and freeing four blocks was about
13% higher. Smaller differences occur in other batch cases. Those regressions
remain visible in the [full pool comparison](../benchmarks/results/rust-kv-cache-v2/comparison-pool/comparison.md).
The coherent manager workflows improved despite these component tradeoffs.

The 128-block all-hit scan takes approximately 9.19 microseconds with V2,
27.61 with V1, and 88.78 with the matched Python V2 pool. The component CSV
normalizes by configured input blocks; multiply by 128 to obtain that complete
scan time. A first-miss scan can stop after one hash, so its per-input-block
normalization must not be mistaken for 128 completed lookups.

V2 adds an explicit eviction phase. Its Python/Rust comparison is saved in
the final pool runs. The V1 driver did not measure that phase separately; the
cross-version summary marks it missing instead of inventing a V1 result.

## Integration and validation

The release extension builds on Windows/Python 3.14 and Linux/Python 3.12.
Native correctness, CPU harness, orchestration, and normal-package outcomes
are recorded under [validation](../benchmarks/results/rust-kv-cache-v2/validation/).
The source harness is a separate test scope from normal package tests.
Real V100 inference and Qwen2.5-7B serving still require Victor's environment.

The completed normal-import checks passed 86 test executions with no skips or
failures: 18 new integration cases, 49 original Python prefix-cache cases,
seven original Python block/free-list cases, and 12 supported original manager
cases using an attested Rust pool. Unsupported Rust configurations were not
included in that last subset. The original Python suite retains their coverage.

Real CUDA inference was also verified locally using a tiny, randomly
initialized Qwen2 model on an RTX 2080 Ti, Ubuntu WSL2, Python 3.12.3,
PyTorch 2.10.0+cu129, and the exact base-commit vLLM wheel. Both backends
produced identical greedy token IDs, reused 32 prefix tokens on repeated
requests, and returned all 63 usable blocks to a fixed 64-block pool. The
published `gpu_correctness_smoke.py` and the actual `benchmark_inference.py`
Python/Rust commands both passed. Their records are under
[`validation/gpu-local`](../benchmarks/results/rust-kv-cache-v2/validation/gpu-local/).

This is an actual model forward/decode and interface correctness result.
The weights are random, the model is small, and no pretrained model was
downloaded. Saved driver timings are executable-validation evidence,
not a Qwen2.5-7B or V100 performance experiment. HTTP serving, the full
scheduler sweep, Grafana ingestion of target results, and target GPU idle
analysis remain for Victor. Local compiler/header and launcher-link issues
were resolved within isolated V2 dependencies; no global CUDA/PyTorch upgrade
or GPU-kernel source change was made.

The backend remains `VLLM_KV_CACHE_BACKEND=python` or `rust`. Unsupported Rust
configurations fail explicitly. The supported scope remains one plain
full-attention group without speculative decoding, connectors, context
parallelism, cache events, or optional residency metrics.

The new comparison helper first verifies normal imports and the native binary,
runs native and normal package tests, and then compares exact output token IDs
from separate Python/Rust inference processes. Only afterward does it run the
existing HTTP smoke and optional scheduler sweep.

Each actual serving pool can write an opt-in startup record with its pool
class, source/revisions, native binary identity, process ID, and configuration.
The helper uses fresh directories and supplies that environment variable only
to serving subprocesses. A preflight-created pool cannot stand in for the real
server. No timing hook is added to the per-request path for this evidence.

Victor's CSV schemas, configurations, dashboards, and historical results are
preserved. The existing runner has one compatibility fix: missing Git during
provenance collection no longer aborts a local run. GPU timelines remain a
separate profiling exercise; Grafana does not gain a CPU-time or GPU-idle
measurement merely because the backend was changed.
An LF line-ending policy also keeps Bash and Slurm scripts runnable from a
Windows checkout used through WSL. The real Git-less runner integration test
passes on Linux.

## What this means for vLLM

The stronger result is that coherent Rust bookkeeping can improve the actual
Python manager path when enough work stays behind one interface call. The
reference-count batch and borrowed prefix scan make that boundary more useful.
Moving metadata into Rust alone did not guarantee an advantage in V1's small
case; V2 still needs careful handling of the scalar path.

The short-request manager benefit is much smaller than the all-hit prefix
microbenchmark benefit. Victor's random-token HTTP workload usually has little
prefix reuse, so the 9.66x scan result may contribute little there. GPU tensor
work, tokenization, request hashing, scheduling decisions, transport, and
overlap between CPU and GPU remain outside this component result.

The decisive next evidence is a matched real-model run: correct outputs and
backend proof first, then success counts, TTFT, ITL/TPOT, throughput, queueing,
and CPU/CUDA traces. A faster CPU pool improves end-to-end performance only
when that work delays useful GPU execution. Overlapped work can get faster
without changing observed latency.

## Reproduction and branch isolation

Use the [morning guide](VICTOR-RUST-KV-V2-MORNING.md) for exact commands. The
`summarize_v2.py` utility validates matching platform, Python, workload
parameters, release builds, and saved correctness outcomes. It compares common
cases, retains labeled process medians and trial quartiles, and refuses to
overwrite inputs or output directories.

Development uses `codex/rust-kv-cache-manager-v2` and
`codex/vllm-rust-kv-cache-manager-v2`, starting from the corresponding V1
branches. V1 and every non-Codex branch remain unchanged. The tracked
`rust_kv_cache/v2-source-revisions.json` records the final child pin; the parent
Git tree also records it. The original experiments and saved V1 data were not
overwritten. Publication is restricted to the two new V2 refs, with the child
published before the parent.
