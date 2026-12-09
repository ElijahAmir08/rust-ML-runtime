# Native Rust measurements

Median [Q1, Q3] ns/request. Warm-ups are excluded; quartiles are not confidence intervals.
Queue phases include growth/output allocation. Simulation excludes queue preload.
No Python/PyO3 is included. Settings come from the Rust source constants.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | dequeue | 7.01 [6.93, 7.05] |
| 100 | enqueue | 6.58 [6.54, 6.61] |
| 100 | simulate_fifo | 6.88 [6.66, 7.27] |
| 1000 | dequeue | 4.11 [4.06, 4.17] |
| 1000 | enqueue | 3.86 [3.82, 3.88] |
| 1000 | simulate_fifo | 4.08 [4.04, 4.24] |
| 10000 | dequeue | 5.74 [5.00, 5.97] |
| 10000 | enqueue | 5.74 [4.91, 5.89] |
| 10000 | simulate_fifo | 6.76 [5.29, 7.57] |
| 100000 | dequeue | 11.58 [11.25, 12.17] |
| 100000 | enqueue | 12.25 [11.84, 13.27] |
| 100000 | simulate_fifo | 17.81 [16.64, 19.60] |
