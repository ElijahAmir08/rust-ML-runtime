# Known issue: 4 runs with leftover prefix-cache hits

Four runs in this experiment reused KV cache left over from the run before them, so they did less prefill
work than a clean run would. They were kept as is, not rerun. Every other pd_v1 run has a 0% prefix-cache
hit rate.

| scenario | rate (req/s) | rep | seed | prefix-cache hit rate | TTFT p50 (ms) |
|---|---|---|---|---|---|
| kv_cache | 0.2 | 0 | 0 | 21.0% | 2807 |
| kv_cache | 0.2 | 1 | 1 | 18.0% | 2790 |
| kv_cache | 0.2 | 2 | 2 | 0% (clean) | 3448 |
| baseline | 1.0 | 0 | 0 | 1.2% | 1640 |
| baseline | 1.0 | 1 | 1 | 0% (clean) | 1281 |
| baseline | 1.0 | 2 | 2 | 4.0% | 3661 |

**Effect:** kv_cache at 0.2 req/s looks optimistic. The two affected reps have a TTFT p50 about 19% lower
than the clean rep (about 2.8 s vs 3.45 s). For baseline at 1.0 req/s the hits are small (1–4%) and rep-to-rep
variation is larger than any effect, so treat it as unaffected.

**Cause:** every rate uses the same seed, so request i of each run starts with the same prompt tokens.
workload_sim wipes the prefix cache before each run (`POST /reset_prefix_cache`), but in P/D the prefill
server often refuses the wipe: blocks of the last requests are still held waiting for the decode server's
"transfer done" message. That message is only processed while the engine is stepping, and it is idle between
runs. vLLM logs "Failed to reset prefix cache" (18–21 times per scenario in `*/prefill.log`) but still answers
200. A refused wipe only matters when the previous run was small enough that request i's blocks were still
cached. That is why the affected runs come right after the smallest rate (kv_cache 0.1, baseline 0.5).
The scheduler and replay runs are unaffected.

**Possible fix (not done):** before the wipe, send a tiny request (`max_tokens=1`) to the prefill and decode
servers, so they process the pending messages and release the blocks. Then rerun these 4 runs and merge
them with `bench/merge_rerun.py`. Single-GPU and dp2 experiments never refused a wipe and are clean.
