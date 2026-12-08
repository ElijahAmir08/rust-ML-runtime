# Validation evidence

These records separate native tests, the limited Windows source harness, and
tests using normal vLLM imports in a supported Linux Python environment.

| Record | Result | Scope |
| --- | --- | --- |
| `native-rust-final.txt` | 20 passed | Native block/free-list/hash/reference-count behavior. |
| `linux-native-rust-final.txt` | 20 passed | Same native tests with Python 3.12 on Linux. A private linker search path exposes the existing versioned Python shared library; no global package install was made. |
| `clippy-final.txt` | Passed | Rust lint checks. |
| `windows-python-complete.txt` | 87 run, 1 skipped | Final local harness, startup evidence, comparison-helper and analysis checks. The skipped Bash case runs on Linux below. |
| `linux-orchestration-final.txt` | 29 passed | Includes the real Bash runner test with Git unavailable. |
| `normal-linux/run/normal-tests.xml` | 18 passed | Normal imports, actual Request hashing/decode updates, Python/Rust manager comparisons, backend restrictions, and pool attestation. |
| `normal-linux/run/original-tests/python-original-prefix.xml` | 49 passed | Complete unchanged original prefix-cache module using the default Python backend. |
| `normal-linux/run/original-tests/python-original-free-queue.xml` | 7 passed | Unchanged original Python block and free-list tests. |
| `normal-linux/run/original-tests/rust-original-supported-manager.xml` | 12 passed | Eleven unchanged supported manager test functions, including two hash-function variants. |

The normal Linux runs passed **86 test executions with no skips, failures, or
errors**. They ran on Ubuntu WSL2, CPython 3.12.3, and Torch 2.10.0+cu129. These
tests exercise CPU-side metadata management; having a CUDA-enabled environment
does not turn them into GPU inference tests.

The Rust subset includes prefill, decode, freeing/reuse, eviction, cached-hash
cleanup, preserving computed blocks during allocation, caching disabled,
multimodal hash keys, cache salting, insufficient capacity, reset, and disabled
prefix statistics. Its twelve saved pool attestations identify actual
`RustBlockPool` instances and API 2 release `NativeBlockPool` owners, with loaded
binary hashes and runtime source hashes. The recorded runtime source hashes
matched the checkout when this evidence was copied. The exact selected node
IDs and exclusions are in `normal-linux/manifest.json`; the selection helper is
saved under `normal-linux/source-helpers/`.

Hybrid/multigroup configurations, EAGLE, events, metrics collectors, mismatched
hash/attention block sizes, and foreign-block fixtures are excluded from the
Rust subset. Some are covered by the original Python baseline; those passes do
not establish Rust support for them.

`normal-linux/setup-provenance/` records the official wheel built for base
commit `a26e8dc7ff2111a005144d775ecf9cebf56c45b2`, its SHA-256, generated compiled
artifact hashes, installed dependencies, and a successful actual CUDA tensor
operation on an RTX 2080 Ti. No pretrained model was downloaded.

The copied end-to-end helper run still has **exit code 1**: after the passing
model-free tests, the tiny random-model forward failed because Python headers
were missing for a Triton launcher build. That original failure log and status
are preserved. This record makes no successful GPU model inference, V100,
Qwen2.5-7B, inference speedup, or GPU idle-time claim. Any later GPU correctness
evidence must be identified separately.

## Completed local CUDA evidence

`gpu-local/` is the later successful check. Its `manifest.json` verifies six
successful CLI commands: normal-import preflights for both backends, the
published tiny-model helper for both backends, and the actual offline inference
benchmark driver for both backends. All used the real modified vLLM source,
PyTorch CUDA execution, and the release API 2 native extension.

The tiny RANDOM Qwen2 model produced identical greedy token IDs across the
backends, reused 32 cached prefix tokens on repeated requests, and returned
all 63 non-null blocks. Driver outputs also passed exact token-ID comparison.
The records include source/native hashes, revisions, configuration, and raw
outputs. Model weights, compiled libraries, and environments are not bundled.

This local RTX 2080 Ti correctness/CLI validation is not a V100/7B serving
experiment or an inference speedup result. The earlier setup and forward
failures above remain preserved; their statuses have not been rewritten.
