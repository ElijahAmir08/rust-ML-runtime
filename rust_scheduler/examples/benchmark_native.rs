//Run this file with --release! It runs Rust code without Python

use rust_scheduler::{Request, RequestQueue, simulate_fifo};
use std::hint::black_box;
use std::time::Instant;


const QUEUE_SIZES: [usize; 4] = [100, 1000, 10000, 100000];
const WARMUPS: usize = 2;
const TRIALS: usize = 9;
const REQUESTS_PER_TRIAL: usize = 1_000_000;

fn make_requests(count: usize) -> Vec<Request> {
    let mut requests = Vec::new();
    for index in 0..count {
        let number = index as u64;
        requests.push(Request {
            id: number + 1000,
            arrival_ms: (number * 17) % 100003,
            duration_ms: (number * 13) % 997,
        });
    }
    requests
}

fn make_queue(requests: &[Request]) -> RequestQueue {
    let mut queue = RequestQueue::new();
    for request in requests {
        // The input is borrowed; copy its integer fields into a new Request.
        queue.enqueue(Request {
            id: request.id,
            arrival_ms: request.arrival_ms,
            duration_ms: request.duration_ms,
        });
    }
    queue
}

fn time_queue(requests: &[Request], cycles: usize) -> (u128, u128) {
    let mut enqueue_ns = 0;
    let mut dequeue_ns = 0;
    for _ in 0..cycles {
        let mut queue = RequestQueue::new();
        let input = black_box(requests);

        // Time adding requests
        let start = Instant::now();
        for request in input {
            queue.enqueue(Request {
                id: request.id,
                arrival_ms: request.arrival_ms,
                duration_ms: request.duration_ms,
            });
        }
        black_box(&queue);
        enqueue_ns += start.elapsed().as_nanos();
        assert_eq!(queue.len(), requests.len());

        // Keep the complete removed requests. output allocation is timed
        let start = Instant::now();
        let mut removed = Vec::new();
        for _ in 0..requests.len() {
            if let Some(request) = queue.dequeue() {
                removed.push(request);
            }
        }
        black_box(&removed);
        dequeue_ns += start.elapsed().as_nanos();

        // Check all fields and FIFO order after both timers have stopped.
        assert_eq!(queue.len(), 0);
        assert_eq!(removed.len(), requests.len());
        for index in 0..requests.len() {
            assert_eq!(removed[index].id, requests[index].id);
            assert_eq!(removed[index].arrival_ms, requests[index].arrival_ms);
            assert_eq!(removed[index].duration_ms, requests[index].duration_ms);
        }
        // Results are dropped outside the timers
    }
    (enqueue_ns, dequeue_ns)
}

fn time_simulation(requests: &[Request], cycles: usize) -> u128 {
    let mut elapsed_ns = 0;
    for _ in 0..cycles {
        let mut queue = make_queue(requests);
        let input = black_box(&mut queue);

        // Time the existing simulator without loading the above queue
        let start = Instant::now();
        let records = simulate_fifo(input);
        black_box(&records);
        elapsed_ns += start.elapsed().as_nanos();

        // Validate every result
        assert_eq!(queue.len(), 0);
        assert_eq!(records.len(), requests.len());
        let mut expected_finish_ms: u64 = 0;
        for index in 0..requests.len() {
            let request = &requests[index];
            let start_ms = expected_finish_ms.max(request.arrival_ms);
            let finish_ms = start_ms + request.duration_ms;
            assert_eq!(records[index].id, request.id);
            assert_eq!(records[index].start_ms, start_ms);
            assert_eq!(records[index].finish_ms, finish_ms);
            assert_eq!(records[index].wait_ms, start_ms - request.arrival_ms);
            expected_finish_ms = finish_ms;
        }
    }
    elapsed_ns
}

fn main() {
    assert!(!cfg!(debug_assertions), "Run this example with --release");
    println!("stage,trial,queue_size,cycles,operation,elapsed_ns,ns_per_request");

    for round in 0..WARMUPS + TRIALS {
        let stage = if round < WARMUPS {
            "warmup"
        } else {
            "measured"
        };
        let trial = if round < WARMUPS {
            round + 1
        } else {
            round - WARMUPS + 1
        };

        for offset in 0..QUEUE_SIZES.len() {
            // Shift the size order each round instead of always starting small.
            let count = QUEUE_SIZES[(offset + round) % QUEUE_SIZES.len()];
            let requests = make_requests(count);
            let cycles = (REQUESTS_PER_TRIAL / count).max(1);
            let total_requests = count as f64 * cycles as f64;

            let (enqueue_ns, dequeue_ns) = time_queue(&requests, cycles);
            let simulation_ns = time_simulation(&requests, cycles);

            
            for (operation, elapsed_ns) in [
                ("enqueue", enqueue_ns),
                ("dequeue", dequeue_ns),
                ("simulate_fifo", simulation_ns),
            ] {
                let ns_per_request = elapsed_ns as f64 / total_requests;
                println!(
                    "{stage},{trial},{count},{cycles},{operation},{elapsed_ns},{ns_per_request}"
                );
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fixtures_match_the_original_numeric_pattern() {
        let requests = make_requests(2);
        assert_eq!(
            (
                requests[0].id,
                requests[0].arrival_ms,
                requests[0].duration_ms
            ),
            (1000, 0, 0)
        );
        assert_eq!(
            (
                requests[1].id,
                requests[1].arrival_ms,
                requests[1].duration_ms
            ),
            (1001, 17, 13)
        );
    }

    #[test]
    fn timing_paths_handle_waiting_idle_time_and_zero_duration() {
        let requests = vec![
            Request {
                id: 1,
                arrival_ms: 5,
                duration_ms: 10,
            },
            Request {
                id: 2,
                arrival_ms: 8,
                duration_ms: 3,
            },
            Request {
                id: 3,
                arrival_ms: 30,
                duration_ms: 0,
            },
        ];
        let mut queue = make_queue(&requests);
        let records = simulate_fifo(&mut queue);
        assert_eq!(
            (
                records[0].start_ms,
                records[0].finish_ms,
                records[0].wait_ms
            ),
            (5, 15, 0)
        );
        assert_eq!(
            (
                records[1].start_ms,
                records[1].finish_ms,
                records[1].wait_ms
            ),
            (15, 18, 7)
        );
        assert_eq!(
            (
                records[2].start_ms,
                records[2].finish_ms,
                records[2].wait_ms
            ),
            (30, 30, 0)
        );
        time_queue(&requests, 2);
        time_simulation(&requests, 2);
    }
}
