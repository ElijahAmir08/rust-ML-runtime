# Native Rust measurements

Median [Q1, Q3] ns/request. Warm-ups are excluded; quartiles are not confidence intervals.
Queue phases include growth/output allocation. Simulation excludes queue preload.
No Python/PyO3 is included. Settings come from the Rust source constants.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | enqueue | 7.57 [7.38, 7.97] |
| 100 | dequeue | 8.09 [7.84, 8.63] |
| 100 | simulate_fifo | 7.38 [7.13, 7.84] |
| 1000 | enqueue | 4.48 [4.20, 4.80] |
| 1000 | dequeue | 4.94 [4.68, 5.37] |
| 1000 | simulate_fifo | 4.90 [4.35, 5.25] |
| 10000 | enqueue | 10.49 [9.91, 11.86] |
| 10000 | dequeue | 7.42 [6.84, 7.59] |
| 10000 | simulate_fifo | 9.89 [8.88, 12.11] |
| 100000 | enqueue | 21.09 [20.78, 25.11] |
| 100000 | dequeue | 22.62 [18.03, 25.59] |
| 100000 | simulate_fifo | 29.96 [29.66, 31.02] |
