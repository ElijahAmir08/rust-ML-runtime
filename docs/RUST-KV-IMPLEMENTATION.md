# Rust KV-cache implementation

The project replaces vLLM's CPU-side `BlockPool` bookkeeping with a persistent
Rust object, accessed through PyO3. The scheduler, `KVCacheManager`, and request
mappings remain in Python; vLLM continues to own GPU attention and tensor
storage. This is a Rust-backed pool integration, rather than a complete Rust
cache manager.

Use [Reproducing the results](REPRODUCING-RESULTS.md) to build and run it. The
[V2 report](rust-kv-cache-v2-report.md) contains the measured results and their
limitations.

## GPU cache data and CPU bookkeeping

During transformer inference, attention uses key and value tensors associated
with previously processed tokens. Keeping those tensors in the GPU KV cache
avoids recomputing them at every decoding step. vLLM organizes their storage
into blocks, each containing space for a configured number of tokens.

The CPU must track which blocks exist, which requests use them, which blocks
can be allocated, and which previously computed prefixes remain reusable.
Those decisions manipulate IDs, reference counts, hashes, and lists; they do
not perform attention or store the key/value tensors themselves.

Our Rust object stores this metadata. Allocating a Rust block means assigning
an existing block ID to a request. It does not allocate a GPU tensor through
Rust, copy token tensors across PyO3, or replace a GPU kernel.

## Where the implementation fits

Paths below start at the project root. The first `vllm/` is the Git submodule;
the second is its Python package.

| Layer | Responsibility | Source |
| --- | --- | --- |
| `Scheduler` | Chooses requests and token work; requests cache space and frees completed requests | [`scheduler.py`](../vllm/vllm/v1/core/sched/scheduler.py) |
| `KVCacheManager` | Finds reusable computed blocks, checks capacity, allocates slots, and releases request storage | [`kv_cache_manager.py`](../vllm/vllm/v1/core/kv_cache_manager.py#L106) |
| `KVCacheCoordinator` | Constructs the selected pool and coordinates cache groups | [`kv_cache_coordinator.py`](../vllm/vllm/v1/core/kv_cache_coordinator.py#L29) |
| `SingleTypeKVCacheManager` | Tracks request-to-block lists and applies the attention type's allocation rules | [`single_type_kv_cache_manager.py`](../vllm/vllm/v1/core/single_type_kv_cache_manager.py#L28) |
| Original `BlockPool` | Python implementation of allocation, reference counts, free blocks, and prefix lookup | [`block_pool.py`](../vllm/vllm/v1/core/block_pool.py) |
| `RustBlockPool` | Preserves the Python pool interface and converts between block views and native IDs | [`rust_block_pool.py`](../vllm/vllm/v1/core/rust_block_pool.py#L170) |
| `NativeBlockPool` | Owns Rust block metadata, free-list links, and the prefix-cache map | [`rust_kv_cache/src/lib.rs`](../rust_kv_cache/src/lib.rs#L139) |

A typical allocation follows this path:

```text
Scheduler.schedule()
  -> KVCacheManager.get_computed_blocks(request)
     -> UnitaryKVCacheCoordinator.find_longest_cache_hit(...)
        -> RustBlockPool.find_cached_prefix(...)
           -> NativeBlockPool.cached_prefix_bytes(...)
  -> KVCacheManager.allocate_slots(...)
     -> coordinator capacity and allocation methods
        -> SingleTypeKVCacheManager
           -> RustBlockPool.count_evictable(), touch(), get_new_blocks()
              -> NativeBlockPool methods
  -> KVCacheManager.free(request)
     -> coordinator.free(request_id)
        -> SingleTypeKVCacheManager.free(request_id)
           -> RustBlockPool.free_blocks(...)
```

This shows the Rust path for an ordinary multi-block prefix list. A single
block uses scalar native methods, and a cache miss can stop prefix lookup
immediately. `KVCacheManager.allocate_slots()` can return `None` if capacity
is insufficient; the scheduler still decides what to do next.

`KVCacheManager.get_computed_blocks()` limits reusable tokens to
`request.num_tokens - 1`. Even a fully cached prompt needs its last token
recomputed to produce logits. The Rust path receives that same limit from
Python and preserves the block alignment rule.

## Persistent state and the PyO3 boundary

`NativeBlockPool` is marked `#[pyclass]`; its `#[pymethods]` implementation
exposes its constructor and methods to Python. Maturin builds the extension
module named `_rust_kv_cache`.

Each `RustBlockPool` constructs one native owner in `self._native`. That
object persists across scheduling iterations. It holds:

- A `Vec<Block>` indexed by stable numeric block IDs. Each block has a reference
  count, optional hash, free-list links, and a free flag.
- Free-list head, tail, and count. `unlink()` and `append_id()` update these
  links using numeric IDs.
- A `HashMap` from a packed hash/group key to one or more cached block IDs.
- Reusable work buffers for validating batches and preparing lookup keys.

Python creates one canonical `RustKVCacheBlock` view per ID at construction.
When Rust returns IDs, the adapter returns these existing views from
`self.blocks`. This preserves object identity for Python callers. Properties
such as `ref_cnt` read the native owner, so Python does not maintain a second
independent copy of the authoritative counts.

For example, `RustBlockPool.get_new_blocks(1)` calls
`NativeBlockPool.get_one_block()` and turns the returned integer into
`self.blocks[block_id]`. Larger requests use the batch allocation method.
Touching and freeing similarly pass one integer or a list of integers, rather
than repeatedly converting complete Python block objects.

PyO3 still has a cost: method dispatch, argument extraction, validation, and
result conversion all take time. A Python `bytes` hash can be borrowed while a
call is active, but Rust must own hashes stored beyond that call. The borrowed
prefix path still copies visited hash bytes into its reusable packed-key
buffer; it does not eliminate all copying.

Mutating Rust methods use `&mut self` and PyO3's checked object borrowing. They
execute while attached to Python; the implementation does not detach these
operations for parallel execution. The current design follows the scheduler's
pool ownership and is not a separate general-purpose concurrent allocator.
Batch validation checks IDs and reference-count changes before committing
mutations, so an invalid later item cannot leave an otherwise valid prefix of
the batch applied.

## Backend selection and configuration

[`KVCacheCoordinator.__init__()`](../vllm/vllm/v1/core/kv_cache_coordinator.py#L50)
reads `VLLM_KV_CACHE_BACKEND`:

| Value | Constructed pool |
| --- | --- |
| Unset or `python` | Original `BlockPool` |
| `rust` | `create_rust_block_pool(...)`, returning `RustBlockPool` |
| Other value | Explicit error |

`RustBlockPool` requires native API version `2` and the
`cached_prefix_bytes` method. A V1 or incomplete native binary therefore fails
with a rebuild message. The expected current extension metadata is version
`0.2.0`, API `2`, and build profile `release`.

Setting the environment variable alone does not prove the integration was
used. [`check_backend.py`](../rust_kv_cache/check_backend.py) checks the
constructed pool and native owner. The serving comparison helper also checks
startup evidence from the actual server worker, including source and native
binary hashes. See [Victor's guide](VICTOR-RUST-KV-V2-MORNING.md).

The supported Rust scope is one plain `FullAttentionSpec` cache group, with
matching hash and attention block sizes and prefix caching enabled or disabled.
[`create_rust_block_pool()`](../vllm/vllm/v1/core/rust_block_pool.py#L351)
rejects sliding-window and chunked-local attention, multiple/hybrid groups,
EAGLE, and context parallelism. The scheduler also rejects speculative decoding,
KV-transfer connectors, and non-decoder-only models for this backend. Optional
cache events and residency metrics are unsupported; ordinary serving metrics
remain available. Ordinary chunked *prefill* is different from chunked-local
attention and was exercised in the local CUDA correctness check.

Sliding-window and hybrid attention have different rules for retained tokens,
skipped blocks, and cache-group coordination. Rejecting them prevents a
full-attention optimization from silently changing those rules. Their support
would need separate implementation and equivalence tests.

## Cache hits, sharing, freeing, and eviction

A prefix-cache hit means a full block's hash identifies reusable computed
content. The map may contain multiple physical blocks for the same hash;
`CachedBlocks` and `OrderedDuplicates` preserve their lookup order. The cache
does not deduplicate these blocks into a new ID.

Consider a block used by one request:

1. Allocation takes its ID from the free list and sets its count to one.
2. A second request reusing it calls `touch()`, increasing its count to two.
3. Finishing one request decreases the count to one; the block stays in use.
4. Finishing the remaining request decreases the count to zero and appends the
   block to the free list in the order supplied by the caller.

A zero-reference block can remain cached while it is free. This is useful:
another request can reuse its contents before the space is needed. Touching
such a block removes it from the free list and increases its count. Reallocating
it for different content evicts its old hash mapping first. Eviction removes
cached metadata; the GPU slot can then be reused by vLLM.

Block `0` is reserved as the null block and is excluded from allocatable free
capacity. Native methods preserve that special behavior. `reset_prefix_cache()`
succeeds only when all non-null blocks are free; it cannot erase active
requests' cache bookkeeping.

## What V2 optimized

The V1 warm 128-block manager profile recorded approximately 139 native calls
per workflow. A major cause was Python reading `block.ref_cnt` individually
for 128 cached blocks during a capacity check. Each property read crossed
PyO3 even though the data already lived together in Rust.

[`SingleTypeKVCacheManager.get_num_blocks_to_allocate()`](../vllm/vllm/v1/core/single_type_kv_cache_manager.py#L138)
now asks the Rust pool's `count_evictable()` once. The count matters because
touching currently free cached blocks removes them from available capacity.
The original Python pool retains its original counting path.

The other retained changes are:

- Scalar methods such as `get_one_block()`, `touch_one()`, `free_one()`, and
  `cache_hash_one()` avoid temporary batch vectors for one item.
- `UnitaryKVCacheCoordinator.find_longest_cache_hit()` dispatches a compatible
  Rust prefix scan instead of issuing a Python call for every hash.
- `cached_prefix_bytes()` visits an ordinary Python list lazily, stops at the
  first miss, and reuses a packed-key buffer. Other sequence types keep the
  general path to respect their indexing behavior.
- Eviction moves an owned hash buffer rather than cloning it before removal.

The final diagnostic profile records approximately 11 native calls per warm
128-block workflow. These are measured call counts in the limited source
harness, including sample validation, rather than a universal count for every
vLLM scheduling iteration. Compare the saved
[V1 profile](../benchmarks/results/rust-kv-cache-v2/v1-profile-warm-128.json)
and [V2 profile](../benchmarks/results/rust-kv-cache-v2/v2-profile-warm-128.json).
Profiler timings are diagnostic and are not the benchmark samples.

The one-block workflow already used about 11 calls, so it benefits primarily
from cheaper work around each call. Larger shared prefixes benefit more from
batching and eliminating per-block calls. Small inputs leave less useful Rust
work over which to spread the fixed interface cost. Some component operations
still regressed relative to V1; the report retains those results alongside
the improved complete workflows.

## What the demo establishes

The manager benchmark executes the checked-out manager, coordinator,
single-type manager, and pool methods using lightweight prehashed request
fixtures. A workflow finds reusable blocks, allocates prompt slots, performs
two decode allocation steps, and frees the request. Python and Rust outputs
and final pool state are compared outside timing.

Its one-block case represents 16 prompt tokens in the cold case. The 128-block
case represents 2,048. Warm cases add one uncached token so all configured
prefix blocks can be reused despite the last-token recomputation rule. No
token tensors or model forward pass run in this experiment.

The saved local CUDA check separately demonstrates actual prefill/decode on a
tiny random Qwen2 model, matching greedy token IDs, repeated prefix reuse, and
block release. It is restricted correctness evidence. Neither that check nor
the CPU benchmark establishes a production V100/Qwen2.5-7B serving speedup.
An inference benefit still depends on whether the optimized CPU work delays
useful GPU execution.
