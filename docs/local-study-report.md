# Local Rust/PyO3 queue study

## 1. Introduction and motivation

This report summarizes the full local run we did, and the measurements are visible in my-full-study

We compared Python's 'collections.dequeue' with the Rust queue called through PyO3. The motivation was to investigate whether moving CPU-side request handling work into Rust could help a runtime such as vLLM. Before trying an integration, we  needed to understand what happened when Python called Rust, how data conversion affects time to complete, and how much work Rust should perform per call. 

This report uses the full local run results. The measurements are saved in [my-full-study](../ffi_testing/benchmarks/results/my-full-study/), with a [combined overview](../ffi_testing/benchmarks/results/my-full-study/study-summary.md) and [commands](../ffi_testing/benchmarks/results/my-full-study/suite.json).



The main result is that the division of responsibilities between Python and Rust is critical. Individual Python calls to the Rust queue were slower than ordinary collections.dequeue calls. Batching improved the Rust calls, but dequeue still won in matched queue comparisons. The positive result came from moving the complete numeric FIFO simulation into Rust. The median time was lower at every tested size in both process runs. At 100,000 requests, it took about 25-26% less measured time than the Python simulation. 

## 2. Research Questions and Hypotheses

We organize the comparisons around the following questions. The hypotheses here are what we suspected would happen before running the measurements.

| Question | Hypothesis examined | Result in this study |
| --- | --- | --- |
| Does replacing Python queue calls with the Rust interface help? | A Rust FIFO queue called through PyO3 will not lower queue-operation time due to conversion overhead | Supported by the selected scalar and batch comparisons with ordinary deque. |
| Does sending requests in batches help the Rust interface? | Fewer calls improve Rust's enqueue/dequeue time relative to individual Rust calls. | Supported for useful batch sizes such as 256; the benefit does not mean every batch size is better or that Rust beats deque. |
| Does moving the FIFO processing loop and time calculations into Rust help? | A complete Rust simulation call will only slightly be better than Python's | Supported by the median at every tested request count in both process runs. Improved more than originally anticipated. |

An important disctinction throughout this study is that a complete queue-processing task does not mean that its queue container alone is faster. This is a matter of tradeoffs and how much work we decide to give Rust to do to lessen the PyO3 calls. 

## 3. Background: Rust, Python, PyO3, and vLLM

The Rust queue uses `VecDeque`, a double-ended queue, to add requests at the
back and remove them from the front. The FIFO rule is insertion order. Arrival
timestamps are data used by the simulator; the queue does not sort by them.

Python's `collections.deque` already provides optimized native queue operations.
The comparison therefore measures both the container and the interface used to
access it, including any conversions required by the Rust wrapper.

PyO3 exposes Rust functions and classes to Python. It also converts values
between the languages. A Python request tuple is not automatically an owned
Rust `Request`; its fields must be extracted and checked. Returning a request
also creates a Python representation. The Python-facing timings include PyO3's
input and output conversion work.

vLLM is the intended integration, but this simulation uses numeric request records instead of live request objects. A seperate [compatibility analysis](vLLM-integration-analysis.md) examines the locally avaliable queue and scheduler source. The local performance study and this static analysis answer two questions. What is the performance of these interfaces and what behavior a compatible replacement needs.

## 4. Implementation and experimental design


The Rust library contains Request, RequestDequeue, ScheduleRecord, and simulate_fifo(). Requests contain id, arrival_ms, and duration_ms (each u64 type). `RequestQueue` provides construction, enqueue, dequeue, and length. Dequeue returns `Option<Request>`, making an empty queue explicit.

The PyO3 wrapper exposes individual and batch queue operations. Python receives request tuples rather than the ordinary Rust Request type. The module-level simulate_fifo() accepts the complete input, loads the Rust queue while checking for finish-time overflow, calls the existing Rust simulator, and returns (id, start_ms, finish_ms, wait_ms) tuples.

For each request, simulation calculates:

start = max(previous finish, arrival)
finish = start + duration
wait = start - arrival

These are calculated over known durations, No request is executed, and the program does not wait for the simulated duration to pass. 

The experimental designs progressively change the work performed by Rust:
Individual queue operations, batch queue operations, and the complete queue loop with scheduling calculations. The interleaved workload also checks what happens when a queue stays populated instead of always being filled and drained.

## 5. Setup and Correctness

[ChatGPT 6.1 helped organize this section]

The recorded run used Windows 11 build 26200, an Intel Core i9-9900K at a
reported 3.60 GHz with 16 logical CPUs, CPython 3.14.3 with its GIL enabled,
Rust/Cargo 1.99.1, Maturin 1.16.0, and PyO3 0.29.3. Both Rust artifacts were
release builds. The Python workload metadata records matching hashes for the
installed extension and the release library.

The suite manifest records 13 commands, all with exit code zero, and a completed
full study. The saved logs report:

| Test group | Passed |
| --- | ---: |
| Rust queue and simulation | 6 |
| Native Rust benchmark | 2 |
| Python extension | 23 |
| Python benchmark code | 13 |
| Total | 44 |

The tests cover FIFO order, preserved fields, empty queues, repeated operations, batches, invalid inputs, scheduling times, and overflow at the Python wrapper. Timed cycles also check their complete outputs outside the timers. These checks support the tested numeric behavior; they are not tests of a live vLLM adapter.

One safety limitation remains in the standalone Rust simulator:
`start_ms + duration_ms` is unchecked. The Python wrapper checks this arithmetic before calling the unchanged function, and the native fixtures have safe sums.
Direct Rust callers with overflowing input do not have the same protection. This report documents that issue without changing the previously benchmarked source. A focused checked-arithmetic fix and regression test should be reviewed separately before using the Rust simulator with arbitrary inputs.

## 6. Measurement Method

Each workload ran twice in a fresh process. Python case-order seeds were 263 and 264. Each case used two warm-ups and nine measured trials. The report keeps the two process sets separate.

The fill/drain and simulation sizes were 100, 1,000, 10,000, and 100,000 requests. Fill/drain used batches of 1, 8, 64, 256, 1,024, and the whole queue, clipping and deduplicating sizes where needed. Fill/drain and full simulation calibrated repeated cycles toward 5 ms, with a cap of 10,000 cycles.

The native example used the same four queue sizes and fixed work:
1,000,000 requests per sample for each measured operation.

The interleaved experiment maintained 64, 1,024, and 10,000 requests waiting in the queue. Using remove/add bursts of 1, 8, and 32 over 2,000 cycles per trial.

[Table below created by ChatGPT 6.1]
The timing boundaries are important:

| Workload | Included in timing | Excluded from timing |
| --- | --- | --- |
| Fill/drain queue | Queue growth, operation loops, conversions, and output allocation | Input generation, empty queue construction, validation, final returned-output destruction |
| Full simulation | Complete function call, queue construction/loading, scheduling calculations, and Python output creation | Input generation, result comparisons, final returned-output destruction |
| Native queue | Enqueue growth and request creation; dequeue plus vector allocation to retain results | Empty queue construction, fixture generation, validation, final result destruction |
| Native simulation | Existing Rust simulator and Rust record allocation | Queue loading, fixture generation, validation, final result destruction |
| Interleaved queue | Separate enqueue/dequeue work for each burst, including conversions and output creation | Initial queue loading, incoming fixtures, validation, final returned-output destruction |

Fixture generation means preparing the requests used as inputs. It is different from loading those inputs into the queue, which the full-simulation timer includes. `prepared` batch lists are created before the enqueue timer, `sliced` creates each input slice during enqueue. These are different timing boundaries.

All times below are median nanoseconds per request, which lower is faster. Quartiles describe variation across trials, not confidence intervals. Python cyclic garbage collection was disabled during samples (To avoid automatic collection creating variation in the results); reference counting remained active. Python used `perf_counter_ns`; native Rust used `Instant` and `black_box`. The saved Python clock resolution was 100 ns.

The output contains 8,976 raw rows across eight workload directories, including warm-ups and separate operation rows. That row count is not a count of independent experiment repetitions.

## 7. Results: Individual and Batch Queue Operations

[Section Organized by GPT6.1]

![Queue enqueue and dequeue comparison](figures/queue_operation_comparison.png)

*Figure 1. Queue size 100,000. The two panels show enqueue and dequeue for individual calls and prepared batches of 256. Paired solid/hatched bars preserve
the medians from process runs 1/2; error bars show saved Q1-Q3 values, not confidence intervals. Prepared inputs exclude caller-side batch-list preparation,
so these interfaces do not have identical preparation boundaries. Lower is faster. [SVG version](figures/queue_operation_comparison.svg).*

Representative medians in ns/request:

| Mode | Enqueue, run 1 | Enqueue, run 2 | Dequeue, run 1 | Dequeue, run 2 |
| --- | ---: | ---: | ---: | ---: |
| deque individual calls | 23.57 | 22.97 | 40.44 | 37.45 |
| Rust individual calls through PyO3 | 93.96 | 93.14 | 110.38 | 112.05 |
| deque prepared batch, 256 | 8.25 | 8.04 | 40.98 | 40.09 |
| Rust prepared batch, 256 | 37.23 | 36.75 | 56.75 | 55.74 |

Batch size 256 improved Rust's own enqueue time by about 2.52-2.53x and dequeue by 1.95-2.01x compared with individual Rust calls. These ratios compare Rust
interfaces with each other. Ordinary deque remained faster in the matched examples above. Its batch enqueue uses `deque.extend()`; its batch dequeue collects requests with a Python loop.

Deque stores references to existing Python tuples. The Rust wrapper extracts their numeric fields and returns Python values after removal. Batching reduces the number of calls and can change conversion efficiency, but the requests still have to be converted. It does not remove all work associated with each request.

### Input preparation, larger batches, and copy controls

For Rust batch size 256, prepared enqueue took 37.23/36.75 ns per request, while sliced enqueue took 41.76/44.24 in runs 1/2. The prepared result therefore excludes work the caller would still need if it created each slice on demand. The dequeue algorithm is unchanged between these input layouts.

Larger batches were not automatically better. A whole-queue Rust batch took about 41.63/41.94 ns per request to enqueue and 70.22/69.47 to dequeue at 100,000 requests, slower than batch 256 in these runs.

The `deque_copy_*` controls create new tuples during enqueue and dequeue. At batch 256, their enqueue times were 60.14/63.79 and dequeue times 86.79/86.45. Rust beat this control, but it still shares Python integer objects and does not reproduce PyO3 conversion. That result does not establish a win against ordinary dequeue or equivalent behavior for live request objects.

### Native Rust diagnostic

At 100,000 requests, the native Rust benchmark measured:

| Operation | Run 1 | Run 2 |
| --- | ---: | ---: |
| Enqueue | 13.97 | 13.11 |
| Dequeue | 13.83 | 11.89 |
| FIFO simulation | 17.23 | 16.18 |

These values describe the native core without Python/PyO3. Native enqueue includes growth, and dequeue includes allocating a vector to retain requests.
Native simulation starts after queue loading and returns Rust records. The Python-facing simulation also loads input and constructs Python results, so
subtracting these native timings would not produce an exact FFI cost.

## 8. Results: Complete FIFO simulation

The three modes perform the same scheduling tasks and return complete records:

| Mode | Queue | Scheduling calculations | Explicit Python-to-Rust calls |
| --- | --- | --- | ---: |
| Python reference | Python deque | Python | 0 |
| Hybrid | Rust queue | Python | `2N + 1` per simulation |
| Bulk Rust simulation | Rust queue | Rust | 1 per simulation |

The hybrid count includes construction plus one enqueue and dequeue per request. Bulk simulation does not call `enqueue_batch()`: after entering Rust once, ordinary Rust queue calls stay inside Rust.

![Complete FIFO simulation scaling](figures/fifo_simulation_scaling.png)

*Figure 2. Complete FIFO simulation at all four request counts, with a logarithmic request-count axis. Each panel shows one independent process run for Python, hybrid, and bulk Rust, markers and line styles also distinguish the runs. Timing includes input conversion/loading, scheduling calculations, and complete Python output records. Error bars show saved Q1-Q3 trial ranges. This is a synthetic simulation.
[SVG version](figures/fifo_simulation_scaling.svg).*

| Requests | Python, runs 1 / 2 | Hybrid, runs 1 / 2 | Bulk Rust, runs 1 / 2 | Python time / bulk time, runs 1 / 2 |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 169.21 / 175.48 | 320.38 / 322.06 | 84.11 / 92.14 | 2.01 / 1.90 |
| 1,000 | 175.92 / 179.88 | 318.01 / 319.03 | 77.69 / 81.15 | 2.26 / 2.22 |
| 10,000 | 185.51 / 182.98 | 336.59 / 335.69 | 132.66 / 136.84 | 1.40 / 1.34 |
| 100,000 | 184.87 / 187.92 | 344.33 / 347.57 | 139.13 / 138.19 | 1.33 / 1.36 |

The speedup is Python median time divided by bulk Rust median time. Across these eight size/run comparisons it ranged from about 1.33x to 2.26x. Percentage less time uses a different calculation:

speedup = Python time / Rust time
percent less time = 100 * (1 - Rust time / Python time)


At 100,000 requests, bulk Rust took 24.74% and 26.46% less measured time than Python in the two process sets. The hybrid remained slower than Python. The useful change was moving the queue loop and scheduling calculations into Rust together, rather than moving only the container.

These timings include the complete call of queue loading, scheduling claculations, and Python output creation. Input fixture generation, result comparisons, and final returned output destruction are excluded.

The difference between hybrid and bulk is not an isolated FFI-cost measurement. It also changes where the loops and arithmetic execute, conversion patterns, allocation work, and overflow checks. The bulk result therefore supports
moving a complete task, rather than proving the Rust queue container itself is faster.

Variability remains visible. Bulk simulation at 100,000 requests was 139.13 [135.35, 145.45] in run 1 and 138.19 [128.58, 146.40] in run 2, showing median [Q1, Q3]. Its coefficients of variation were 5.18% and 17.69%. At 1,000 requests in run 2, the bulk median was 81.15 but the maximum trial was 180.46, with a CV of 34.50%. A lower median does not mean every trial was faster.

## 9. Results: Interleaved Queue

[Section organized by GPT6.1]

The interleaved workload repeatedly removes and adds a burst while keeping the
queue populated. This makes it a useful comparison with fill/drain, which
starts each cycle with an empty queue.

![Interleaved queue comparison](figures/interleaved_queue_comparison.png)

*Figure 3. Maintained depth 10,000, with grouped bars for individual and batch deque/Rust calls at burst sizes 1, 8, and 32. Each panel preserves one independent
process run; error bars show Q1-Q3, not confidence intervals. Initial loading and input preparation are excluded. `paired` combines measured enqueue and dequeue
time for one remove/add pair; it is not divided by two and is not full-trace wall time. Small bursts are sensitive to timer overhead. The original timer
diagnostic is not subtracted. Lower is faster.
[SVG version](figures/interleaved_queue_comparison.svg).*

For the matched batch modes, paired medians were:

| Batch burst | deque, runs 1 / 2 | Rust, runs 1 / 2 |
| ---: | ---: | ---: |
| 1 | 322.40 / 330.30 | 475.30 / 476.15 |
| 8 | 75.40 / 77.87 | 123.30 / 124.12 |
| 32 | 49.87 / 51.47 | 73.56 / 74.94 |

The paired median is calculated from paired samples, not by adding the separate phase medians. The figure also shows the individual-call modes.

No matched Rust configuration won on paired median time in either process run. At depth 10,000 and burst 32, Rust dequeue alone was slightly lower:
38.00/38.24 compared with deque's 38.83/39.17. That small phase advantage did not offset enqueue time and was not consistent across every depth in both runs.

Separate clocks surround each burst. The saved empty-timer diagnostics were about 69.07/67.41 ns and were recorded without subtraction. Those values help
explain why burst size one is especially sensitive to measurement overhead; they do not justify subtracting a constant from each reported result.

## 10. Discussion: how much work Rust performs per call

The main distinction is how responsibility is divided between Python and Rust. Moving queue storage into Rust did not improve the representative comparisons with ordinary deque. Moving the queue loop and calculations together did improve the complete simulation.

For the queue-only comparison, individual Rust calls took about 93-94 ns per request to enqueue and 110-112 to dequeue at 100,000 requests. Deque took about 23-24 and 37-40 respectively. This compares the complete interfaces, including data representation and conversion, rather than providing a general ranking of Rust and Python as languages.

Batching demonstrates that the interface can be improved. A batch of 256 made Rust enqueue about 2.5x faster and dequeue about 2x faster than its individual calls, but ordinary deque still won the matched comparisons. Fewer calls helped without eliminating conversion and output construction. The slower whole-queue batch also shows that increasing batch size is not automatically beneficial.

The strongest positive result is the complete FIFO simulation. At 100,000 requests, bulk Rust used about 25-26% less measured time than Python, including
input loading, conversions, and complete Python output records. At 1,000 requests, Python took 2.22-2.26 times as long as bulk Rust. The hybrid, which kept calculations in Python and called the Rust queue per request, remained slower than Python. Together, these results favor investigating related loops and calculations that Rust can perform in one call, rather than translating
individual collection methods. The gain includes changes in loops, arithmetic, allocation, and conversion; it cannot be credited entirely to fewer calls.

The interleaved experiment gives another useful constraint. Rust dequeue alone had a small advantage in selected cases, but no matched Rust configuration won
on combined enqueue/dequeue median time. A possible integration should therefore evaluate the complete scheduling step, including the cost of moving requests
into and out of Rust, rather than use one faster method as its success measure.

## 11. Limitations and relevance to vLLM
The [static compatibility analysis](vLLM-integration-analysis.md) examines the
locally available request queue and scheduler. 

For a possible vLLM integration, these observations suggest three experiments:

- If a scheduling step contains a repeated Python loop over request metadata, investigate whether a safe portion of that loop could run in Rust and return useful decisions in one call. The bulk simulation motivates this direction
- Compare repeatedly converting request tuples with retaining suitable metadata in Rust across calls. Returning selected IDs or only required results might reduce object creation, but ownership, synchronization, and lookup costs would also need measurement. The existing prototype has not tested that design.
- Group work only where the scheduler's required decisions allow it. If Python needs to inspect state after each removal, a whole-queue batch may be invalid Smaller valid groups or a more complete Rust scheduling operation would be more relevant than forcing the largest batch from the queue benchmark.

## 12. Conclusions and future work

The queue interface passed the saved correctness tests, and the experiments showed different results depending on the work performed per Python call. Ordinary deque remained the stronger baseline for the representative queue operations. Batching improved Rust relative to its individual calls. Moving the complete numeric simulation into Rust produced lower median time across every tested size in both process runs.

For a possible vLLM integration, the next useful step is to use the actual scheduler profile and the static contract analysis to choose a compatible piece of CPU work. That experiment would need request-behavior tests and real runtime measurements.

The [experiment guide](README-local-queue.md) provides the existing setup and run commands.

### Assistance

ChatGPT helped generate and explain parts of the implementation, tests, benchmarks, and documentation.