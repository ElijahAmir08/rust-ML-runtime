# Final project demonstration

This is a 90–120-second walkthrough for a Windows presenter. It runs the CPU
manager benchmark without CUDA, PyTorch, or a full vLLM installation. The
submodule's source files and a release `_rust_kv_cache` extension are required.

## Before recording

Follow [Reproducing the results](REPRODUCING-RESULTS.md) to obtain the complete
checkout and build both the extension and `demo-kv` in a Python 3.12 virtual
environment. From the project root in PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -c "import sys, _rust_kv_cache as m; print(sys.executable); print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)"
demo-kv --help
```

Expect `0.2.0 2 release`. If a previous PowerShell function named `demo-kv`
still shadows the installed command, use the explicit executable:

```powershell
.\.venv\Scripts\demo-kv.exe
```

The portable alternative from the project root is:

```powershell
python scripts/demo_kv.py
```

Run one rehearsal before recording to confirm the environment, output, and
terminal font size. Every demo creates a separate results directory. Close
heavy background jobs for a more stable live run, but do not expect its three
short measured trials to reproduce historical ratios exactly.

Open these files in the editor before recording:

| File | What to show |
| --- | --- |
| `vllm/vllm/v1/core/kv_cache_coordinator.py` | `KVCacheCoordinator.__init__()`: `python` versus `rust` construction |
| `vllm/vllm/v1/core/rust_block_pool.py` | `RustBlockPool.__init__()` and `get_new_blocks()`: persistent native owner and stable Python block views |
| `rust_kv_cache/src/lib.rs` | `NativeBlockPool`, `get_one_block()`, and `count_evictable()` |
| `vllm/vllm/v1/core/single_type_kv_cache_manager.py` | `get_num_blocks_to_allocate()`: one batch count instead of per-block property calls |
| `benchmarks/results/rust-kv-cache-v2/validation/gpu-local/published-tools/published-rust.json` | Saved CUDA correctness result: constructed pool, token equivalence, and released blocks |

These are source-inspection steps. Do not import the full vLLM package on the
Windows CPU-demo environment. The CPU benchmark loads its limited source
harness and verifies both actual pool implementations itself.

## During recording

| Time | Action and suggested explanation |
| --- | --- |
| 0–15 s | State the question: “We investigated when moving CPU-side work from Python into Rust helps, and whether that work could matter for LLM inference. Our first FIFO experiments showed that fine-grained PyO3 calls can lose to Python's C-backed deque.” |
| 15–35 s | Show the coordinator's backend branch, then `RustBlockPool._native`. “Python remains the default. Selecting Rust replaces the pool's bookkeeping. The scheduler, request mappings, and GPU tensors remain in vLLM.” |
| 35–55 s | Show `NativeBlockPool` and the batch count in `get_num_blocks_to_allocate()`. “Rust keeps persistent counts, hashes, and free-list state. V2 removed per-block reference-count calls: the profiled warm 128-block workflow fell from about 139 native calls to 11.” |
| 55–85 s | Run `demo-kv`. Explain the printed cold/warm rows and read the live values. “Each block represents 16 tokens. These are complete CPU manager workflows, including two decode allocation steps and PyO3 overhead. A Python/Rust ratio above one means Rust took less time in this run.” |
| 85–105 s | Show the saved CUDA JSON's `cross_backend_equivalence`, `num_cached_tokens`, `pool.pool_class`, and `final_free_blocks`. “A separate tiny random Qwen2 model completed real CUDA inference on an RTX 2080 Ti. Python and Rust produced matching token IDs, reused prefixes, and released their blocks.” |
| 105–120 s | State the limit: “The live demo measures CPU bookkeeping. The saved GPU run checks correctness in a restricted configuration. Neither establishes a V100/Qwen2.5-7B serving speedup. The repository includes the matched serving and Grafana procedure for that next measurement.” |

`demo-kv` runs both backends itself; setting `VLLM_KV_CACHE_BACKEND` in the
terminal is unnecessary for this comparison. The environment variable shown in
the source controls actual vLLM construction in the supported inference setup.

Use the live output even if a short run shows a regression or substantial
variability. The demonstration validates the execution path, rather than
guaranteeing a speedup. For the larger repeated experiments and saved results,
point to the [V2 report](rust-kv-cache-v2-report.md).

The saved CUDA JSON is historical evidence, not a model being run during this
Windows demonstration. A reader can inspect the paired
[`published-python.json`](../benchmarks/results/rust-kv-cache-v2/validation/gpu-local/published-tools/published-python.json),
[`published-rust.json`](../benchmarks/results/rust-kv-cache-v2/validation/gpu-local/published-tools/published-rust.json),
and [validation manifest](../benchmarks/results/rust-kv-cache-v2/validation/gpu-local/manifest.json).
The [Victor handoff](VICTOR-RUST-KV-V2-MORNING.md) covers the supported Linux
GPU environment, model checks, HTTP workloads, and Grafana comparison.
