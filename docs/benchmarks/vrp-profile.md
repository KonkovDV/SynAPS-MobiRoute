# Where an ALNS run spends its time

`cProfile` over one run per instance and backend (Linux x86_64, Python 3.13.18), functions ranked by own time, top 12. Shares are of the profiled run; a profiler slows Python several times over and native code hardly at all, so compare shares inside a table, not totals between tables (speed: [vrp-speed.md](vrp-speed.md)). Produced by `python benchmark/profile_vrp.py`.

## R101 (100 orders)

**python**, 300 iterations, 2.96 s under the profiler

| Function | Calls | Own time, s | Share |
| --- | ---: | ---: | ---: |
| `vrp/insertion.py:498 exact_feasible` | 17331 | 0.351 | 11.9% |
| `vrp/insertion.py:740 _single_candidates` | 205692 | 0.331 | 11.2% |
| `vrp/insertion.py:597 best_insertion` | 205692 | 0.322 | 10.9% |
| `vrp/insertion.py:285 __init__` | 30461 | 0.296 | 10.0% |
| `vrp/insertion.py:961 regret_repair` | 302 | 0.225 | 7.6% |
| `'append' of 'list' objects` | 1106483 | 0.176 | 5.9% |
| `vrp/insertion.py:427 fits` | 205692 | 0.164 | 5.5% |
| `vrp/insertion.py:182 single_trip_loads` | 30461 | 0.156 | 5.3% |
| `vrp/insertion.py:724 _single_positions` | 205692 | 0.136 | 4.6% |
| `vrp/insertion.py:1002 evaluate` | 181155 | 0.115 | 3.9% |
| `builtins.len` | 726197 | 0.092 | 3.1% |
| `builtins.sorted` | 136125 | 0.076 | 2.6% |

**native**, 300 iterations, 0.39 s under the profiler

| Function | Calls | Own time, s | Share |
| --- | ---: | ---: | ---: |
| `vrp/local_search.py:222 _best_move` | 16000 | 0.063 | 16.3% |
| `'repair' of 'mobiroute_native.VrpKernel' objects` | 302 | 0.046 | 11.8% |
| `'eject_insert' of 'mobiroute_native.VrpKernel' objects` | 105 | 0.027 | 6.9% |
| `builtins.sum` | 21194 | 0.024 | 6.2% |
| `vrp/alns.py:245 related` | 9900 | 0.018 | 4.6% |
| `builtins.sorted` | 2443 | 0.016 | 4.2% |
| `vrp/insertion.py:910 remove_requests` | 301 | 0.014 | 3.6% |
| `vrp/alns.py:257 worst` | 71 | 0.013 | 3.4% |
| `builtins.len` | 88534 | 0.013 | 3.3% |
| `vrp/local_search.py:138 improve` | 3 | 0.011 | 2.8% |
| `vrp/local_search.py:99 _cat` | 23774 | 0.010 | 2.7% |
| `vrp/insertion.py:864 _longer_leg` | 2578 | 0.008 | 2.1% |

## bar-n100-1 (50 orders)

**python**, 300 iterations, 1.78 s under the profiler

| Function | Calls | Own time, s | Share |
| --- | ---: | ---: | ---: |
| `vrp/insertion.py:780 _pair_candidates` | 57267 | 0.646 | 36.3% |
| `vrp/insertion.py:498 exact_feasible` | 4470 | 0.193 | 10.9% |
| `vrp/insertion.py:285 __init__` | 10079 | 0.162 | 9.1% |
| `'append' of 'list' objects` | 835426 | 0.112 | 6.3% |
| `vrp/insertion.py:597 best_insertion` | 57267 | 0.108 | 6.1% |
| `vrp/insertion.py:182 single_trip_loads` | 10079 | 0.094 | 5.3% |
| `vrp/insertion.py:961 regret_repair` | 302 | 0.091 | 5.1% |
| `vrp/insertion.py:427 fits` | 57267 | 0.065 | 3.7% |
| `vrp/insertion.py:1002 evaluate` | 49185 | 0.037 | 2.1% |
| `builtins.len` | 218732 | 0.029 | 1.7% |
| `builtins.sorted` | 49679 | 0.024 | 1.3% |
| `builtins.sum` | 9802 | 0.020 | 1.1% |

**native**, 300 iterations, 0.13 s under the profiler

| Function | Calls | Own time, s | Share |
| --- | ---: | ---: | ---: |
| `'repair' of 'mobiroute_native.VrpKernel' objects` | 302 | 0.027 | 21.3% |
| `builtins.sum` | 9175 | 0.014 | 11.3% |
| `'eject_insert' of 'mobiroute_native.VrpKernel' objects` | 105 | 0.011 | 8.3% |
| `builtins.sorted` | 1895 | 0.005 | 4.0% |
| `vrp/insertion.py:864 _longer_leg` | 1039 | 0.005 | 4.0% |
| `vrp/alns.py:291 <genexpr>` | 48846 | 0.005 | 4.0% |
| `vrp/insertion.py:910 remove_requests` | 301 | 0.005 | 3.7% |
| `vrp/alns.py:257 worst` | 60 | 0.005 | 3.6% |
| `builtins.len` | 30493 | 0.003 | 2.5% |
| `vrp/alns.py:245 related` | 2500 | 0.003 | 2.5% |
| `vrp/solution.py:195 evaluate` | 228 | 0.003 | 2.1% |
| `vrp/alns.py:310 shaw` | 64 | 0.002 | 1.7% |

## a3-24 (24 orders)

**python**, 300 iterations, 11.01 s under the profiler

| Function | Calls | Own time, s | Share |
| --- | ---: | ---: | ---: |
| `vrp/insertion.py:498 exact_feasible` | 73393 | 8.309 | 75.4% |
| `'append' of 'list' objects` | 13403932 | 1.620 | 14.7% |
| `vrp/insertion.py:780 _pair_candidates` | 12952 | 0.325 | 3.0% |
| `vrp/insertion.py:597 best_insertion` | 12952 | 0.105 | 1.0% |
| `vrp/insertion.py:673 route_exact` | 73393 | 0.097 | 0.9% |
| `'get' of 'dict' objects` | 582349 | 0.089 | 0.8% |
| `vrp/insertion.py:578 <genexpr>` | 247529 | 0.052 | 0.5% |
| `vrp/insertion.py:581 _splice` | 75235 | 0.050 | 0.5% |
| `vrp/insertion.py:285 __init__` | 2745 | 0.048 | 0.4% |
| `builtins.all` | 62417 | 0.043 | 0.4% |
| `vrp/insertion.py:961 regret_repair` | 301 | 0.043 | 0.4% |
| `builtins.len` | 206281 | 0.030 | 0.3% |

**native**, 300 iterations, 0.15 s under the profiler

| Function | Calls | Own time, s | Share |
| --- | ---: | ---: | ---: |
| `'repair' of 'mobiroute_native.VrpKernel' objects` | 301 | 0.117 | 75.8% |
| `builtins.sum` | 3923 | 0.004 | 2.8% |
| `vrp/insertion.py:910 remove_requests` | 300 | 0.002 | 1.6% |
| `vrp/insertion.py:864 _longer_leg` | 555 | 0.002 | 1.5% |
| `vrp/alns.py:291 <genexpr>` | 25852 | 0.002 | 1.4% |
| `vrp/alns.py:257 worst` | 65 | 0.002 | 1.4% |
| `vrp/solution.py:195 evaluate` | 309 | 0.002 | 1.2% |
| `builtins.sorted` | 1066 | 0.001 | 0.9% |
| `builtins.len` | 15984 | 0.001 | 0.9% |
| `vrp/alns.py:493 _step` | 300 | 0.001 | 0.8% |
| `vrp/alns.py:603 _anneal` | 1 | 0.001 | 0.8% |
| `vrp/native.py:139 repair` | 301 | 0.001 | 0.8% |

Reading: on the Python reference the insertion scan and the route-state rebuilds dominate, which is what moved to Rust. On the Rust kernel one call (`VrpKernel.repair`) holds the whole regret repair, and the rest of the table is what still runs in Python: destroy operators, cost bookkeeping, local search, the merge and vehicle-type operators. The largest of those is the next candidate for the kernel.
