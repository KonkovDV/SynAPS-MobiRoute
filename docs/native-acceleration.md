# Profiling and the Rust kernels

[Русская версия](native-acceleration.ru.md)

Two hot paths are compiled with PyO3 (`native/mobiroute_native`):

| Kernel | Used by | Python reference | Parity tests |
| --- | --- | --- | --- |
| `VrpKernel` (`src/vrp.rs`) | `mobiroute.vrp`: regret repair, insertion tests, exact route timing (rests, split breaks, reload stops, time-dependent travel), guided ejection | `vrp/insertion.py`, `Alns._eject_insert` | `tests/test_vrp_native.py` — identical plans and ALNS trajectories, including rests, reloads, split breaks and rush hours |
| `InsertionEngine` (`src/lib.rs`) | paratransit kernel: greedy, beam, ALNS, online insertion | `solvers/insertion_kernel.py` (structure-of-arrays oracle) | `tests/test_insertion_kernel.py`, `test_native_*` |

Without the extension the rich-VRP engine falls back to Python and gives the
same plans, only slower. `MOBIROUTE_DISABLE_NATIVE=1` forces the fallback;
an extension whose version does not match the bridge (`KERNEL_ABI`) is
ignored rather than trusted. Rests, split breaks, reload stops and
time-dependent travel take the same path: the kernel when it is present, the
Python reference otherwise. The paratransit solvers require the extension.

```bash
python -m pip install maturin
python -m maturin develop --release --manifest-path native/mobiroute_native/Cargo.toml
```

## How the rich-VRP engine got fast

Every step started from a profile (`cProfile`, sorted by own time), not from a
guess.

1. Pure Python, PDPTW. `_pair_candidates` (the pickup/delivery scan) and
   route-state rebuilds took most of the time: about 2 ms per ALNS iteration on
   100-customer instances. Acceptable for a reference, not for production.
2. Pure Python, DARP. 94% of the time went into exact ride-limit checks,
   and a third of that was allocating 1.75 M labelled arc objects. A flat
   three-list Bellman-Ford (`insertion.exact_feasible`) cut an iteration from
   15.6 to 9.1 ms with the same answers (checked against the labelled version
   on 720 random sequences).
3. Rust repair. The whole regret-k repair moved to `VrpKernel` — one call
   per ALNS iteration instead of thousands of evaluations from Python. Every
   floating-point expression keeps the Python evaluation order, ties break the
   same way and the noise comes from the same SplitMix64 stream, so the two
   backends return identical plans.
4. The next bottleneck was in Python. With repair in Rust, Shaw removal
   dominated: it re-sorted all orders by relatedness for every removed order.
   Relatedness is static, so each order's ranked neighbour list is computed
   once and cached: R101 went from 0.59 to 0.32 ms per iteration.
5. Guided ejection. One ejection step made about 200 Python→Rust calls
   (1.1 ms). The whole scan moved into `VrpKernel.eject_insert`: one call per
   step, same choice as the Python reference.
6. A thousand customers. On X-n1001-k43 (60 s, one thread) the profile
   showed full scans everywhere: worst removal over every stop, local search
   over every route, Shaw removal and served-request lookups over all orders.
   From 400 requests the search now works on granular neighbourhoods (removal
   gains from the arcs around a stop, local search from the routes that
   changed), the objective memoizes route costs, and the Rust regret-k picks
   the k smallest costs by linear selection instead of sorting. Iterations a
   minute went from 8,577 to 24,748 and the gap to the best known from 5.75%
   to 3.4%. Instances under 400 requests keep their full scans, so their
   published trajectories do not change.

7. Rush hours and split breaks. Until 0.5 an instance with a speed
   profile or a split break fell back to Python. The profile of a cargo day
   with rush hours put 80% of the time in `traffic.arrive`,
   `traffic.candidates` and `traffic.forward`; a store day with split breaks
   spent it in `exact_feasible`. The kernel now takes each type's speed
   profile and split: `arrive` and `depart_by` of the Ichoua–Gendreau–Potvin
   model (`partition_point` in place of `bisect`), the forward and backward
   passes, the insertion scan and the exact checks, in the Python order of
   operations. Over 300 iterations the time fell from 3.66 to 0.57 s with rush
   hours and from 1.26 to 0.24 s with split breaks, and the plans are identical.
8. Unwinding without paying for it. The release profile used
   `panic = "abort"`: a kernel bug would have killed the Python process
   that hosts it, a web worker for instance. With `unwind` PyO3 turns a
   panic into a Python exception, but the DARP case lost about 9%: the
   Bellman-Ford loop shared a frame with owned vectors, so every index check
   carried a landing pad. The loop moved into a function over borrowed
   slices with iterator walks over the arc lists. Median of five runs on
   Cordeau a4-48: 2.86 ms an iteration with unwind before, 2.63 with abort,
   2.45 after the change.

Current cost per iteration ([benchmarks/vrp-speed.md](benchmarks/vrp-speed.md),
`python benchmark/measure_vrp_speed.py`): Rust is 10× faster on Solomon R101,
14× on a Sartori–Buriol PDPTW, 42× on Cordeau DARP (exact ride checks), 6.5×
on a cargo day with rush hours and 5.5× on a store day with split breaks,
with identical plans. On the 8-type cargo day it is 5.4×: there the operators
that still run in Python (vehicle-type assignment, route merges) are the next
bottleneck and the first candidates for the kernel. On R101 the local
search, also Python, costs about 10% of an iteration. The ratios move with
the machine: the table was rerun for 0.6 on a faster one, where the Python
side gained more than the Rust side.

## How the paratransit kernel got fast

`stress_200` (200 vehicles, 3200 requests, seed 42, one thread):

| Version | Day-ahead greedy | Full pipeline* |
| --- | ---: | ---: |
| 0.2.7 | 47.9 s | 67.6 s |
| 0.3.0 | 2.8 s | 13.1 s |

\*day-ahead, batch disruption, traffic delay, eight urgent inserts.

cProfile put 56% of greedy time into `pooling_stops_violate`, which rebuilt the
request map for every candidate; the map is now passed in. The Rust side keeps
a persistent fleet per solve (`set_fleet`, `score_stored`, `commit_insert`),
reuses the prefix state of the route when scanning `(i, j)`, scores vehicles
in parallel with rayon and forks copy-on-write for online insertion. A trip is
one 64-byte row, because scoring reads one trip at a time.

## What did not help

* Splitting fleet scoring into "empty vehicles first, then loaded vehicles
  under a duration cap" made one rayon call into several and lost about 1 s
  on `stress_200`.
* A GPU would not pay off: the paratransit matrix is 13×13, the insertion test
  is sequential and branchy, and transfer and launch costs would dominate. GPU VRP solvers win by
  evaluating many independent neighbourhood moves at once, which is a
  different algorithm.

Timings are samples on one machine (Linux x86_64, Python 3.13), not an SLA.
