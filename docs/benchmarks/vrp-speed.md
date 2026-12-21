# ALNS iteration cost: Python reference vs Rust kernel

400 iterations, seed 1, one thread, Linux x86_64, Python 3.13.18.
Both backends return the same plan; the column says so.

| Case | Python, ms / iteration | Rust, ms / iteration | Speed-up | Same plan |
| --- | ---: | ---: | ---: | :---: |
| VRPTW, Solomon R101 (100 customers) | 4.58 | 0.40 | 11.6x | yes |
| PDPTW, Sartori-Buriol bar-n100-1 (50 pairs, OSRM) | 3.16 | 0.22 | 14.5x | yes |
| DARP, Cordeau a4-48 (48 pairs, ride limits) | 151.98 | 3.91 | 38.8x | yes |
| Cargo day, 120 orders, 8 vehicle types, 3-D capacity | 15.97 | 1.88 | 8.5x | yes |
| Cargo day, 120 orders, rush hours (time-dependent travel) | 25.01 | 2.03 | 12.3x | yes |
| Store day, 60 stores, 2 trips, 15 + 30 min split breaks | 7.20 | 0.90 | 8.0x | yes |
