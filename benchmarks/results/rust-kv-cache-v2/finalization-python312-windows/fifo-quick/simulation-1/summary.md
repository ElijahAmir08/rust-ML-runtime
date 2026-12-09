# FIFO simulation measurements

Median [Q1, Q3] ns/request for the complete call; lower is faster.
Includes input loading, simulation, and complete Python output records.
Quartiles describe trials, not confidence intervals.

| Requests | Mode | Median [Q1, Q3] | CV (%) |
| ---: | --- | ---: | ---: |
| 17 | python_reference | 636.86 [592.16, 661.37] | 11.26 |
| 17 | rust_bulk_simulation | 204.66 [192.77, 360.66] | 62.31 |
| 17 | rust_queue_python_simulation | 1144.12 [899.51, 1359.31] | 40.92 |
| 103 | python_reference | 414.24 [399.03, 511.97] | 26.12 |
| 103 | rust_bulk_simulation | 132.69 [127.10, 151.98] | 18.41 |
| 103 | rust_queue_python_simulation | 648.74 [529.81, 821.26] | 42.82 |
