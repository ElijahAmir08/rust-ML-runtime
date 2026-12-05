# Native Rust measurements

Median [Q1, Q3] ns/request. Warm-ups are excluded; quartiles are not confidence intervals.
Queue phases include growth/output allocation. Simulation excludes queue preload.
No Python/PyO3 is included. Settings come from the Rust source constants.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | enqueue | 6.98 [6.68, 7.72] |
| 100 | dequeue | 7.27 [6.93, 8.18] |
| 100 | simulate_fifo | 6.68 [6.65, 7.22] |
| 1000 | enqueue | 4.19 [4.00, 4.39] |
| 1000 | dequeue | 4.50 [4.27, 4.67] |
| 1000 | simulate_fifo | 4.10 [4.04, 4.12] |
| 10000 | enqueue | 8.43 [6.60, 8.94] |
| 10000 | dequeue | 6.00 [5.17, 6.17] |
| 10000 | simulate_fifo | 7.71 [6.12, 8.18] |
| 100000 | enqueue | 16.11 [15.45, 18.47] |
| 100000 | dequeue | 16.07 [13.78, 17.58] |
| 100000 | simulate_fifo | 20.22 [19.24, 20.91] |
