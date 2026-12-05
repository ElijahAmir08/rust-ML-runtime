# Native Rust measurements

Median [Q1, Q3] ns/request. Warm-ups are excluded; quartiles are not confidence intervals.
Queue phases include growth/output allocation. Simulation excludes queue preload.
No Python/PyO3 is included. Settings come from the Rust source constants.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | enqueue | 6.44 [6.42, 6.51] |
| 100 | dequeue | 6.93 [6.89, 7.02] |
| 100 | simulate_fifo | 6.69 [6.61, 6.76] |
| 1000 | enqueue | 3.98 [3.90, 4.13] |
| 1000 | dequeue | 4.18 [4.14, 4.39] |
| 1000 | simulate_fifo | 4.18 [3.97, 4.37] |
| 10000 | enqueue | 8.54 [6.47, 9.39] |
| 10000 | dequeue | 5.67 [5.05, 6.36] |
| 10000 | simulate_fifo | 7.12 [5.76, 7.92] |
| 100000 | enqueue | 13.11 [12.74, 13.48] |
| 100000 | dequeue | 11.89 [11.64, 12.25] |
| 100000 | simulate_fifo | 16.18 [15.91, 17.00] |
