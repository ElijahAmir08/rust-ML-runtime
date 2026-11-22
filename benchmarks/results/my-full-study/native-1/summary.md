# Native Rust measurements

Median [Q1, Q3] ns/request. Warm-ups are excluded; quartiles are not confidence intervals.
Queue phases include growth/output allocation. Simulation excludes queue preload.
No Python/PyO3 is included. Settings come from the Rust source constants.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | enqueue | 6.60 [6.51, 7.96] |
| 100 | dequeue | 7.11 [6.94, 8.35] |
| 100 | simulate_fifo | 6.69 [6.63, 6.75] |
| 1000 | enqueue | 3.91 [3.86, 3.96] |
| 1000 | dequeue | 4.39 [4.37, 4.46] |
| 1000 | simulate_fifo | 4.09 [4.06, 4.20] |
| 10000 | enqueue | 8.62 [7.79, 11.24] |
| 10000 | dequeue | 6.46 [6.31, 7.95] |
| 10000 | simulate_fifo | 7.46 [6.87, 8.91] |
| 100000 | enqueue | 13.97 [13.21, 15.23] |
| 100000 | dequeue | 13.83 [12.98, 15.35] |
| 100000 | simulate_fifo | 17.23 [16.75, 18.17] |
