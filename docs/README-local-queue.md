# Rust/PyO3 queue experiments

These experiments compare Python's `collections.deque` with a Rust FIFO queue
called through PyO3. They also compare where the scheduling loop runs: Python,
Python using a Rust queue, or Rust through one complete simulation call.

The workloads use `(id, arrival_ms, duration_ms)` records. They run without vLLM
or a model. The [local study report](local-study-report.md) explains the measured
results and their limits.

## Build the extension

Use PowerShell from the project root containing `ffi_probe`, `rust_scheduler`,
and `benchmarks`. Python and Rust/Cargo must be installed.

For a new checkout without a Python environment, create one and install Maturin:

```powershell
python -m venv ffi_probe/.venv
.\ffi_probe\.venv\Scripts\python.exe -m pip install maturin==1.16.0
```

Use the project's Python environment for the build:

```powershell
$env:VIRTUAL_ENV = (Resolve-Path ffi_probe/.venv).Path
$env:PYO3_PYTHON = (Resolve-Path ffi_probe/.venv/Scripts/python.exe).Path
$env:CARGO_TARGET_DIR = Join-Path (Get-Location).Path 'target\ffi-probe'
.\ffi_probe\.venv\Scripts\python.exe -m maturin develop --manifest-path ffi_probe/Cargo.toml --release --locked
```

Maturin builds the extension and installs it into this environment. `--release`
enables optimization; `--locked` uses the dependency versions in `Cargo.lock`.
The first build allows dependency downloads. The complete runner below uses
cached Rust dependencies in offline mode.

Every Python command below selects the environment explicitly, so activation
is unnecessary. Rebuild after changing the Rust extension source.

## Run correctness tests

Run each command from the same project root:

```powershell
cargo test --manifest-path rust_scheduler/Cargo.toml --all-targets --release --locked --target-dir target/native-simple
.\ffi_probe\.venv\Scripts\python.exe -B -m unittest discover -s ffi_probe/tests -v
.\ffi_probe\.venv\Scripts\python.exe -B -m unittest discover -s benchmarks/tests -v
```

Rust should report `test result: ok`; Python should finish with `OK`. The
November 21 full-study logs record 6 Rust library tests, 2 native example tests,
23 Python extension tests, and 13 benchmark tests: 44 total.

The tests cover FIFO order, preserved fields, empty queues, repeated operations,
batch sizes, invalid inputs, simulation timing and overflow, equivalent results,
and benchmark normalization/statistics. `--all-targets` includes the native
example tests. `-B` prevents Python from writing bytecode cache files.

## Queue and simulation interface

```python
from ffi_probe import PyRequestQueue, simulate_fifo

queue = PyRequestQueue()
queue.enqueue(id=1, arrival_ms=0, duration_ms=50)
queue.enqueue_batch([(2, 3, 60), (3, 5, 66)])
assert len(queue) == 3
assert queue.dequeue() == (1, 0, 50)
assert queue.dequeue_batch(10) == [(2, 3, 60), (3, 5, 66)]
assert queue.dequeue() is None

records = simulate_fifo([(1, 5, 10), (2, 8, 3)])
assert records == [(1, 5, 15, 0), (2, 15, 18, 7)]
```

The queue follows insertion order. An empty single dequeue returns `None`; an
empty batch dequeue returns `[]`. A batch removes at most the requested count.
Request fields must fit in `u64`. PyO3 validates an enqueue batch before the
wrapper starts changing the queue.

Simulation output is `(id, start_ms, finish_ms, wait_ms)`. Each call uses a fresh
queue and clock. The wrapper checks finish-time overflow before calling the
existing Rust simulator. It raises Python's `OverflowError` if the sum is too
large. The simulator calculates hypothetical times; it does not sleep or run
the requests.

## Buffer (zero-copy) interface

The functions above convert every field: Python ints become `u64` on the way in,
and new Python tuples are built on the way out. The buffer variants instead take
objects that support Python's buffer protocol, such as numpy `uint64` arrays or
`array.array("Q")`. Rust reads and writes that memory directly through
`pyo3::buffer::PyBuffer`, so no Python object is converted or created per request:

```python
import numpy as np
from ffi_probe import PyRequestQueue, simulate_fifo_into

requests = np.array([(1, 5, 10), (2, 8, 3)], dtype=np.uint64)  # rows of (id, arrival_ms, duration_ms)
out = np.empty((2, 4), dtype=np.uint64)                         # rows of (id, start_ms, finish_ms, wait_ms)
assert simulate_fifo_into(requests, out) == 2

queue = PyRequestQueue()
queue.enqueue_buffer(requests)
removed = np.empty((8, 3), dtype=np.uint64)
assert queue.dequeue_into(removed) == 2       # fills at most every row of `removed`
```

Buffers must be C-contiguous `uint64`, either 1-D with whole rows or 2-D with 3
(input) or 4 (output) columns; output buffers must be writable. Every buffer
function runs the same `rust_scheduler` code as its tuple counterpart, so the two
differ only in how data crosses into Rust. Tests: `ffi_probe/tests/test_buffer.py`
(numpy tests are skipped without numpy).

Compare the interfaces (needs `numpy` in the venv: `pip install numpy`):

```bash
ffi_probe/.venv/bin/python -B benchmarks/benchmark_buffer.py --output benchmarks/results/<new-folder>
```

On Linux, build with `ffi_probe/.venv/bin/python` in place of the
`.venv\Scripts\python.exe` paths above. Unset `CONDA_PREFIX` first if conda is
active, because maturin refuses to build when both it and `VIRTUAL_ENV` are set.

## Run the complete study

First check the complete workflow with smaller Python workloads:

```powershell
.\ffi_probe\.venv\Scripts\python.exe -B benchmarks/run_experiments.py --quick --repetitions 1 --output benchmarks/results/quick-check-new
```

Then run the full measurements:

```powershell
.\ffi_probe\.venv\Scripts\python.exe -B benchmarks/run_experiments.py --output benchmarks/results/full-study-new
```

Use an unused output directory each time, including after a failed run. The
runner builds the release extension, runs all three test groups, builds the
native benchmark, and runs the four workloads serially. Full defaults run every
workload twice in separate processes, using different Python case-order seeds.

The runner requires this project's `ffi_probe/.venv` Python. It stops on a
failed build, test, or experiment. A successful run ends with `Study completed`.
Immediately afterward, `$LASTEXITCODE` should be `0`. `suite.json` should contain
`"status": "complete"`.

Finish editing source files before starting. The runner checks their hashes at
the end to detect changes during the measurements. It does not run Git commands.

## What each experiment measures

| Experiment | Comparison and timing scope |
| --- | --- |
| Fill/drain queue | Python deque versus PyO3 queue calls, with separate enqueue/dequeue timers. Input generation and empty queue construction are outside the timers. |
| Full simulation | Python deque/calculations, Rust queue with Python calculations, or one Rust simulation call. Queue loading, calculations, and complete Python output creation are timed. |
| Native Rust | Rust enqueue, dequeue, and the existing simulator without Python/PyO3. Removed-result allocation is timed; simulation queue loading is excluded. |
| Interleaved queue | Remove and add small bursts while maintaining queue depth. Initial loading and incoming fixtures are outside the timers. |

Each timed run checks complete results outside its timers. Validation and final
returned-output destruction are excluded; allocations and conversions occurring
inside the measured operations remain included.

Default Python queue/simulation sizes are 100, 1,000, 10,000, and 100,000, with
two warm-ups and nine measured trials. Fill/drain repeats cycles to target
approximately 5 ms for its faster phase; simulation targets 5 ms for the complete
call. Both cap repetition at 10,000 cycles and save the actual cycle counts.
The interleaved default uses depths 64, 1,024, and 10,000,
bursts 1, 8, and 32, and 2,000 cycles per trial.

The simplified native example uses constants in `benchmark_native.rs`: the same
four sizes, two warm-ups, nine trials, and a target of one million requests per
sample. It uses a fixed work count instead of duration-based calibration and
prints raw CSV. The Python runner saves and summarizes that CSV. The native
executable accepts no command-line options. `--quick` affects only the Python
workloads; native settings remain the same.

## Understand the modes

`deque_single` and `rust_single` make one queue call per request. Python's deque
stores references to existing Python tuples, while the Rust wrapper converts
their numeric fields.

`deque_batch` uses `deque.extend()` for enqueue and a Python pop loop for
dequeue. `rust_batch` uses the PyO3 batch methods. The `deque_copy_*` controls
create new tuples during enqueue and dequeue, but still share Python integers;
they do not reproduce PyO3 conversion exactly.

For batch inputs, `prepared` creates the batch lists before timing. `sliced`
includes creating slices during enqueue timing. Neither removes per-request
conversion costs from the Rust interface.

For the simulation comparison:

| Mode | Queue | Scheduling calculations | Explicit Python-to-Rust calls per simulation |
| --- | --- | --- | ---: |
| `python_reference` | Python deque | Python | 0 |
| `rust_queue_python_simulation` | Rust | Python | `2N + 1`, including construction |
| `rust_bulk_simulation` | Rust | Rust | 1 |

Bulk simulation calls the complete `simulate_fifo(requests)` operation. It does
not call `enqueue_batch()`; once inside Rust, ordinary Rust queue calls do not
cross the Python boundary again.

## Read the output

Start with `study-summary.md`. Each process set has `queue-N`, `simulation-N`,
`native-N`, and `interleaved-N` directories containing raw CSV and summary
CSV/Markdown. Python workloads save `environment.json`; native saves
`environment.txt`. Python workloads also save comparison ratios. `suite.json`
records commands, source/build hashes, settings, and status. `logs/` contains
build, test, and experiment output.

Times are nanoseconds per request, normalized over repeated cycles. Lower is
faster. Summaries exclude warm-ups and show medians, inclusive quartiles, and
variability. Quartiles describe the measured trials, not confidence intervals.
Keep the two process runs visible rather than reporting only the best result.

The interleaved `paired` value is enqueue plus dequeue time per remove/add pair.
It is not divided by two and is not whole-trace wall time. Per-burst timer reads
particularly affect small bursts; the saved timer diagnostic is not subtracted.

Native and Python-facing timings have different boundaries, so their difference
is not an exact measurement of FFI overhead. These experiments support local
queue/interface comparisons, not a claim about vLLM inference throughput or
token latency.
