# Architecture

[Русская версия](architecture.ru.md)

```mermaid
flowchart LR
  subgraph input[Input]
    B[Benchmark files<br/>Solomon · Li&Lim · Sartori-Buriol · Cordeau · VRPLIB]
    J[JSON instance<br/>mobiroute.vrp.v1]
    GEO[Coordinates<br/>mobiroute.vrp.geo.v1]
    OSRM[(OSRM table service<br/>optional)]
    G[Generators<br/>cargo · DC · shuttle · plant day]
  end
  subgraph vrp[mobiroute.vrp]
    M[model<br/>frozen data + validation]
    C[insertion.Compiled<br/>flat arrays]
    R[regret repair<br/>Python reference]
    K[VrpKernel<br/>Rust, same output]
    A[ALNS<br/>ruin · repair · SA · guided ejection]
    MG[merge · trips · fleet<br/>two routes on one vehicle · new trips<br/>types and refusals in one assignment]
    LS[local_search<br/>TW segments · 2-opt* · 2-opt]
    SP[setpart<br/>route pool · CP-SAT / MIP]
    TR[traffic<br/>speeds by time of day]
    X[exact<br/>CP-SAT per-vehicle circuits]
    O[ortools_baseline<br/>Routing PCI + GLS]
    L[lateness<br/>bisection · LP]
    T[realtime<br/>freeze · insert · re-optimise]
    V[verify + schedule<br/>Bellman-Ford, certificates]
    GM[geo<br/>great-circle, OSRM or Valhalla truck matrices · access zones]
    SH[sheets<br/>driver's schedule · CSV · Markdown]
    KP[kpi<br/>empty km · beta · gamma · time on duty]
  end
  B --> M
  J --> M
  G --> M
  GEO --> GM
  OSRM -.-> GM
  GM --> M
  M --> C --> R
  C --> K
  R --> A
  K --> A
  A --> MG
  A --> LS
  A --> SP
  TR --> C
  TR --> V
  M --> X
  M --> O
  A --> V
  X --> V
  O --> V
  T --> A
  T --> V
  V --> OUT[plan · cost · SVG<br/>or certificate]
  V --> SH --> SHEETS[route sheets<br/>CSV · Markdown · Gantt SVG]
  SH --> KP --> KPI[fleet indicators<br/>kpi.md · verdict.json]
```

## Packages

| Package | Role |
| --- | --- |
| `vrp` | rich VRP engine: model (rests, reload stops, speed profiles), readers, input in coordinates with offline or OSRM matrices, constant-time insertion tests, ALNS, a new trip as a place for an order, merges that may free a busy vehicle, vehicle types and refusals chosen in one assignment, moves inside a route when waiting is paid, VRPTW local search, exact re-sequencing of short routes, set partitioning and its LP duals (order prices, vehicle rents), the price of every window an order could be promised and the promises worth moving together, exact CP-SAT, OR-Tools baseline, lateness, live dispatch with drivers' breaks, verifier, route sheets, fleet indicators, SVG |
| `benchmarks` | Cordeau (2006) as published: exact CP-SAT and MIP on SCIP/HiGHS/CBC, LP bound, Bellman-Ford verifier; a check that keeps non-comparable gaps out of reports |
| `domain`, `solvers`, `dispatch`, `validation` | paratransit DARP kernel ([darp-kernel.md](darp-kernel.md)) |
| `adapters` | synthetic paratransit days, Cordeau adapter, fingerprints |
| `reporting` | JSON, Markdown, CSV, SVG |
| `native/mobiroute_native` | Rust (PyO3): `VrpKernel` for the rich VRP (rests whole or split, reloads, rush hours), the search for promises to move, the assignment of vehicle types, `InsertionEngine` for the paratransit kernel |

## Design decisions

### One verifier, no trust in solvers

Heuristics, CP-SAT, the MIP and
OR-Tools only *propose* plans. `vrp.verify` rebuilds loads from demands,
timing from the difference-constraint graph and cost from the matrices. A
solver's own objective is reported, never used.

### Reference implementation plus kernel

The repair step is written twice:
readable Python and a Rust port that keeps every floating-point expression in
the same order, the same tie-breaking and the same SplitMix64 noise stream.
Tests require identical plans, down to whole ALNS trajectories, so the fast
path cannot drift from the specification.

### Heuristic first, proof second, both reproducible

For small instances
`vrp-solve --solver exact` gives CP-SAT the best of four ALNS plans as a hint
and adds a cold run when the warm one proves nothing; the cheapest verified
plan wins. Both runs stop on CP-SAT's deterministic time with one interleaved search,
so a result repeats on another machine, which a wall-clock limit cannot
promise. The pattern comes from the SynAPS scheduling core (its ADR on
strict determinism).

### Constant-time tests, exact checks when needed

Windows, capacity vector,
skills and the shift cap are decided by slack arithmetic; ride limits (which
couple two stops) go to Bellman-Ford for the cheapest candidates only.

### Live state as a static instance

Dispatch freezes what is already
driven, and re-optimises the rest by writing it as an ordinary instance: a
vehicle's position becomes its depot, orders on board become depot deliveries
locked to it by a private skill. Every solver in the package then works on
live state without special cases.

### Rules are data; a solver says what it does not model

Rests, reload stops
and speed profiles live in the instance. The heuristics, the Rust kernel and
the verifier implement them; the OR-Tools baseline and the exact model refuse
such instances with an error code instead of silently ignoring a rule. The
dispatcher plans rests (insertion policy) and refuses reload stops and speed
profiles the same way.

### Input at the edge, one model inside

Coordinates, road matrices and
place names are resolved once by `vrp.geo` into an ordinary `Instance` plus a
list of places; no solver knows about latitude or OSRM. A road-matrix source
is a function `points, profile -> (minutes, kilometres)`, so another routing
engine is one function, and tests replace the HTTP call with a fake.

### Outputs read the verified plan, not the solver

Route sheets take their
times from the constraint system the verifier checks (`compact_schedule`:
the latest departure that still returns earliest, a shortest schedule by
Lemma 4 of the formulation) and their costs from the cost model, so the sheets
of a plan add up to its verdict.

### Small instances reproduce, large ones scale

Below 400 requests every
operator runs its full scan, so each published table reproduces bit for bit;
from 400 requests the search switches to granular mode (removal gains from
the arcs around a stop, local search seeded by the routes that changed).
The objective memoizes route costs either way; the Rust kernel keeps the
same arithmetic as the Python reference in both modes.

### Deterministic runs

Seeds everywhere, SHA-256 of instance bytes in every
benchmark row, one thread unless stated, CP-SAT with one worker on the
literature instances.

### Errors are codes

Every input problem raises a `ValueError` whose message
starts with a stable code (`GEO_UNKNOWN_DEPOT:van`, `VRP_CAPACITY_INVALID:van`,
`SHEETS_NEED_A_FEASIBLE_PLAN`); the CLI prints it in one line to stderr and
exits with status 2. Whole numbers in a file are never rounded: `2.7`, `true`
and `"6"` are errors. `vrp-solve` exits 0 for a verified plan that serves
every mandatory order, 2 for refused input or a plan that breaks a rule, and
3 for a verified plan that leaves mandatory orders without a vehicle (it
lists them). A missing Rust build is one line with the command that makes it.

### Hostile input is ordinary input

JSON readers accept `NaN` and
`Infinity`, and `NaN` passes every check written as `value < 0`, so the
model checks what each number may be: amounts finite and not negative, clock
times finite, `+inf` only for "no limit". The verifier takes plans from
anywhere and never raises on them: an unknown vehicle type, node or request
index is a violation, and the cost covers only the well-formed routes. A
panic in the Rust kernel unwinds into a Python exception instead of aborting
the process. A test module (`tests/test_vrp_robustness.py`) keeps these
properties, with Hypothesis feeding the verifier arbitrary plans.

## Paths through the code

* `mobiroute vrp-solve --instance F --solver alns` → `io.load_benchmark` →
  `alns.solve` (construction by regret-2 → anneal → route elimination →
  anneal) → `verify.verify` → `sheets.route_sheets` → `kpi.plan_kpi` →
  `solution.json`, `verdict.json` (with a `kpi` block), `kpi.md`, `routes.svg`.
* `mobiroute vrp-solve --geo day.geo.json [--osrm URL] --sheets` →
  `geo.load` (offline or OSRM `table` matrices, reload stops for multi-trip
  types) → `alns.solve` → `verify.verify` → `sheets.route_sheets`
  (`schedule.compact_schedule` per route) → `route-sheets.csv`,
  `route-sheets.md`, `route-sheets.svg`.
* `mobiroute vrp-solve --geo day.geo.json --prices` → `prices.solve_with_prices`
  (`alns.Alns` with the route pool kept → `prices.shadow_prices`: the pool's
  LP dual on GLOP, then a second LP over the optimal face) → `prices.json`,
  `prices.md`.
* `mobiroute vrp-dispatch --day plant --policy insertion+alns` →
  `realtime.Dispatcher.run` → per order `_insert` (≈0.1 ms), every 30 min
  `snapshot` → `alns.solve(initial=current plan)` → `_apply_if_breaks_hold`:
  the proposal replaces the plan only when the original day verifies and its
  verified cost falls; the reported gain is that fall.
* `mobiroute vrp-dispatch --day plant --rests` → per order `_insert` with
  the driving done so far (`_driver`) → `_place` puts the break into the
  part not yet driven (Lemma 1c: whole, or 15 + 30 using a planned wait).
  `snapshot` copies that driving onto the vehicle (`prior_driving`,
  `break_taken`), so ALNS proposes only a suffix the lemma allows.
  `_apply_if_breaks_hold` keeps it when the original day verifies and the
  cost falls. OR-Tools refuses the day. The verifier checks the final routes.
* `mobiroute literature-benchmark --instance a2-16.txt` →
  `cordeau_exact.solve_exact_cpsat` → `verify_routes` → gated literature report.
