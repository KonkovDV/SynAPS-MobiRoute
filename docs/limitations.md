# Scope and roadmap

[Русская версия](limitations.ru.md)

What the engine covers, what it leaves to adjacent systems (the accounting
system, the operator's router) and how to read its numbers. A short reading for someone outside the field is
[docs/reading.md](reading.md).

## Data

* Every number comes from public benchmarks and synthetic days; the saving at
  an operator is measured in the pilot ([protocol](kamaz.md#пилот)).
* Synthetic cargo, shuttle and plant days use straight-line distance times a
  detour factor and a fixed speed per profile. The model accepts any matrix:
  the Sartori–Buriol set already runs on real road times (OSRM).
* Input in coordinates (`vrp.geo`): offline matrices are great-circle
  distance times a detour factor at a mean speed, symmetric and blind to
  one-way streets; OSRM matrices come from whatever profile the server runs
  (usually a car), and a truck is only slowed down by a factor. With a
  Valhalla server (`--valhalla URL`) a profile gets truck-aware matrices
  (weight, axle load, height, hazmat). Matrices are fetched once per
  profile and not cached. A router that answers 429, 502, 503 or 504 is asked
  twice more; any other refusal stops the run with the router's own reason.
* Access zones close stops to vehicle types by gross weight, axle load,
  height or type for the whole day; a ban by time of day (trucks barred
  from a centre at rush hour) needs time windows per vehicle type, which
  the model does not have. Seasonal axle limits are set by hand as zone
  limits or Valhalla options.
* The Naberezhnye Chelny example is synthetic: random points inside the
  city's bounding box, made-up names, no company's orders.

## Rich VRP model

* Driver rules. Implemented: a break of at least $`b`$ minutes after at most
  $`D`$ minutes of driving and at most $`2D`$ minutes of driving a day; with
  $`D`$ = 4.5 h and $`b`$ = 45 min this is the rule of EU Regulation 561/2006
  (art. 6-7) and of Russian Ministry of Transport Order No. 160 of 14.04.2026
  (points 8 and 11; in force from 1 September 2026, replacing Order No. 424 of
  16.10.2020 with the same limits), including the split into 15 + 30 min
  (`BreakRule.split`, in the Python reference and the Rust kernel). The shift cap counts from departure to return,
  waiting included, as working time does. Not modelled: daily driving
  extended to 10 h twice a week (art. 6 of the EU regulation); weekly and fortnightly driving limits; the meal break of the
  Labour Code (art. 108), which is not working time; daily and weekly rest
  between shifts; tachograph data. A route gets at most one rest (whole or
  split). A route that needs two, such as legs of 200, 200 and 140 minutes
  with $`D`$ = 270, is legal but rejected: no single cut leaves both stints
  within $`D`$, and the verifier returns a `DRIVING` certificate with the
  minutes over the limit at the best cut (70 here). The rest is one
  contiguous block in one gap between two stops, before or after that gap's
  drive (whichever keeps both stints within the limit). It may use idle time of the gap only if the
  driver is free to rest there (queueing at a gate is not a break). These are
  engineering constraints, not legal advice: check a configuration against
  the regulations in force and the company's local acts.
* Route sheets are trip plans ("маршрутный лист" in the Russian output), not
  the statutory waybill ("путевой лист", Road Transport Charter, art. 6;
  required details by Order No. 390 of 28.09.2022). Vehicle and driver data,
  odometer readings and the medical and technical pre-trip checks stay in
  the accounting system.
* By default (`time_cost = "operating"`) the hourly rate is charged on
  driving and on service at stops, reload stops included, but not on
  waiting. Loading at the start depot counts in the shift and in the shift
  cap but is not charged. `time_cost = "duty"` charges the whole shift
  instead (the shortest feasible duration, waiting included) in the
  objective, the choice of vehicle types, set partitioning and route
  sheets. The regret repair, in Python and in Rust, ranks insertions by the
  fast operating-time delta. Waiting is cut afterwards: each order of a new
  best plan is tried at every place of its route at the full price of the
  shift. A move to another route that only waiting would justify is left to
  acceptance.
* Multi-trip days need reload stops created up front
  (`model.add_reload_stops`); a stop is a copy of the depot, and reloading
  takes a fixed time whatever the load.
* Time-dependent travel: one speed profile per road profile (every arc slows
  down by the same factor); time costs are charged on free-flow minutes. It
  runs in the Rust kernel too, with the same plans. It is not combined with
  ride limits or rest rules.
* The loading order on a sheet is the reverse of the drops per trip; it does
  not check stowage, axle loads or load securing.
* Route sheets: the schedule is the shortest one that returns earliest (no
  traffic) or the shortest one (traffic); a dispatcher who prefers an early
  start or a fixed departure has to shift it by hand, and the rest's place is
  the one that gives the shortest shift (the earliest such gap), not a
  driver's preference.
* Every vehicle returns to its end depot; open routes need a zero-cost return.
* The OR-Tools baseline and the exact CP-SAT model do not model rests,
  multi-trip days or time-dependent travel; they refuse such instances with an
  explicit error. They also refuse `time_cost = "duty"`: they price driving
  and service, and a result for another objective would be mislabelled.
* The live dispatcher plans the break rule when it answers an order: the
  break goes into the part of the route not yet driven, counting the driving
  already done, and a break once begun is never moved (Lemma 1c). The ALNS
  snapshot starts the driving counter there, so the search does not propose a
  suffix that only a fresh driver could drive. A proposal is kept when the
  verifier accepts the day and the verified cost falls. The Rust kernel has
  no argument for that offset, so this snapshot is repaired in Python.
  The OR-Tools
  baseline sets no driver break, so that policy refuses the day. Multi-trip days and
  time-dependent travel are refused too. Ride limits have to be written as
  delivery deadlines, and vehicles idle where they finish instead of
  repositioning.

## Algorithms

* ALNS, regret insertion, guided ejection, the merge operator, the local
  search and the dispatcher are heuristics. Gaps to best-known solutions vary
  between seeds; the spread on Solomon's type-2 classes is measured in
  [benchmarks/seed-study.md](benchmarks/seed-study.md).
* The local search applies to instances whose orders are all deliveries from
  the depot (VRPTW) without reload stops, rest rules or traffic.
* Set partitioning over the route pool is off by default: on long-route
  instances the pool rarely holds routes that partition the orders anew.
* The exact CP-SAT model proves optima on small instances (about ten orders).
  `OPTIMAL` refers to its integer model with travel rounded up to 0.01 min;
  the verifier re-prices the plan in real numbers.
* ALNS can stall where serving one more order needs two moves at once (a new
  pair in, a stop already on the route moved). Since 0.7 an exact
  re-sequencing step covers that case for left-out orders on short routes (up
  to 9 stops after the insertion, at most 20,000 search nodes per route). On
  20 instances of 14 orders with refusals one run of ALNS reaches the best
  known plan on 17 and is 2.2% off at worst; longer runs with other seeds find
  the other three ([benchmarks/warm-start.md](benchmarks/warm-start.md)).
  Longer routes rely on the search alone, and on large days no solver proves
  optimality, so the gap stays open. Days of two to four orders under nine sets of rules are
  small enough to list every plan: the best of three runs misses the optimum
  on 6 of 9,000, and each of the six takes two moves neither of which pays
  alone ([formulation](mathematical-formulation.md#what-the-search-is-held-to)).
* Deterministic CP-SAT runs (the default of `--solver exact`) fix the batch
  size of the interleaved search and prove fewer optima in a given time than
  the same search with the batch size left to OR-Tools: in the warm-start study 1
  cold and 1 warm run of 20 end with a proof, against 5 of 20 in the 0.6.1
  run without a fixed batch size. That variant does not repeat itself (2 of 8
  identical runs differed), so reproducibility wins.
* The OR-Tools baseline is the common configuration (PCI + GLS, integer time grid,
  disjunctions), not a tuned setup; the comparison says how far the default
  gets in the same time, not what OR-Tools can do with tuning. Its matrices
  are registered on the C++ side, so the time limit is spent on the search.
* The comparison with PyVRP, VROOM and jsprit covers classic VRPTW and CVRP
  only (those solvers do not share the rich model), with default settings and
  wall-clock budgets on a shared machine. On Solomon the hierarchical
  objective reaches the other solvers as a fixed vehicle cost, which is not
  what they are built for; where distance alone ranks, PyVRP is ahead of
  this engine at 1000 customers (+1.2% against +2.9% to the best known).
* Which optional orders to refuse is settled with the order of stops fixed:
  every subset of up to four optional orders on a route is priced together
  with the type of its vehicle, and on a route with more they go one at a time
  while that pays. Five or more optional orders inside a longer route that are
  unprofitable only as a group can therefore stay in the plan. On 90 small
  instances where refusing pays, the plan is the optimum CP-SAT proves
  ([benchmarks/exact-vs-alns.md](benchmarks/exact-vs-alns.md)).
* Prices and rents (`vrp.prices`) are duals of a restricted master problem:
  exact for the routes the search visited, an estimate for the full problem.
  No pricing subproblem is solved, so a route outside the pool can change
  them, and the LP value over the pool is not a lower bound for the problem.
  A rent bounds from above how fast one more unit lowers the relaxation's
  value; it equals that rate when the optimal dual is unique. It is not a
  forecast: on the Chelny day the rents of own vans and trucks are 1,460 and
  5,407 while solving again with one more unit saves 140 and 5,175.
  Degenerate LPs have many optimal duals; the one closest to the removal
  savings is a convention, stated in the formulation, not the only valid
  price list. On one random instance the reported rent is 58.79 while the
  relaxation falls by 28.12 per unit, so the gap between the two can be
  large.
* The live dispatcher's closing check re-times each driven sequence on the
  static day. It shows that every route has a legal schedule, not that the
  times the dispatcher announced, and the places it chose for breaks, were
  that schedule. Release times are input to the dispatch replay, not a rule
  of the static check. The planned pickup time in a decision can move later
  within the order's window as other orders are inserted.

## Paratransit kernel

* Synthetic Moscow-zone days; quota and priority rules are policy shapes, not
  legal eligibility; no integration with a live dispatch system.
* CP-SAT tiny is a sequential model (no pooling).
* A manual rejection removes that trip's clocks and marks the plan unverified
  (`verified_feasible` stays false). The call has no problem instance to
  re-check the remaining stops, so the old ride and quota totals are dropped
  rather than republished.

## Timings

One machine (Linux x86_64, Python 3.13), one thread unless stated. Samples,
not SLAs.
