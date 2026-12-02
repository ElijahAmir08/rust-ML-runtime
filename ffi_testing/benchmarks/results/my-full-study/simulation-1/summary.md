# FIFO simulation measurements

Median [Q1, Q3] ns/request for the complete call; lower is faster.
Includes input loading, simulation, and complete Python output records.
Quartiles describe trials, not confidence intervals.

| Requests | Mode | Median [Q1, Q3] | CV (%) |
| ---: | --- | ---: | ---: |
| 100 | python_reference | 169.21 [168.72, 170.14] | 1.28 |
| 100 | rust_bulk_simulation | 84.11 [80.57, 89.29] | 9.36 |
| 100 | rust_queue_python_simulation | 320.38 [317.73, 380.42] | 10.78 |
| 1000 | python_reference | 175.92 [167.85, 180.87] | 7.25 |
| 1000 | rust_bulk_simulation | 77.69 [76.83, 81.95] | 6.79 |
| 1000 | rust_queue_python_simulation | 318.01 [314.59, 324.25] | 2.40 |
| 10000 | python_reference | 185.51 [179.47, 197.51] | 7.36 |
| 10000 | rust_bulk_simulation | 132.66 [130.08, 142.69] | 9.20 |
| 10000 | rust_queue_python_simulation | 336.59 [333.49, 347.27] | 4.09 |
| 100000 | python_reference | 184.87 [183.26, 187.18] | 7.51 |
| 100000 | rust_bulk_simulation | 139.13 [135.35, 145.45] | 5.18 |
| 100000 | rust_queue_python_simulation | 344.33 [340.21, 355.87] | 7.02 |
