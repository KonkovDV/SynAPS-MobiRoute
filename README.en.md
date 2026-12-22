# SynAPS-MobiRoute

[Русская версия](README.md) · [Site with interactive examples](https://konkovdv.github.io/SynAPS-MobiRoute/?lang=en)

The program decides which vehicle takes which order, in what sequence and at
what time. A verifier, independent of the search, then checks that each trip
can be driven; when one cannot, it names the rules that conflict and says how
many minutes are missing.

For a five-minute read, start with [docs/reading.md](docs/reading.md): the
decision the program makes, which method suits the size of the problem and
the time allowed for an answer, and what the model covers.
The page is in Russian, with a short English summary at the end. It also
works through a synthetic plant shift (seed 11): 134 of 140 orders are served
when they arrive during the day, and 138 of 140 when all of them are known in
the morning. Every number reproduces with one command on public benchmarks
and synthetic days; the next step is a pilot on a carrier's data.

In standard terms, the model covers VRPTW, PDPTW and DARP, with time windows
at pickup and delivery, pickup-and-delivery pairs, loads with weight, volume
and pallets, own and hired vehicles of several types, drivers' driving-time
rules, several trips per shift and travel speeds that change over the day.
The examples are a city freight day, transport requests from plant workshops
and an employee shuttle. The solvers are tested on public benchmarks.

The main method is ALNS. Its hot path (inserting orders and checking
schedules, rush hours and split breaks included) is written in Rust and
returns exactly the same plans as the reference implementation in Python.
Small instances are solved exactly with CP-SAT and MIP models (SCIP, HiGHS,
CBC), and OR-Tools Routing runs on the same model for comparison. The
verifier recomputes every plan, wherever it comes from.

[![CI](https://github.com/KonkovDV/SynAPS-MobiRoute/actions/workflows/ci.yml/badge.svg)](https://github.com/KonkovDV/SynAPS-MobiRoute/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![Rust](https://img.shields.io/badge/kernel-Rust%20%2B%20PyO3-orange.svg)](native/mobiroute_native)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/KonkovDV/SynAPS-MobiRoute/badge)](https://scorecard.dev/viewer/?uri=github.com/KonkovDV/SynAPS-MobiRoute)
[![Slides: PDF](https://img.shields.io/badge/slides-PDF-B94A17.svg)](site/deck/SynAPS-MobiRoute.en.pdf)
[![Slides: PowerPoint](https://img.shields.io/badge/slides-PPTX-1F6FCF.svg)](site/deck/SynAPS-MobiRoute.en.pptx)

![Verified optimal plan for the Cordeau a2-16 instance](docs/img/a2-16-routes.svg)

## Slides

[![Cover of the deck: ‘Routes for a mixed fleet’, 23 slides](site/deck/en/01.webp)](site/deck/SynAPS-MobiRoute.en.pdf)

Twenty-three slides for a meeting or a send-out: the problem and why it
matters now, the evidence, a comparison with OR-Tools, PyVRP, VROOM and
Yandex Routing, the effect in kilometres and roubles, world practice, the
route to a carrier and the pilot. Every figure links to the document that
checks it; the PDF has a bookmark per slide and tags for screen readers.
[PDF](site/deck/SynAPS-MobiRoute.en.pdf) ·
[PowerPoint with speaker notes](site/deck/SynAPS-MobiRoute.en.pptx) ·
[Russian slides](site/deck/SynAPS-MobiRoute.ru.pdf) ·
[all slides on the site](https://konkovdv.github.io/SynAPS-MobiRoute/?lang=en#deck).
One script builds both languages from [deck/facts.json](deck/facts.json); see
[deck/README.md](deck/README.md).

## Quick start

```bash
python -m pip install -e ".[dev]"
python -m pip install maturin
python -m maturin develop --release --manifest-path native/mobiroute_native/Cargo.toml
```

The freight engine (`vrp-solve`, `vrp-dispatch`) does not need the Rust
kernel: without it, Python computes the same plans, only more slowly. The
passenger kernel needs it for the `fifo`, `greedy`, `beam`, `alns` and `rhc`
heuristics and for `demo`. If the kernel is not built, the CLI says in one
line how to build it, and `nearest` and `cpsat` still run.

```bash
# a freight day: 120 orders, own and hired vehicles, an SVG route map
mobiroute vrp-solve --generate cargo --orders 120 --out-dir out-cargo --svg

# a day given in coordinates -> route sheets (CSV, Markdown, a Gantt chart)
mobiroute vrp-solve --geo examples/chelny-day.geo.json --sheets --lang en --out-dir out-chelny

# check a plan from another system: exit codes 0, 2, 3 and reasons in minutes
mobiroute vrp-verify --instance examples/transfer.json --plan examples/transfer-plan.json --lang en

# a day from 1C or Excel tables -> the engine's format -> a plan; the method by size and budget
mobiroute vrp-import --orders examples/csv/orders.csv --vehicles examples/csv/vehicles.csv --depots examples/csv/depots.csv --out out-csv/day.geo.json --lang en
mobiroute vrp-solve --geo out-csv/day.geo.json --solver auto --sheets --lang en --out-dir out-csv

# the HTTP service next to a platform: GET /healthz, POST /v1/solve, POST /v1/verify
mobiroute serve --port 8080          # or: docker build -t mobiroute . && docker run -p 8080:8080 mobiroute

# Cordeau a2-16: the exact CP-SAT model and a check of the plan
mobiroute literature-benchmark --instance benchmark/instances/cordeau/a2-16.txt --out-dir out-a2 --svg

pytest          # fast test suite; exact MIP models: pytest -m slow
```

From Python:

```python
from mobiroute.vrp import AlnsConfig, load_benchmark, solve

inst, sha256 = load_benchmark("benchmark/instances/solomon/R101.txt")
result = solve(inst, AlnsConfig(time_limit=10, seed=1))
print(result.verdict.summary())
```

## Model

An order is a pickup-and-delivery pair, a delivery loaded at the depot or a
collection brought back to it. Demand is a vector of any length (kg, m³,
pallets) and vehicle requirements are skills: refrigeration, a tail lift, ADR.
A vehicle type sets the number of vehicles, capacity, depot, shift, speed
profile, hire fee and prices per kilometre and per hour. A hired type differs
from an own one only in price, so the solver hires vehicles of whichever class
the own fleet runs short of. The objective is money: hire fees, distance, time
and penalties for orders left out.

Operating rules are constraints of the model, not corrections applied after
solving:

- a 45-minute break, whole or split into 15 and 30 minutes, after at most
  4.5 hours of driving, and at most 9 hours of driving per daily period (EU
  Regulation 561/2006; Russian Ministry of Transport Order No. 160 of
  14.04.2026, points 8 and 11, which replaced Order No. 424 from
  1 September 2026). The model allows one break per route and does not use
  the extension to 10 hours allowed twice a week;
- several trips per shift with a reload at the depot;
- speeds by time of day (the Ichoua, Gendreau and Potvin model, FIFO);
- zones closed to vehicles by gross weight, axle load, height or type;
- a ride-time limit for a pair and a limit on shift length.

The formal model and proofs are in
[docs/mathematical-formulation.md](docs/mathematical-formulation.md), and the
freight model is described in detail in [docs/cargo-vrp.md](docs/cargo-vrp.md)
(in Russian, with an English summary).

## Algorithms

| Method | Used for | Proves optimality |
| --- | --- | --- |
| Regret-k insertion with O(1) checks and ALNS: random, worst, Shaw, SISR and route removal, simulated annealing, adaptive weights | the main search | no |
| Guided ejection (Nagata, Bräysy 2009) | fewer vehicles | no |
| Vehicle types of finished routes as a transportation problem (min-cost flow) | mixed fleets | yes, for the given routes |
| Merging two routes onto a vehicle of another type, chaining trips through the depot | mixed fleets, several trips | no |
| Local search: relocate, swap, 2-opt*, 2-opt with time-window segments (Vidal et al. 2013) | every new best VRPTW plan | no |
| Exact re-sequencing of a short route (up to 9 stops): all stop orders, pruned by windows, capacity and cost | an order that one insertion cannot place because a stop on the route has to move too | yes, for one route when the search stays within 20,000 nodes |
| Set partitioning over the route pool (CP-SAT, SCIP, HiGHS, CBC) | recombining routes found so far | over the pool only |
| The dual of its LP relaxation (GLOP) | prices of orders, rents of vehicle types | for the LP |
| CP-SAT, one circuit per vehicle | small instances with any constraint of the model | yes |
| CP-SAT warm-started from the best of four ALNS plans plus a cold run, both deterministic (a pattern from the SynAPS core) | `vrp-solve --solver exact`: a plan never worse than the heuristic one, the same on any machine; `--solver auto` takes this mode up to 16 orders with at least 10 s of budget on a day without rests, reloads or traffic, ALNS otherwise, and prints why | when time allows |
| Compact MIP of Furtado, Munari and Morabito (2017) on SCIP, HiGHS, CBC | lower bounds, comparing solvers | yes |
| OR-Tools Routing (PARALLEL_CHEAPEST_INSERTION + GUIDED_LOCAL_SEARCH) | a baseline for comparison | no |
| Insertion into the part of a plan not yet driven, with the driver's break under Order No. 160 | orders arriving during the day | no |

A solver that does not support a rule of the instance (OR-Tools and the exact
model know nothing about breaks and trips, for example) refuses the instance
with an error code instead of returning a plan that silently breaks the rule.

## Results

| What was measured | Result | Table |
| --- | --- | --- |
| Cordeau a2-16, exact models | CP-SAT proves the published optimum 294.25 in under a second, SCIP in about 26 s, HiGHS in 40 s. CBC is still 20% off after 60 s. The LP relaxation of the compact model gives only 85.27: the big-M is weak. ALNS reaches the same optimum in about 3 s | [solver-lab-a2-16](docs/benchmarks/solver-lab-a2-16.md) |
| 130 public instances | every plan passed the verifier. Solomon: the best-known vehicle count on all 56 instances, median distance gap 0.50%, worst 7.0%. Cordeau: the published optimum on 19 of 48, mean gap 0.50% | [vrp-public-benchmarks](docs/benchmarks/vrp-public-benchmarks.md) |
| ALNS against proven optima | 40 random instances of the full model (2–3 vehicle types, capacity vector, skills, ride limits, shifts) with optima proven by CP-SAT: ALNS finds the optimum on all 40. Where leaving an order out pays, it finds the optimum on all 90 | [exact-vs-alns](docs/benchmarks/exact-vs-alns.md) |
| ALNS at 14 orders | 20 instances where some orders have to be refused: ALNS reaches the best known plan on 17 of 20, worst gap 2.2%; twelve longer runs with other seeds help to set that bar. CP-SAT started from the ALNS plan is never worse than it, and a cold CP-SAT run is worse on 12 of 20; every run repeats bit for bit | [warm-start](docs/benchmarks/warm-start.md) |
| OR-Tools at equal time | 18 instances, 10 s each, both plans checked by the same verifier: ALNS is better on 12, equal on 6, worse on none. Mixed-fleet freight days come out 14–15% cheaper with one vehicle fewer | [ortools-vs-alns](docs/benchmarks/ortools-vs-alns.md) |
| PyVRP, VROOM, jsprit | Solomon, vehicles first: the best-known vehicle count on 56 of 56 instances, against 50 for PyVRP, 32 for VROOM and 30 for jsprit. On 1000 customers ranked by distance alone PyVRP is ahead: +1.2% to the best known against +2.9% for this engine | [solvers](docs/benchmarks/solvers.md) |
| Rust kernel | faster than the Python reference with bit-identical plans: 12× on VRPTW, 14× on PDPTW, 39× on DARP with ride limits. On a freight day with eight vehicle types it is 8.5×, with rush hours 12×, on a day with split breaks 8× | [vrp-speed](docs/benchmarks/vrp-speed.md) |
| Profiling | on a 1000-customer instance, fixes guided by a `cProfile` table gave 2.9× more iterations a minute and cut the gap to the best known from 5.75% to 3.4% | [native-acceleration](docs/native-acceleration.md) |
| Orders during the day | 95% of new orders are answered within 0.4 ms. Under the 4.5 h / 45 min rule the dispatcher places the breaks itself: 3 breaks on the plant day, 119 orders accepted against 120 without the rule, every route verified | [realtime-dispatch](docs/benchmarks/realtime-dispatch.md) |
| Knowing moves earlier | a synthetic in-plant shift, 140 moves, three days. A move announced 60 minutes before the load is ready cuts the distance by 17–18% and the empty distance by 30–32%; a shift plan in the morning, by 23–31% and 46–52%, and six vehicles serve the same volume instead of nine. Re-optimising without new information gives −6% to +3%: the gain comes from knowing early | [plan-ahead](docs/benchmarks/plan-ahead.md) |
| Operating rules | a plan made without the 4.5 h / 45 min rule leaves 2–9 routes a day with no room for a break. Two trips cover 60 of 60 stores, one trip only 52–55. A plan made on free-flow speeds runs late on 9–13 routes in rush hour | [rules](docs/benchmarks/rules.md) |
| Spread over seeds | 19 Solomon R2 and RC2 instances, 5 seeds each; the effect of local search is significant by the Wilcoxon test, p = 0.006 | [seed-study](docs/benchmarks/seed-study.md) |

Measured on one machine: Linux x86_64, Python 3.13, one thread. Every table is
written by a script in `benchmark/` (commands in
[benchmark/README.md](benchmark/README.md)). With the same settings and seed a
rerun gives the same costs to the cent; timings depend on the machine.

## How it fits together

```mermaid
flowchart LR
  T[CSV tables from 1C and Excel] -->|vrp-import| A
  A[Orders and fleet: JSON, VRPLIB or coordinates] --> G[Matrices: offline, OSRM or Valhalla]
  G --> B[Model and input checks]
  B --> C{Solvers}
  C --> D[ALNS: regret insertion, removal, annealing, guided ejection]
  D <--> K[Rust kernel]
  D --> M[Route merges, local search, set partitioning]
  C --> E[Exact models: CP-SAT, MIP on SCIP and HiGHS]
  C --> O[OR-Tools Routing]
  C --> R[Dispatcher for orders during the day]
  D --> V[Verifier]
  E --> V
  O --> V
  R --> V
  V -->|feasible| P[Plan, cost, map, route sheets]
  V -->|infeasible| H[Certificate: conflict and missing minutes]
  V --> S[Methods and outside plans compared: paired statistics]
```

### Where things are

| What | Code |
| --- | --- |
| The model: orders, vehicle types, rules | [vrp/model.py](src/mobiroute/vrp/model.py) |
| Insertion with O(1) window, capacity and shift checks | [vrp/insertion.py](src/mobiroute/vrp/insertion.py), in Rust [vrp.rs](native/mobiroute_native/src/vrp.rs) |
| ALNS and guided ejection | [vrp/alns.py](src/mobiroute/vrp/alns.py) |
| Local search, route merges, vehicle types, new trips, exact re-sequencing of short routes, waiting that is paid for | [vrp/local_search.py](src/mobiroute/vrp/local_search.py), [vrp/merge.py](src/mobiroute/vrp/merge.py), [vrp/fleet.py](src/mobiroute/vrp/fleet.py), [vrp/trips.py](src/mobiroute/vrp/trips.py), [vrp/reseat.py](src/mobiroute/vrp/reseat.py), [vrp/reorder.py](src/mobiroute/vrp/reorder.py) |
| Set partitioning and dual prices | [vrp/setpart.py](src/mobiroute/vrp/setpart.py), [vrp/prices.py](src/mobiroute/vrp/prices.py) |
| The price of a promised time, the promises worth moving, discounts for it | [vrp/promise.py](src/mobiroute/vrp/promise.py), [vrp/bundles.py](src/mobiroute/vrp/bundles.py), in Rust [bundles.rs](native/mobiroute_native/src/vrp/bundles.rs), [vrp/consent.py](src/mobiroute/vrp/consent.py) |
| Exact CP-SAT and MIP models | [vrp/exact.py](src/mobiroute/vrp/exact.py), [benchmarks/cordeau_exact.py](src/mobiroute/benchmarks/cordeau_exact.py) |
| OR-Tools Routing on the same model | [vrp/ortools_baseline.py](src/mobiroute/vrp/ortools_baseline.py) |
| Verifier and the driver's schedule | [vrp/verify.py](src/mobiroute/vrp/verify.py), [vrp/schedule.py](src/mobiroute/vrp/schedule.py) |
| Breaks, trips, traffic | [vrp/schedule.py](src/mobiroute/vrp/schedule.py), [vrp/traffic.py](src/mobiroute/vrp/traffic.py) |
| Orders during the day, with drivers' breaks | [vrp/realtime.py](src/mobiroute/vrp/realtime.py) |
| Fleet indicators: empty kilometres, beta, gamma, time on duty | [vrp/kpi.py](src/mobiroute/vrp/kpi.py) |
| Input in coordinates, route sheets | [vrp/geo.py](src/mobiroute/vrp/geo.py), [vrp/sheets.py](src/mobiroute/vrp/sheets.py) |
| Input from CSV tables (1C, Excel) | [vrp/tabular.py](src/mobiroute/vrp/tabular.py) |
| The method for a day's size, budget and rules | [vrp/method.py](src/mobiroute/vrp/method.py) |
| Methods and outside plans compared with statistics | [vrp/compare.py](src/mobiroute/vrp/compare.py) |
| HTTP service: plan a day, verify any plan, Kubernetes probes | [service.py](src/mobiroute/service.py), [Dockerfile](Dockerfile) |
| Benchmark scripts | [benchmark/](benchmark) |
| Tests | [tests/](tests) |

The project started as a planning kernel for transporting passengers with
reduced mobility (DARP with quotas, priorities and trained drivers). That
kernel is still in the repository and is described in
[docs/darp-kernel.md](docs/darp-kernel.md).

## Some mathematics

The objective is cost, not kilometres. Vehicle type $`k`$ has a hire fee $`f_k`$
(zero for an own vehicle), a price per kilometre $`c^d_k`$ and per hour
$`c^t_k`$; an order $`r`$ left out costs a penalty $`\pi_r`$:

```math
\min \sum_{\text{routes}} \Big( f_k + c^d_k \sum d_{ij} + c^t_k \big(\textstyle\sum t_{ij} + \sum s_i\big) \Big) \;+\; \sum_{r\ \text{unserved}} \pi_r
```

For a fixed order of stops the schedule is a system of difference
constraints on the service starts $`B_i`$:

```math
e_i \le B_i \le l_i, \qquad
B_{i+1} \ge B_i + s_i + t_{i,i+1}, \qquad
B_{d_r} - B_{p_r} - s_{p_r} \le L_r, \qquad
B_{\text{end}} - B_{\text{start}} \le T_k
```

The system is feasible if and only if its graph has no negative cycle.
Bellman–Ford finds such a cycle, and the cycle is the certificate: minus its
weight is the number of minutes missing. A driver's break lengthens one travel
constraint, so the system stays a difference system and certificates still
work with breaks.

Insertion is checked in constant time (Savelsbergh 1992). A forward and a
backward pass over the route

```math
\mathrm{begin}_k = \max\big(\mathrm{begin}_{k-1} + s_{k-1} + t_{k-1,k},\; e_k\big), \qquad
\mathrm{late}_k = \min\big(l_k,\; \mathrm{late}_{k+1} - s_k - t_{k,k+1}\big)
```

tell at once whether order $`u`$ fits between $`v_i`$ and $`v_{i+1}`$:
$`b_u = \max(\mathrm{begin}_i + s_i + t_{iu},\, e_u) \le l_u`$ and
$`b_u + s_u + t_{u,i+1} \le \mathrm{late}_{i+1}`$.

Once routes exist, the best vehicle type for each is a transportation problem:
the constraint matrix is totally unimodular, so a min-cost flow solves it
without a MIP. The routes the search has found can be recombined by set
partitioning over the pool $`\Omega`$:

```math
\min \sum_{\rho \in \Omega} c_\rho x_\rho + \sum_r \pi_r y_r
\quad \text{s.t.} \quad \sum_{\rho \ni r} x_\rho + y_r = 1 \;\; \forall r, \qquad
\sum_{\rho \in \Omega_k} x_\rho \le n_k, \qquad x \in \{0, 1\}^{\Omega}
```

The dual variables of its LP relaxation price every order and put a rent on
each vehicle type that ran out. These are prices of a restricted master
problem: exact for the pool, an estimate for the whole problem. Eight lemmas
with proofs, including breaks, traffic and when a driver should leave, are in
[docs/mathematical-formulation.md](docs/mathematical-formulation.md).

## When a trip is impossible

![A negative cycle in the difference-constraint graph: 720 − 188.8 − 540 = −8.8 min](docs/img/certificate.en.svg)

Take one trip from a supplier to a customer. The supplier opens at 09:00,
loading takes 26 minutes, the drive takes 162.8, and the customer accepts
deliveries until 12:00. The plan is a file, and checking it takes one
command:

<!-- vrp-verify:begin -->
```text
$ mobiroute vrp-verify --instance examples/transfer.json --plan examples/transfer-plan.json --lang en
transfer: INFEASIBLE (1 violation); served 1/1; vehicles 1; distance 282.80; cost 282.80
route 1 (truck): no schedule exists, 8.8 min short
  Клиент must start by 12:00
  Поставщик cannot start before 09:00
  Поставщик → Клиент: 26 min service, 162.8 min drive
```
<!-- vrp-verify:end -->

You can check it by hand: 540 + 26 + 162.8 − 720 = 8.8. The planner sees what
to change: the customer's window or the supplier's hours. A plan from any
other system is checked the same way once it is written as JSON in the format
of [examples/transfer-plan.json](examples/transfer-plan.json). Exit code 0
means the plan holds, 2 means it does not, and 3 means it holds but leaves out
mandatory orders.

## From coordinates to route sheets

Orders and fleet can be given the way an ERP exports them: a depot with opening
hours, an order with an "08:00–11:00" window, weight, volume, pallets, vehicle
requirements, vehicle types with tariffs, a rest rule and a number of trips,
zones closed to trucks. The format is described in
[docs/cargo-vrp.md](docs/cargo-vrp.md#данные-из-координат-и-маршрутные-листы)
(in Russian, with an English summary). Travel times and distances are computed
offline or requested from [OSRM](https://project-osrm.org/) or
[Valhalla](https://github.com/valhalla/valhalla) with a truck profile (weight,
height, axle load).

```bash
mobiroute vrp-solve --geo examples/chelny-day.geo.json --sheets --lang en --out-dir out-chelny
mobiroute vrp-solve --geo examples/chelny-day.geo.json --valhalla http://localhost:8002 --sheets --out-dir out-trucks
```

Every vehicle gets a route sheet: `route-sheets.md` for people,
`route-sheets.csv` for an ERP and `route-sheets.svg` with a Gantt chart of the
whole day. Each vehicle leaves as late as it can while still returning at the
earliest possible time, instead of waiting an hour at the first customer's
gate.

![Route sheets of the synthetic Naberezhnye Chelny day: 7 vehicles, 319.2 km, 26,501 ₽; for each vehicle, loading at the depot, pickups, drops and waiting on an 08:00 to 16:00 axis](docs/img/chelny-sheets.en.svg)

```text
## van #3 · own · 2 trips
Start 09:24, departure 09:44, return 14:23; 13.4 km, 5.3 of them empty; 27 min driving, 160 min waiting; cost 1,140 ₽
Driving-time rules met: longest drive between breaks 0:27 / 4:30; driving in the shift 0:27 / 9:00; shift 4:59 / 10:00.
Loading order at the depot, reverse of the drops: trip 1: Z011, Z014; trip 2: Z035, Z007.

| Trip | What               | Order | Where               | Window      | Arrive | Start |   End |     kg |
| ---: | ------------------ | ----- | ------------------- | ----------- | -----: | ----: | ----: | -----: |
|    1 | loading, departure |       | Склад (условн.)     |             |  09:24 | 09:24 | 09:44 | 1152.7 |
|    1 | delivery           | Z014  | Клиент 14 (условн.) | 08:00-11:00 |  09:47 | 09:47 | 10:05 |  371.1 |
|    1 | delivery           | Z011  | Клиент 11 (условн.) | 08:00-18:00 |  10:08 | 10:08 | 10:22 |      0 |
|    2 | reload             |       | Склад (условн.)     | 07:00-20:00 |  10:27 | 10:27 | 10:52 | 1490.4 |
|    2 | delivery           | Z007  | Клиент 7 (условн.)  | 08:00-11:00 |  11:00 | 11:00 | 11:18 |    643 |
|    2 | delivery           | Z035  | Клиент 35 (условн.) | 14:00-18:00 |  11:20 | 14:00 | 14:18 |      0 |
|    2 | return             |       | Склад (условн.)     |             |  14:23 | 14:23 | 14:23 |      0 |
```

The example is a synthetic day in Naberezhnye Chelny: a depot, three
suppliers, 45 orders, own and hired vans and trucks. The points are random
within the city's bounding box and the names are made up ("условн." stands for
"notional"); a [generator](examples/make_chelny_day.py) writes the file.
ALNS covers the day with seven vehicles in a couple of seconds: all four own
vans run two trips, and one hired truck is needed.

A route sheet is the driver's trip plan, not the statutory waybill that
Russian law requires for every trip. The waybill, with its medical and
technical checks and odometer readings, is kept in the accounting system, and
the CSV loads into it as the assignment.

## A pilot on a client's data

Three commands take a client's day from the export to the report:

```bash
mobiroute vrp-import --orders orders.csv --vehicles vehicles.csv --depots depots.csv --out days/monday.geo.json
mobiroute vrp-verify --geo days/monday.geo.json --plan client/monday.json --lang en
mobiroute vrp-compare --day days --methods alns,ortools --plans client=client --reference client --lang en --out-dir out-pilot
```

`vrp-import` reads tables the way Russian Excel saves them (semicolons,
decimal commas, Russian headers) and lists the columns it did not read
([tables](docs/tables.md)). The client's actual plan is written by order
numbers; the engine's node numbers are not needed. `vrp-verify` checks it by
the rules the engine's own plans meet. `vrp-compare` re-solves the same days
with the engine's methods, checks every plan with one verifier and compares
them with the client's plan: paired differences by day, the sign test, the
Wilcoxon signed-rank test and a bootstrap interval of the mean
([comparison](docs/compare.md)). On two or three days the report says
plainly that there are too few days for a conclusion at 5%.

## Fleet indicators

Cost says what a day is worth, not how the vehicles were used. Alongside the
plan, the engine writes `kpi.md` and a `kpi` block in `verdict.json`: distance
and empty distance (legs with nothing on board), the mileage utilisation beta,
the dynamic load utilisation gamma over loaded kilometres for every load
dimension, and time on duty split into driving, work, rest and waiting. For
the same Chelny day:

```text
Vehicles: 7 (1 hired); orders served 45, unserved 0.
Distance 319.2 km, of it empty 69.1 km; mileage utilisation 78.3%.
Load utilisation (dynamic, over loaded kilometres): kg 61.2%, m3 37.8%, pallets 68.7%.
On duty 37.8 h, driving 11.4 h, waiting 6.3 h.
```

The dispatcher's shift report counts empty running too. Between workshops,
empty running is the distance from one drop to the next pickup, which is what
dispatching is meant to cut. The formulas are in the
[formulation](docs/mathematical-formulation.md#10-fleet-indicators), and
in-plant transport tasks are described in
[docs/industrial-transport.md](docs/industrial-transport.md).

## Prices of orders

```bash
mobiroute vrp-solve --geo examples/chelny-day.geo.json --iterations 5000 --prices --out-dir out-chelny
```

The price of an order is its dual value: what serving it costs on this day,
counting the place it takes in an own vehicle when own vehicles are scarce.
The rent of a vehicle type shows which own vehicles are in short supply. It
is an upper bound on how fast one more vehicle of the type lowers the value of
the relaxation, and it equals that rate when the optimal dual is unique. The exact
saving comes from solving the day again: on the Chelny day the rents of own
vans and trucks are 1,460 and 5,407, and one more van saves 140, one more
truck 5,175. Details are in the
[formulation](docs/mathematical-formulation.md#prices-the-dual-of-the-pools-lp).

## Tests and code quality

- The model consists of frozen dataclasses (`Instance`, `VehicleType`,
  `Request`), and an instance is validated when it is constructed. The search
  is made of small single-purpose classes: `Alns`, `LocalSearch`,
  `RouteMerger`, `TypeAssigner`, `Dispatcher`. A result is a plan
  (`Solution`) together with the verifier's `Verdict`, which does not depend
  on the solver.
- 1248 tests, 17 of them Hypothesis properties that check hundreds of random
  routes against the verifier. A separate set tries to break the engine: NaN
  and infinity in the input, a plan with a vehicle type or node that does
  not exist, arbitrary plans from another system, an input file with one
  broken field (every such file ends in an error code, not a traceback).
  Coverage is 93%.
- One test keeps the verifier from importing anything from the search: it may
  use only the model, the schedule, the cost and travel times. Another keeps
  claims stronger than the evidence (an optimum without a proof, savings
  without a carrier's data) out of the READMEs, the docs and the site, and
  recounts the benchmark instances the site names.
- `python benchmark/mutation_smoke.py` plants 12 bugs one at a time (the
  verifier forgetting capacity, insertion allowing a minute of lateness, a
  rest missing from a route sheet, and others), and the tests catch all of
  them. A differential run, `python benchmark/fuzz_differential.py 4000`,
  compares the Rust kernel with the reference on 38 thousand insertions,
  feeds the verifier 80 thousand arbitrary plans and solves 400 random
  instances with every rule on both kernels; no difference was found.
- CI runs `mypy --strict`, `ruff`, `cargo clippy -D warnings` and
  `cargo fmt`. Every pull request also gets CodeQL (Python, JavaScript,
  Rust), `pip-audit`, `cargo audit` and a gitleaks scan of the whole history,
  and a test reads the licences of the whole dependency tree and rejects GPL
  and AGPL.
  Third-party GitHub Actions are pinned by SHA, and OpenSSF Scorecard rates
  the supply chain.
- The Rust kernel follows the Python reference operation by operation. Tests
  require identical plans, down to whole ALNS trajectories, so the fast path
  cannot drift from the slow one.
- `python benchmark/profile_vrp.py` prints a `cProfile` table of one run on
  both backends. Every speed-up started from that table; the story is in
  [docs/native-acceleration.md](docs/native-acceleration.md).
- Input errors are reported as codes (`GEO_UNKNOWN_DEPOT:van`, `VRP_CAPACITY_INVALID:van`):
  the CLI prints one line and exits with status 2. Whole-number fields (fleet
  size, depots, trip limit) are never rounded: `2.7` and `true` are errors.
  A panic in the Rust kernel becomes a Python exception, not a crash of the
  process.
- `vrp-solve` exits with status 0 when the plan is verified and serves every
  mandatory order, 2 when the input was refused or the plan breaks a rule, and
  3 when the plan is verified and written but mandatory orders are left
  without a vehicle. In that case the CLI lists those orders and names the
  ones no vehicle type can carry.

## Scope

- The figures come from public benchmarks and synthetic days; a pilot
  computes the saving on a carrier's data, following the
  [pilot protocol](docs/kamaz.md#пилот).
- Real roads come from an OSRM or Valhalla server; without one, matrices are
  straight-line distances times a detour factor.
- The live dispatcher places drivers' breaks from the driving already done,
  and re-optimisation starts from the same counter: the search never proposes
  an order of stops that only a fresh driver could drive, and a break already
  begun stays put. Rush hours and several trips go to the morning plan, and
  the dispatcher refuses such a day with an error code. A ride limit reaches
  the dispatcher as a delivery deadline. The OR-Tools re-solve policy refuses
  a day with breaks, because the OR-Tools baseline does not schedule drivers'
  breaks.
- On the [roadmap](docs/comparison.md#english-summary): time-of-day truck
  bans, multi-day trips with daily and weekly rest, rush hours and several
  trips in the live dispatcher.

The full list is in [docs/limitations.md](docs/limitations.md).

## Documentation

The documents grouped by reader, with links to both languages, are in
[docs/README.md](docs/README.md).

| Document | About |
| --- | --- |
| [docs/reading.md](docs/reading.md) | a five-minute read: the decision, which method to use when, the synthetic plant shift, what the model covers (Russian, English summary) |
| [docs/investor.md](docs/investor.md) | an investor's note: the problem the engine solves, why to start with plan verification, sourced market figures, risks (Russian, English summary) |
| [docs/kamaz.md](docs/kamaz.md) | KAMAZ Digital and «Chelnok»: the effect ladder, a rouble model on public prices, what the platform team gets, a two-week pilot (Russian) |
| [docs/requirements.md](docs/requirements.md) | 52 requirements of demand-responsive transport from Chelnok's public pages and the rules: what the model sets, what its fields express, what comes next (Russian, English summary) |
| [docs/tables.md](docs/tables.md) | a day from 1C and Excel tables: columns, Russian headers, cell formats, the actual plan by order numbers |
| [docs/compare.md](docs/compare.md) | methods and outside plans compared: one verifier, paired differences, the sign test, Wilcoxon, the bootstrap |
| [docs/service.md](docs/service.md) | the HTTP service and its container: requests and answers, refusal codes, limits, Kubernetes |
| [docs/cargo-vrp.md](docs/cargo-vrp.md) | freight VRP: model, algorithms, input in coordinates, route sheets, scenarios (Russian, English summary) |
| [docs/trucking-ru.md](docs/trucking-ru.md) | Russian freight practice and how each rule maps onto the model (Russian, English summary) |
| [docs/industrial-transport.md](docs/industrial-transport.md) | in-plant transport: moves between workshops on request, staff shuttles, line feeding; what the model covers (Russian) |
| [docs/mathematical-formulation.md](docs/mathematical-formulation.md) | the model, O(1) insertion, difference constraints, breaks, trips, traffic, lemmas with proofs |
| [docs/comparison.md](docs/comparison.md) | comparison with OR-Tools, VROOM, PyVRP, jsprit, Timefold and Yandex Routing (Russian, English summary) |
| [docs/architecture.md](docs/architecture.md) | modules, data flow, design decisions |
| [docs/native-acceleration.md](docs/native-acceleration.md) | profiling and the Rust kernels |
| [docs/benchmark-protocol.md](docs/benchmark-protocol.md) | how numbers are published |
| [docs/benchmarks/](docs/benchmarks) | tables of every experiment |
| [docs/darp-kernel.md](docs/darp-kernel.md) | the passenger DARP kernel |
| [docs/limitations.md](docs/limitations.md) | scope and roadmap |
| [benchmark/instances/README.md](benchmark/instances/README.md) | where the benchmark instances come from |
| [CHANGELOG.md](CHANGELOG.md) | what changed in each version |

## License and legal notes

The code is under the MIT licence (see [LICENSE](LICENSE)). It is written by
Dmitrij Konkov ([GitHub](https://github.com/KonkovDV)); citation metadata are
in [CITATION.cff](CITATION.cff).

- The benchmark instances in `benchmark/instances/` belong to their authors
  and are kept unchanged, so that every published result can be checked on
  the same files. The MIT licence does not cover them: the terms of each set
  and the licence texts of its source are in
  [benchmark/instances/NOTICE.md](benchmark/instances/NOTICE.md).
- OR-Tools, the MIP solvers and other dependencies are installed from their
  own sources under their own licences.
- The glass effect on the site's menu and buttons reuses the material values of
  [bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass)
  (MIT, © 2026 Bilal Abdullah Gürşen), ported to CSS.
- Examples and generated days are synthetic: random points, made-up names.
  The repository holds no personal data and no data of any organisation.
- This is an independent project built from public sources. It is not
  affiliated with or endorsed by the organisations its documents mention
  (PJSC KAMAZ and PJSC NefAZ among them); company and product names belong
  to their owners and appear only as references to publications.
- The legal rules in [docs/trucking-ru.md](docs/trucking-ru.md) are described
  as model constraints as of November 2026, not as legal advice. The engine
  helps plan a trip; complying with drivers' working-time rules and clearing a
  vehicle for the road remain the carrier's responsibility.
