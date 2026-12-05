# Static vLLM integration analysis

The local experiments show that the amount of work performed in  one Rust call matters. This analysis checks what a queue replacement would actually need to preserve in the vLLM scheduler.

## Queue methods the scheduler uses

`FCFSRequestQueue` inherits from Python's `deque` and the queue interface at `vllm/vllm/v1/core/sched/request_queue.py:75`. The scheduler creates its queues through `create_request_queue(policy)` at `scheduler.py:166`. The factory also supports a separate priority implementation (`request_queue.py:201`). A FIFO replacement would need to remain limited to the FCFS policy.

Table below made by ChatGPT to clearly visualize/explain the operations.

| Operation | FCFS behavior | Scheduler use |
| --- | --- | --- |
| `add_request(request)` | Append the original request object; return `None` | `_enqueue_waiting_request()`, `scheduler.py:1538` |
| `peek_request()` | Return the original front object without removal; raise `IndexError` when empty | `schedule():564`; priority head comparison at `:1550` |
| `pop_request()` | Remove and return the original front object; empty deque raises `IndexError` | `schedule():576`, `:591`, `:618`, and `:762` |
| `prepend_request(request)` | Put the same object at the front; return `None` | Skipping at `:577`, `:592`, `:619`, `:767`; preemption at `:949` |
| `prepend_requests(queue)` | Use `extendleft`: reverse the supplied iteration order at the destination front; leave the input queue intact | Restore skipped requests at `:826` |
| `remove_requests(iterable)` | Filter out all occurrences of the supplied objects, preserving other requests' order; ignore absent targets and return `None` | Output handling at `:1457`; external finish/abort handling at `:1772` and `:1773` |
| Truth testing | False when empty; true otherwise | Waiting loop at `:557` and queue selection at `:1546` |
| `len(queue)` | Return current membership count without changing the queue | Counts at `:1703`, unfinished requests at `:1826`, statistics at `:1929` |
| Iteration | Yield the stored objects in FCFS order without consuming the queue | Invalid-KV-block handling at `:2228` |

The interface also declares `remove_request(request)`. FCFS implements it with `deque.remove()` (`request_queue.py:105`), removing the first matching object
and raising `ValueError` if absent. No direct use of this singular method was found in the inspected `Scheduler` class. It remains part of the declared interface; the plural method (remove_requests) is used directly.

Completion handling passes the same removal list to both waiting queues, even though an individual request may be present in only one of them.

The PyO3 wrapper already supports `len()`, and Python can use that method for truth testing. The main gaps are the other operations, object semantics, method names, and empty-pop behavior.

## Waiting, running, skipped, and requeued requests

This scheduler keeps an ID-to-object dictionary, two request queues, and a running list ('scheduler.py:156-169'):

- 'requests' stores the live 'Request' objects by string request ID
- 'waiting' holds requests that can be considered for scheduling
- 'skipped_waiting' holds requests deferred for certain constraints
- 'running' is a seperate Python list, not 'FCFSRequestQueue'

'_enqueue_waiting_request()' sends blocked statuses to 'skipped_waiting' and other requests to 'waiting'. In FCFS mode, '_select_waiting_queue_for_scheduling()' prefers nonempty skipped queue. The scheduler then peeks at its head before deciding what to do. 

Inside 'schedule()', it checks blocked state, LoRA limits, cached tokens, encoder work, token budget, and KV-cache allocation before admitting a request. KV cache is the stored attention state that consumes runtime memory. An allocation failure can stop admission while leaving the head in place. A succesful admission removes the same object, appends it to 'running', and changes its status and token counts. 

Requests skipped during a pass go into a temporary queue using 'prepend_request()'. At the end, 'prepend_requests()' resores them ahead of older skipped items. The two reversals are important here as finding 'A' then 'B' creates a temporary order of '[B, A]', and 'entendleft' restores correct order. This avoids changing future scheduling behavior.

Preemption removes a request from 'running', frees its resources, resets token state, makes it 'PREEMPTED', and puts it at the front of 'waiting'. External completion or cancellation removes objects from both waiting queues before changing status and freeing them. Some KV transfers delay final resource and dictionary cleanup. Removing an item from a queue therefore does not mean its request object is finished or can be cleaned.

This is difference from the local simulator's model with known durations. The vLLM code assigns token work across scheuduling steps and manages multiple ruinning requests. It does not calculate one request's known finish time and then move to the next request. 

## Object identity and mutation

Object identity means returning the same Python object, not a newly created object with identical fields. The queues, 'running', and 'requests' share references to these live objects. The inspected 'Request' class defines '__lt__' for ordering but does not define custom equality. Set membership and removal use the ordinary object identity behavior for thesese requests. Copies of three numeric fields like the simulator does, cannot preferve this relationship.

Request objects can change while waiting. 'schedule()' attempts to promote a blocked request before popping it, and can update its token information while it is still queued. Promotion changes status after KV transfer or grammar readiness.

An ID-only Rust queue could use the existing 'Scheduler.requests' dictionary to recover original Python objects. This would add lookup work and require queue membership and dictionary lifetime to be consistent. The current Rust API uses 'u64' IDs, while vLLM uses strings. To maintain this we would need a string-ID-to-integer mapping. Mapped entries must remain valid while scheduler still needs it. 

Another design could maintain Python object references in Rust. That would need appropiate PyO3 ownership and reference management. Neither approach has been tested or implemented. 

## Why the prototype is not a drop-in replacement

The current Rust queue stores a `Request` with three `u64` fields, its Python wrapper returns tuples.
The target queue stores live `Request` objects with string IDs, mutable status, token lists, sampling information, and resource-related state. The prototype also does not have peek, prepend, arbitrary removal, and iteration, and returns `None` on empty dequeue instead of the target's `IndexError`.

Adding method aliases would address names but not these semantics. A direct replacement would have to preserve both waiting queues, original object identity, removal behavior, skipped-request ordering, and the decision points between peek and pop. Priority scheduling would remain outside the FIFO scope.


## What could plausibly move together

The bulk simulation result motivates looking for more useful work per call, but it does not justify popping an arbitrary batch of waiting requests. Admission changes token and resource budgets after each request. Cache and connector checks can also skip or stop the loop. Moving only queue removal ahead of those checks could change which requests run.

Another possible application could be:

 **Read-only preparation of scheduling metadata** The running-request loop calculates candidate token work from token counts and model limits. A Rust function could calculate cadidates for a snapshop of several requests, while Python retains the budget, allocation, and admission decisions. Snapshot conversion, old state checks, and result lookup could outweigh the gains.