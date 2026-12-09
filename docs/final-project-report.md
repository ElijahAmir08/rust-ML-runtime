# Analyzing Rust and vLLM for Inference Optimization

Elijah-Amir R Hodges and Victor Nardi
CMPSC 263 - Runtime Systems
University of California, Santa Barbara
Fall 2026

## Final Submission Materials
- Project Overview and Demo Video (10-15 mins): [Insert-Link]
- Google Slides: [Insert-Link]
- GitHub Repo: [Insert-Link]
- Reproduction Instructions: Section 7 of this report

## 1. Introduction

### 1.1 Motivation

vLLM is a system designed for serving large language models efficiently. While much of the computation involves the GPUs, the system also relies on CPU-side operations such as request management, scheduling, and queue processing.

Rust offers an alternative for implementing osme of these operations because it is a compiled language with expliocit ownership and memory management. However, introducing Rust into a Python-based system like vLLM requires communication between two languages. This introduces additional overhead and lots of documentation reading.

Our project investigates whether there is any potential performance benefits of Rust that can outweigh the cost for integrating it with Python through PyO3. As well as allowing the both of us to learn tools that interest us, and document that journey of how deep we can understand both Rust/vLLM. 

### 1.2 Research Question

Can moving vLLM operations into Rust provide meaningful improvements after Python to Rust overhead?

### 1.3 Project Goals and Contributions

Our project approached this from two directions

### Elijah - Rust and Python Integration

My focus was on learning Rust and investigating its performance when integrated with Python. I implemented a FIFO request queue, connected it to Python using PyO3 and Maturin, and both of us benchmarked using different approaches to queue processing and scheduling simulation.

### Victor - vLLM Infrastructure and Evaluation

[Victor-Fill-In-Here]

## 2. System Design and Implementation

### 2.1 Rust FIFO Request Queue

implemented a FIFO request queue in Rust using the standard-library VecDeque data structure.

VecDeque supports efficient insertion and removal from both ends of the collection, making it obvious for a FIFO queue where requests are added to the back and removed from the front.

Each request in our synthetic workload contained three values:

    - id: A unique identifier for the request.

    - arrival_ms: The simulated arrival time.

    - duration_ms: The simulated processing duration.

These values were stored in a Rust Request struct. The queue implementation supported adding, removing, and checking the length.

### 2.2 Python-Rust integration

Since vLLM operates primarily within Python, we needed a way for Python code to interact with our Rust implementation.

We used PyO3, a Rust library that provides bindings between Rust and Python, to expose queue operations as Python-callable methods and functions. Maturin was used to build the Rust code into a Python extension module.

This allowed us to investigate the overhead of calling Rust from Python and convert data between two languages.

### 2.3 Individual and Batch Queue Operations

Our initial experiments involved comparing individual queue operations against batched operations.

In the individual approach, Python called the Rust interface separately for each enqueue or dequeue operation.

For the batched approach, multiple requests were passed through the interface in a single call. Rust then performed the corresponding queue operations using its internal VecDeque.

These experiments helped us determine whether reducing the number of Python-to-Rust calls could improve performance.

Neither approach calculated scheduling start or finish times. They focused on the cost of queue operations and language-boundary communication.

### 2.4 Bulk FIFO Scheduling Simulation

After evaluating individual and batched queue operations, we implemented a complete FIFO scheduling simulation in Rust.

Unlike the previous experiments, this implementation performed both queue processing and scheduling calculations inside Rust.

Python supplied a prepared workload containing request IDs, arrival times, and durations. Rust processed these requests in FIFO order and calculated each request's starting time, finishing time, and waiting time.

The calculations used were:
    - Start = max(prev_finish, arrival)
    - finish = start + duration
    - wait = start - arrival

After completing the simulation, Rust returned the results to Python through PyO3.

This approach reduced the number of Python–Rust calls because the entire workload was processed in a single call.

### 2.5 vLLM Architecture and Test Environment

[Victor-Explain-Relevant-Parts-Of-vLLM-Here]


### 2.6 Relationship Between Rust and vLLM

[Placeholder-Content-In-Case-We-Cannot-Expand-Project-Further]

Our Rust prototype investigated queue operations and FIFO scheduling computations similar to concepts used in inference-serving systems such as vLLM.

However, our implementation was a standalone simulation rather than a direct replacement for vLLM's scheduler.

vLLM manages mutable request objects, dynamic request arrivals, batching decisions, and additional scheduling constraints. Our Rust implementation instead used simplified numeric requests with known arrival times and durations.

However, as much as an important distinction this is; this simplified simulation allowed us to see if this integration had any valuable merits. Which with the bulk PyO3 strategy we did see a 1.33x-2.26x improvement in Rust runtime vs Python's complete simulation. 

## 3. Experimental Methodology

### 3.1 Rust Benchmark Environment

The Rust experiments were performed locally using the following environment:

    - Operating system: Windows 11

    - Processor: Intel Core i9-9900K

    - Rust version: 1.99.1

    - Python version: 3.14.3

    - PyO3 version: 0.29.3

    - Maturin version: 1.16.0

Rust benchmarks used optimized release builds


### 3.1 Workloads and Request Generation

The experiments used synthetic workloads consisting of requests represented by an ID, an arrival time, and a processing duration.

For the complete FIFO simulation, we tested workloads containing:

    - 100 requests
    - 1,000 requests
    - 10,000 requests
    - 100,000 requests

[Add-more-here]

Using prepared workloads allowed us to compare implementations using equivalent inputs.

### 3.3 Benchmark Implementations

We compared several approaches to understand where performance costs occurred.

#### Python Reference

The Python implementation used collections.deque for queue operations and performed the FIFO scheduling calculations in Python.

#### Individual Rust Operations

Python called the Rust queue through PyO3 for individual enqueue and dequeue operations.

#### Batched Rust Operations

Python passed multiple requests per call, reducing the number of interactions with the Rust extension.

#### Hybrid Python/Rust Simulation

Rust handled the queue operations, but Python performed the scheduling calculations.

#### Bulk Rust Simulation

The complete workload was passed into Rust, where queue processing and scheduling calculations were performed before returning the results to Python.

### 3.4 Timing and Correctness Verification

To compare performance, we recorded the execution time of the different implementations.

For the bulk Rust simulation, timing included the complete Python-facing function call, including input conversion, execution in Rust, and conversion of the results back into Python.

The benchmark study used warm-up trials and repeated measurements to reduce the influence of individual timing fluctuations.

[Add-Additional/More-Specific-Details-Here]

### 3.5 vLLM Experimentation

[Fill-in-Here]

## 4. Results

### 4.1 Individual Queue Operations

Our initial benchmarks showed that calling individual Rust queue operations through PyO3 was slower than using Python's built-in deque.

Although Rust can perform queue operations efficiently when executed natively, repeatedly communicating between Python and Rust introduced additional overhead.

### 4.2 Batched Queue Operations

We then evaluated batching as a way to reduce the number of Python-to-Rust calls.

Batching improved the performance of our Rust implementation compared with individual Rust calls because more requests could be processed during each interaction.

However, Python's deque remained faster in our representative matched comparisons.

[Insert-Figure-Here]


### 4.3 Complete FIFO Simulation

The most significant performance improvement appeared when we moved the complete FIFO scheduling simulation into Rust.

Rather than having Python repeatedly call Rust for queue operations, Python passed the entire workload through one PyO3 call.

Rust then handled both the queue processing and calculations for request start times, finish times, and waiting times.

Across the tested workload sizes, the bulk Rust simulation achieved approximately 1.33–2.26 times the performance of the equivalent Python simulation in the reported comparisons.

These measurements included the overhead of passing input data into Rust and returning the completed results to Python.

[Insert-figure-here]

### 4.4 vLLM Results

[Type-Here]


## 5. Discussion and Limitations

### 5.1 Interpretation of Rust Results

Our results demonstrate that the design of the Python–Rust interface can have a significant effect on performance.

Individual Rust queue operations were slower than Python's deque when accessed through PyO3. Batching reduced this overhead, but the improvement was not enough to outperform Python in our queue-only experiments.

The complete Rust simulation performed better because the scheduling calculations and queue-processing loop were moved into Rust.

This validates that with enough useful computation moved into Rust there could be a portion of vLLM to be improved by leveraging PyO3 to maintain its Python code base.

### 5.2 Limitations of the Synthetic Simulation

The complete FIFO simulation used prepared requests with known arrival times and processing durations.

This differs from real LLM inference, where requests arrive dynamically and their complete execution times are not generally known in advance.

Additionally, our simulation did not perform model inference, allocate GPU memory, or implement vLLM's full scheduling logic.

Therefore, the observed speedups should not be interpreted as improvements to vLLM's actual inference performance.

### 5.3 vLLM Integration Challenges

Our Rust queue was designed around numeric request fields, while vLLM uses more complex Python request objects with mutable state.

A direct integration would need to preserve those objects and maintain compatibility with vLLM's existing scheduler behavior.

Even if a CPU-side operation becomes faster, it may not improve overall inference performance if CPU work overlaps with GPU execution.

[Add-anything-else-here-if-wanted-such-as-vLLM-graphs-or-etc.]

### 5.4 Limitations of vLLM Learning/Experimentation

[Discuss-here]

## 6. Conclusion

### 6.1 Main Findings

Our project investigated whether Rust could improve CPU-side operations relevant to LLM inference serving.

The Rust experiments demonstrated that individual and batched queue operations through PyO3 did not outperform Python's built-in deque in our tested comparisons.

However, moving the complete synthetic FIFO scheduling computation into Rust produced measurable performance improvements, even after including Python–Rust conversion costs.

These findings highlight the importance of selecting an appropriate boundary between Python and Rust when considering runtime optimizations.

Additionally, a byproduct of this project was understanding the learning curve of new tools like Rust and vLLM. With Rust specifically I found explaining the material to another person difficult at times. The language is well documented and very approachable in its teaching style. 

However, the subtle changes such as not having a null type or needing to understand ownership versus borrowing. These things make you think about memory more intentionally than a language such as Python, which is great but can be confusing at times. We would say that it is a great language to have in your toolset, but certainly has a slightly steeper learning curve than Python.

[Add-Anything-Else-About-vLLM-Here]

### 6.2 Answering the Research Question

Our results show that Rust can improve the execution time of a simplified CPU-side scheduling simulation when enough computation is moved into Rust.

However, we have not demonstrated that this improvement translates into faster vLLM inference.

[Add-More-Here]


### 6.3 Future Work

[Type-Here]

## 7. Reproducing Our Results

### 7.1 Prerequisites

#### Required Software:
    - Rust and Cargo
    - Python
    - PyO3 and Maturin

### 7.2 Building the Rust/PyO3 Extension

[FIll-in-here]

### 7.3 Running Rust and Python Benchmarks

[Fill-in-here]


### 7.4 Generating and Interpreting Results

[Fill-in-here]

### 7.5 Running vLLM Experiments

[Fill-in-here]


## 8 References and AI Assistance

### 8.1 References

[Fill-in-here]

### 8.2 AI Assistance

ChatGPT helped in discovering and verifying PyO3's credibility as a tool. As well as explaining certain topics or points of confusion in Rust (Very limited use here as I wanted Rust learning to be purely documentation as a way of understanding its learning curve - EH). 

Codex was used to verify Rust code and test-code generation. As well as helping to make sure benchmarking was optimized, and assisted with utilizing PyO3/Maturin.

