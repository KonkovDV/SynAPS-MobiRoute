# Mathematical formulation

[Русская версия](mathematical-formulation.ru.md)

Two models live in the repository. The **rich VRP** (`mobiroute.vrp`) is the
general one: cargo and passengers, heterogeneous fleet, pickup and delivery.
The **paratransit kernel** adds operator rules for accessible transport; its
specifics are at the end and in [darp-kernel.md](darp-kernel.md).

## 1. Rich VRP

### Sets and data

* $`N`$ — nodes (depots and service points); travel time $`t^p_{ij}`$ and distance
  $`d^p_{ij}`$ for every road profile $`p`$ (car, van, truck, ...).
* Each node $`i`$: service-start window $`[e_i, l_i]`$, service time $`s_i`$.
* $`R`$ — orders. An order $`r`$ is a pickup-delivery pair $`(p_r, d_r)`$, a
  delivery $`d_r`$ loaded at the start depot (VRPTW customer) or a collection
  $`p_r`$ unloaded at the end depot. Demand $`q_r \in \mathbb{R}^D_{\ge 0}`$
  (kg, m³, pallets, seats, ...), required skills $`S_r`$, optional ride limit
  $`L_r`$, optional drop penalty $`\pi_r`$.
* $`K`$ — vehicle types: count $`n_k`$, capacity $`Q_k \in \mathbb{R}^D`$, start and
  end depots, shift $`[a_k, b_k]`$, shift cap $`T_k`$, skills $`S_k`$, profile
  $`p(k)`$, fixed cost $`f_k`$, cost per distance $`c^d_k`$, cost per time $`c^t_k`$.

### Decisions

A route per used vehicle: an ordered list of service nodes; service starts
$`B_i`$; which orders stay unserved.

### Constraints

1. every order on at most one route; both nodes of a pair on the same route,
   pickup before delivery;
2. $`S_r \subseteq S_k`$ for the vehicle serving $`r`$;
3. load after every stop within $`Q_k`$ in every dimension (depot deliveries are
   on board from the start);
4. $`B_j \ge B_i + s_i + t^{p(k)}_{ij}`$ for consecutive stops, $`e_i \le B_i \le l_i`$;
5. depot departure $`\ge a_k`$, return $`\le b_k`$, $`B_{\text{end}} - B_{\text{start}} \le T_k`$;
6. $`B_{d_r} - (B_{p_r} + s_{p_r}) \le L_r`$;
7. at most $`n_k`$ routes of type $`k`$;
8. optionally per type: a driver rest rule (section 4a), reload stops for
   multi-trip days (4b), and time-dependent travel on its road profile (4c).

### Objective

```math
\min \sum_{\text{routes}} \Big( f_k + c^d_k \sum d_{ij} + c^t_k \big(\sum t_{ij} + \sum s_i\big) \Big)
+ M \cdot \#\text{vehicles} + \sum_{r \text{ unserved}} \pi_r
```

$`c^t_k`$ is charged on driving and service time, not on idle waiting, so an
insertion changes it by a closed-form amount. $`M`$ (`vehicle_penalty`) is zero
for cargo days, where vehicles cost $`f_k`$; benchmarks that rank vehicles first
use $`M = 10^5`$. Own vehicles have $`f_k = 0`$ (the truck and driver are paid for
anyway); hired vehicles carry a hire fee and a dearer tariff.

## 2. Insertion in constant time

For a route $`v_0, \dots, v_{m+1}`$ (depots at both ends) keep

```math
\text{begin}_k = \max\big(\text{begin}_{k-1} + s_{k-1} + t_{k-1,k},\ e_k\big), \qquad
\text{late}_k = \min\big(l_k,\ \text{late}_{k+1} - s_k - t_{k,k+1}\big)
```

(Savelsbergh 1992). Node $`u`$ fits between $`v_i`$ and $`v_{i+1}`$ iff
$`b_u = \max(\text{begin}_i + s_i + t_{iu}, e_u) \le l_u`$ and
$`b_u + s_u + t_{u,i+1} \le \text{late}_{i+1}`$. A pair scans the delivery
position $`j \ge i`$ forward and pushes the pickup's delay only through
$`v_{i+1..j}`$, checking their own $`l`$; load uses the running maximum of the
loads on $`v_{i..j}`$. A route of $`m`$ stops costs $`O(m^2)`$ tests of $`O(1)`$.

### Shortest feasible duration

With windows and travel only, leaving the
depot at $`t`$ gives the earliest arrival at the end
$`\max(t + G_0,\ A)`$, where $`G_k`$ is the pure driving and service time from
stop $`k`$ to the end and $`A = \max_{k\ge1}(e_k + G_k)`$. The latest departure is
$`\min_k (l_k - H_k)`$ with $`H_k`$ the time from the start to $`k`$. Hence

```math
\text{duration}_{\min} = \max\big(G_0,\ A - \min_k(l_k - H_k)\big).
```

The duration $`\max(G_0,\ A - t)`$ falls as $`t`$ grows, so on a feasible route
the minimum is reached at the latest feasible departure
$`t^\star = \min_k(l_k - H_k)`$. Depot windows are tightened to the shift, as in section 4.
The identity uses only windows and constant travel times.
A ride limit, a rest or a speed that depends on the hour adds a constraint
this argument does not see; those routes are timed by section 4.

After an insertion, $`G`$ and $`H`$ shift by known constants on three segments
(before the pickup, between pickup and delivery, after the delivery), so
prefix and suffix extrema of $`e_k + G_k`$ and $`l_k - H_k`$ give the new duration
in $`O(1)`$ per candidate (`insertion._min_duration_ok`).

### Ride limits and the exact check

Ride limits couple two stops, so local slack does not decide them.
Candidates that pass the fast tests are sorted by cost and the cheapest are
timed exactly (section 4).

### A route without some of its stops

The tests above measure a new stop against the slack of a route that can be
driven, so every removal has to leave such a route.

**Lemma 6.** Let a route without a rest rule be feasible and let $`\sigma`$ be
the route without some of its orders. If no leg $`(a, b)`$ of $`\sigma`$ takes
longer than the way the route made from $`a`$ to $`b`$, service at the stops left
out included, then $`\sigma`$ is feasible.

*Proof.* Keep the start times of the stops that stay. Windows, ride limits and
the shift cap read only these times. From the start of $`a`$ to the start of $`b`$ the
route left at least $`s_a`$ plus the length of that way, so at least $`s_a + t_{ab}`$.
Loads only fall. $`\square`$

Under the triangle inequality the condition always holds. On a road matrix the
direct leg can be the slower one (a level crossing, a one-way street), and with
a rest rule the break may have had its only place at a stop that left; under
traffic a minute of service covers less road than a minute of free flow, so the
service is not counted. In those cases the rest of the route is timed exactly,
and a route that fails is taken apart whole (`insertion.remainder_ok`).

## 3. Regret-k repair and ALNS

Each step inserts the order with the largest regret
$`\sum_{h=2}^{k}(c_h - c_1)`$ over its best routes (Potvin & Rousseau 1993); an
empty vehicle of each type with spare units is an option priced with its
fixed cost. Leaving the order out is one more option among $`c_2, \dots, c_k`$:
at its penalty $`\pi_r`$ for an optional order, at a stand-in of $`10^{15}`$ for a
must-serve one, the same value as a route that does not exist. With routes
running short, a must-serve order with one route left then goes before an
optional order with one route left, which could otherwise take the only room
because it is nearer. The insertion itself is always the best route $`c_1`$.
Ruin operators: random, worst saving, related (Shaw: distance,
time, size), string removal (Christiaens & Vanden Berghe 2020) and whole
route. Adaptive weights and simulated annealing follow Ropke & Pisinger
(2006). To save vehicles, a route is removed and its orders are fitted back by
guided ejection (Nagata & Bräysy 2009): eject at most two orders with the
smallest penalty counters, perturb, repeat.

### Vehicle type of a finished route

Insertion opens vehicles one order at a time, so a type whose fee is paid up
front is never chosen for a single order even when a whole route is cheaper on
it. After every repair the types are re-chosen exactly: route $`\rho`$ may take
any type $`k`$ that keeps it feasible (capacity, skills, schedule on $`k`$'s
profile, shift cap), at cost $`c_{\rho k}`$, with at most $`n_k`$ routes per type.
That is a transportation problem, solved as a min-cost flow
source → route → type → sink by successive shortest paths (Bellman-Ford on
the residual graph). On the CP-SAT study this closed a 19.6% gap. In half of
the steps the types are also chosen before the repair: an order just removed
may be what kept its route on the vehicle it had. With optional orders the
refusals enter the same problem, see
[below](#orders-that-may-be-refused).

### Merging two routes

Neither insertion nor re-typing replaces two small routes by one route on a
larger vehicle: every intermediate step is worse (moving the first order
leaves two half-empty routes, both paying a fee). The merge operator makes
the step at once: for routes $`A`$, $`B`$ and a type $`k`$ admissible for all their
orders, $`B`$'s orders are inserted cheapest-first into $`A`$ re-timed on $`k`$; the
merge is applied if $`c(A \oplus B, k) < c(A) + c(B)`$, best merge first, until
none saves money, and the types are then re-picked. Both instances of the
CP-SAT study that ALNS missed before were of this kind; with the operator ALNS
reaches the proven optimum on both.

Type $`k`$ needs a unit once $`A`$ and $`B`$ are gone. If all are out, one can be
freed: its route moves to another type, whose route may move on in turn, until
a type with a spare unit ends the chain. With
$`w_{uv} = \min_{\rho \text{ on } u} \big(c_{\rho v} - c_{\rho u}\big)`$ over the routes
other than $`A`$ and $`B`$, the price of a unit of $`k`$ is the shortest path from
$`k`$ to such a type: the residual graph of the transportation problem with the
routes contracted into arcs between types. The merge pays that price on top of
$`c(A \oplus B, k)`$. Without it a large vehicle stays with whatever small route got
it first, and the two routes that together need it are never tried on it.

### Local search with time-window segments

On instances whose orders are all deliveries from the depot (VRPTW), every
new best plan goes through a first-improvement descent over relocate, swap,
2-opt* and 2-opt moves restricted to the 20 nearest customers (granular
neighbourhoods, Toth & Vigo 2003). A stop sequence $`\sigma`$ is summarised by
its shortest duration $`D`$, time warp $`TW`$ (zero iff it can be timed), and the
earliest and latest start $`E`$, $`L`$ of its first service (Kindervater &
Savelsbergh 1997; Vidal et al. 2013). For $`\sigma_1 \oplus \sigma_2`$ with
travel $`t`$ between them, $`\delta = D_1 - TW_1 + t`$:

```math
\begin{aligned}
D &= D_1 + D_2 + t + \max(E_2 - \delta - L_1, 0), \qquad
TW = TW_1 + TW_2 + \max(E_1 + \delta - L_2, 0),\\
E &= \max(E_2 - \delta, E_1) - \max(E_2 - \delta - L_1, 0), \qquad
L = \min(L_2 - \delta, L_1) + \max(E_1 + \delta - L_2, 0).
\end{aligned}
```

With prefix and suffix segments of every route, a move made of three pieces
is an $`O(1)`$ test; a reversed stretch (2-opt) is built incrementally.

### Set partitioning over the route pool

Optionally, the distinct routes $`P`$ of accepted plans are recombined
(Rochat & Taillard 1995; Subramanian, Uchoa & Ochi 2013):

```math
\min \sum_{\rho \in P} c_\rho x_\rho + \sum_r \pi_r y_r
\quad\text{s.t.}\quad
\sum_{\rho \ni r} x_\rho + y_r = 1\ \forall r,\quad
\sum_{\rho \in P_k} x_\rho \le n_k\ \forall k,\quad
x, y \in \{0,1\}.
```

Every column was feasible when found, so every solution is a plan, and the
incumbent's routes make it at least as good as the incumbent. Its LP
relaxation bounds every recombination of the pool from below. Two details
keep the model sound and well scaled:

* a must-serve order the incumbent serves gets no $`y_r`$ (its row becomes
  $`\sum_{\rho \ni r} x_\rho = 1`$): the incumbent proves that all of them can
  be covered at once, so leaving one out (penalty $`10^9`$) is never optimal and
  the optimum is unchanged, and the must-serve penalties leave the matrix —
  with them GLOP reported the LP as abnormal. Orders with their own penalty,
  and orders the incumbent leaves out, keep $`y_r`$;
* reload stops that are exact copies of one depot are interchangeable, so the
  row for a class $`V`$ of copies limits how many of them the chosen routes use,
  $`\sum_\rho |\rho \cap V|\, x_\rho \le |V|`$, and the chosen routes get
  distinct copies afterwards. (A row per stop would make the incumbent
  infeasible as soon as the pool keeps another copy number for one of its
  routes.)

[benchmarks/setpart-solvers.md](benchmarks/setpart-solvers.md) compares
CP-SAT with SCIP, HiGHS and CBC on the same pools.

### Prices: the dual of the pool's LP

Relax $`x, y \ge 0`$ in the model above. Its dual gives every order a price
$`u_r`$ and every vehicle type a rent $`-v_k`$ (`mobiroute.vrp.prices`,
`vrp-solve --prices`):

```math
\max \sum_r u_r + \sum_k n_k v_k
\quad\text{s.t.}\quad
\sum_{r \in \rho} u_r + v_k \le c_\rho\ \ \forall \rho \in P_k,\qquad
u_r \le \pi_r\ \ \forall r \text{ that keep } y_r,\qquad v_k \le 0 .
```

A must-serve order the incumbent serves has no $`y_r`$ (see above), so its
price has no cap. In words: no route of the pool is cheaper than the prices of its orders less
the rent of its type (dual feasibility); a route used by an optimal LP
solution costs exactly that (complementary slackness); and the prices add up
to the LP value plus the rents, $`\sum_r u_r = z_{LP} + \sum_k n_k(-v_k)`$
(strong duality). So when the plan attains the LP value, the prices split its
cost among the orders, after the rents of the types that ran out. A rent is
positive only for a type all of whose units are in use: for the LP, one more
unit lowers the value by at most $`-v_k`$ (the value of a minimisation LP is
convex in its right-hand side and the dual is a subgradient). The bound is
the rate itself when the optimal dual is unique; when it is not, the rate is
the smallest $`-v_k`$ over the optimal duals, which the dual reported here need
not be. Rows for
classes of reload stops add their own non-positive duals in the same way.

**Lemma 5.** Let the plan be an optimal solution of the pool's LP, $`\rho`$ a
route of the plan on type $`k`$, $`r \in \rho`$, and let the route
$`\rho \setminus r`$ ($`\rho`$ with the stops of $`r`$ taken out) be a column of
type $`k`$. Then every optimal dual has

```math
u_r \ \ge\ c_\rho - c_{\rho \setminus r},
```

the saving of dropping $`r`$ from the plan as it stands.

*Proof.* $`x_\rho = 1 > 0`$, so by complementary slackness
$`\sum_{q \in \rho} u_q + v_k = c_\rho`$. Dual feasibility for the column
$`\rho \setminus r`$ gives $`\sum_{q \in \rho,\, q \ne r} u_q + v_k \le
c_{\rho \setminus r}`$. Subtracting, $`u_r \ge c_\rho - c_{\rho \setminus
r}`$. If $`r`$ is alone on $`\rho`$ the saving is $`c_\rho`$ and
$`u_r = c_\rho - v_k \ge c_\rho`$. A reload-class dual $`w \le 0`$ is the same
subtraction with multiplicities. Deleting the stops of $`r`$ cannot add a
reload visit, so $`\rho \setminus r`$ uses $`m' \le m`$ copies of the class.
Complementary slackness and dual feasibility give
$`u_r + (m - m')w \ge c_\rho - c_{\rho \setminus r}`$. The term
$`(m - m')w`$ is at most zero, so $`u_r`$ is at least the saving.
$`\square`$

The module puts these columns into the pool (and the plan's routes on every
other type that can run them, so that a scarce type shows its rent in a thin
pool). Two caveats are part of the result, not footnotes:

* The duals are degenerate. Set-partitioning LPs have many optimal duals, and a simplex
  vertex typically charges a whole route to one of its orders. Among all
  optimal duals the one with the smallest $`\sum_r |u_r - (c_\rho -
  c_{\rho \setminus r})|`$ is returned: a second LP over the optimal face.
* The master is restricted. $`P`$ is what the search happened to visit. The prices
  are exact for $`P`$ and an estimate for the full problem: a route outside $`P`$
  with $`\sum_{r \in \rho} u_r + v_k > c_\rho`$ would change them, and finding
  it is the pricing subproblem of column generation, an elementary shortest
  path with all the rules of section 1 (Lübbecke & Desrosiers 2005; Feillet
  2010), which is not solved here. The same holds for a rent as a forecast:
  it is a rate for a fraction of a vehicle on the routes of $`P`$, while one
  whole vehicle and a new search can save less (integrality) or more (routes
  outside $`P`$). On the synthetic Chelny day the rents of own vans and trucks
  are 1,460 and 5,407, and solving the day again with one more unit saves 140
  and 5,175: the rent names the scarce types, the re-solve gives the amount.

### Orders that may be refused

With a finite $`\pi_r`$ an order is worth serving only while it costs less than
$`\pi_r`$, and the repair inserts every order that fits. What an order costs
depends on the vehicle, and which vehicle a route should get depends on the
orders it keeps, so the two are chosen together. For a route $`\rho`$ with
optional orders $`O(\rho)`$ let

```math
v_k(\rho) = \min_{\substack{S \subseteq O(\rho)\\ \rho \setminus S \text{ feasible on } k}}
\Big( c_{\rho \setminus S,\, k} + \sum_{r \in S} \pi_r \Big),
\qquad
v_0(\rho) = \sum_{r \in \rho} \pi_r \ \text{ if every order of } \rho \text{ is optional.}
```

Column 0 is the vehicle that stays at the depot; it takes any number of routes.

**Lemma 7.** With the stop sequences fixed, the least objective over all choices
of types and refusals is the optimum of the transportation problem with costs
$`v_k(\rho)`$ and capacities $`n_k`$, $`n_0 = \infty`$.

*Proof.* A choice gives every route a column $`k(\rho)`$ and a set $`S(\rho)`$. The
routes share nothing but the units of a type, which count routes and not
orders, and a route left at the depot takes no unit. So for fixed columns the
objective is a sum over routes and each $`S(\rho)`$ is best chosen alone, which
gives $`v_{k(\rho)}(\rho)`$; the least sum over the columns with at most $`n_k`$
routes each is the transportation problem. $`\square`$

One after the other the two decisions go wrong: the cheap van goes to the
route it saves most on, that route is then refused, and so is one that would
have paid on the van but not on the hired truck it was left with
(`tests/test_vrp_fleet_choice.py`). $`v_k`$ is exact up to four optional orders on a
route; on a longer one orders are refused one at a time while that gains.
Orders left out stay in the bank, and in half of the steps a random part of
them is offered the freed room before all others. Against the exact model on
instances where refusing is cheap:
[benchmarks/exact-vs-alns.md](benchmarks/exact-vs-alns.md).

### Waiting that is paid for

Insertion prices an order by the legs around it. With `time_cost = "duty"` a
route also pays for the minutes it waits, so the shortest legs need not be the
cheapest place. On a plan about to become the best one every order is tried at
every place of its own route and priced in full. The fee, the legs and the
service bound the money of a route from below; a place whose bound is not below
the present money is skipped without a schedule (`vrp/reorder.py`).

### What the search is held to

Random days of two to four orders and up to four vehicles are small enough to
try every plan: every order of the stops, every place for a return to the
depot, every way to share the orders, every refusal (`tests/vrp_oracle.py`,
written without a line of the search). The days come in nine classes: plain,
breaks, second trips, traffic, shifts paid with their waiting, optional
orders, two prices per vehicle and matrices without the triangle inequality.
On 1,000 days of each class no plan of ALNS is below the optimum, and its best
of three runs misses it on 6 days of 9,000. These are listed with their
reasons in `tests/test_vrp_optimum.py`; each takes two moves of which neither
pays alone. The exact model, on the classes it covers, gives the optimum of
every day that can be served and proves the others infeasible.

## 4. Timing of a fixed sequence: difference constraints

For a fixed order of stops, every rule above is $`B_v - B_u \le w_{uv}`$:

| Rule | Arc |
| --- | --- |
| $`B_k \le l_k`$ | $`z \to k`$, weight $`l_k`$ |
| $`B_k \ge e_k`$ | $`k \to z`$, weight $`-e_k`$ |
| travel | $`k{+}1 \to k`$, weight $`-(s_k + t_{k,k+1})`$ |
| ride | $`p \to d`$, weight $`L_r + s_p`$ |
| shift cap | $`\text{start} \to \text{end}`$, weight $`T_k`$ |
| rest in gap $`g`$ | $`g{+}1 \to g`$, weight $`-(s_g + t_{g,g+1} + b)`$ (replaces the travel arc) |

The system is feasible iff the graph has no negative cycle (CLRS 24.4).
Bellman-Ford from the zero clock $`z`$ gives the earliest schedule
($`B_k = -\delta(k, z)`$), the latest one ($`B_k = \delta(z, k)`$) and the
shortest feasible duration ($`-\delta(\text{end}, \text{start})`$). A negative
cycle $`C`$ is a **certificate**: its constraints cannot hold together and
$`-\sum_{C} w`$ is the number of minutes missing. Example: *supplier opens at
09:00, loading 26 min, drive 162.8 min, customer closes at 12:00 — short by
8.8 min* (`examples/transfer.json`; `mobiroute vrp-verify` prints this cycle
for a plan read from a file).

## 4a. Driver rests

A type may carry a rest rule $`(D, b)`$: one rest of at least $`b`$ minutes per
route, with at most $`D`$ minutes of driving before it and after it, hence at
most $`2D`$ minutes of driving per route (the 4.5 h / 45 min norm with the 9 h
limit per daily period: EU Regulation 561/2006, arts. 6 and 7; the same limits
are set for Russian drivers by Order No. 160 of the Ministry of Transport of
14.04.2026, points 8 and 11, in force from 1 September 2026 and replacing
Order No. 424 of 16.10.2020). The rules allow more than one rest; this model
does not. A route that needs two rests is legal and is rejected here (see the
proof below and `docs/limitations.md`). Let $`\tau_0, \dots, \tau_m`$ be the driving times of
the legs of route $`v_0, \dots, v_{m+1}`$, $`P_g = \sum_{a<g} \tau_a`$ and
$`\Delta = \sum_a \tau_a`$.

**Lemma 1.** If $`\Delta \le D`$ no rest is needed. If $`\Delta > 2D`$ the route is
infeasible. Otherwise it is feasible iff there is a gap $`g`$ with
$`P_g \in [\Delta - D, D]`$ or $`P_{g+1} \in [\Delta - D, D]`$ for which the
system of section 4, with the travel arc of gap $`g`$ lengthened by $`b`$, has no
negative cycle.

*Proof.* One rest splits the driving into a part $`P`$ before it and
$`\Delta - P`$ after it. Both are at most $`D`$, so $`P \in [\Delta - D,\ D]`$, and
a single rest forces $`\Delta \le 2D`$ (otherwise the interval is empty). A rest
cannot fall inside a leg, so the only candidates for $`P`$ are the partial sums:
$`P_g`$, the rest taken at $`v_g`$ before leg $`g`$, and $`P_{g+1}`$, the rest taken
on arrival at $`v_{g+1}`$. No cut is admissible when a leg is longer than $`D`$
(it lies wholly on one side of every cut) or when the partial sums step over
the interval: with legs of 200, 200 and 140 minutes and $`D = 270`$ the
interval is $`\{270\}`$ and the sums are 0, 200, 400, 540. The `DRIVING`
certificate then gives the deficit of the best cut,
$`\min_g \max(P_g, \Delta - P_g) - D`$, which is positive because a cut with
both sides within $`D`$ would be admissible. In either admissible case the only
timing consequence is $`B_{g+1} \ge B_g + s_g + \tau_g + b`$: the rest is one
contiguous block of $`b`$ minutes inside the gap, and slack the gap has anyway
(a window ahead) can hold it, so a rest costs time only where the gap is
short of $`b`$. For a fixed $`g`$ the system is again of difference constraints
(section 4). $`\square`$

The block must be free time: under the rules a break is not a period of
availability, such as queueing at a gate. Route sheets place it where the
lemma admitted it: after the service at $`v_g`$ and before the drive if
$`P_g \in [\Delta - D, D]`$, otherwise on arrival at $`v_{g+1}`$ and before its
service (then $`P_{g+1} \in [\Delta - D, D]`$), so that every sheet shows both
stints within $`D`$ (property-tested).

The search filters candidates by $`\Delta + \Delta_{\text{ins}} \le 2D`$ in $`O(1)`$
(a rest only adds time, so all other fast tests remain necessary conditions)
and checks the cheapest ones exactly, trying the admissible gaps in order.
The verifier implements the lemma separately and returns, for an infeasible
route, the certificate of the gap that misses by the fewest minutes (labels
`TRAVEL+REST`) or a `DRIVING` certificate with the excess minutes.

A split break is allowed too. Art. 7 of the EU regulation and point 11 of Order No. 160 let the break
be taken as $`b_1 \ge 15`$ and then $`b_2 \ge 30`$ minutes; only the second part
resets the driving counter.

**Lemma 1a.** A route that fails Lemma 1 is feasible with a split break iff
there are gaps $`g_1 < g_2`$ with $`g_2`$ admissible in the sense of Lemma 1 for
which the system of section 4, with the travel arc of $`g_1`$ lengthened by
$`b_1`$ and that of $`g_2`$ by $`b_2`$, has no negative cycle.

*Proof.* The driving before the second part and after it must each stay
within $`D`$, which is the admissibility of $`g_2`$ in Lemma 1 with the same
"before or after the drive" argument. The first part has no driving
condition of its own (it does not reset the counter) and must come before
the second, so it lies in a gap $`g_1 < g_2`$ (in the same gap the two parts
are one break, already covered by Lemma 1). For fixed $`(g_1, g_2)`$ both
consequences are lengthened travel arcs, a system of difference
constraints. $`\square`$

Both the verifier and the search check try the single break first and then
the $`O(m \cdot |G_2|)`$ pairs, $`G_2`$ the admissible gaps; a Hypothesis
property holds the two to the same answers.

**Lemma 1b (the shortest shift with a rest).** Let $`c_\emptyset`$ be the
shortest duration of the route with no rest at all and $`c_g`$ that with the
rest in gap $`g`$, for a feasible place $`g`$. Then
$`c_\emptyset \le c_g \le c_\emptyset + b`$ (with $`b_1 + b_2`$ in place of $`b`$
for a split break), and the shortest feasible shift of the route is
$`\min_g c_g`$ over the feasible places.

*Proof.* The rest makes one travel arc of the constraint graph more negative
by $`b`$ and changes nothing else. A system that stays feasible has no
negative cycle, so its shortest paths are simple and use that arc at most
once: every path weight drops by at most $`b`$, hence
$`\delta_g(\text{end}, \text{start}) \ge \delta_\emptyset(\text{end}, \text{start}) - b`$,
that is $`c_g \le c_\emptyset + b`$. An added constraint never shortens the
shortest duration, so $`c_g \ge c_\emptyset`$. A split break lengthens two arcs,
by $`b_1`$ and $`b_2`$. The route is feasible iff some place is (Lemmas 1 and 1a),
and each place is its own system of difference constraints, so the shortest
feasible shift is the least $`c_g`$. $`\square`$

The feasibility test of the search stops at the first place that fits; it
only needs a yes or no. The verifier times every place and keeps the
shortest (the earliest gap among equals, a whole break before a split one),
stopping as soon as a place reaches $`c_\emptyset`$. Up to 0.5 it reported the
first feasible place, which on random routes overstated the shift by up to
the whole 45 minutes when a later gap hid the rest in waiting time; duty-time
prices and route sheets used that number. The regression test compares the
reported shift with enumeration of all places.

### A route that has already left the depot

At time $`\tau`$ the vehicle has a frozen prefix $`v_0,\ldots,v_f`$: every stop
whose service has started, and the stop it is already driving towards. Let
$`\Phi`$ be the driving time of that prefix, and let $`\Phi_\star`$ be the driving
from the shift start up to the last *final* break already behind the driver
— a break whose start is at most $`\tau`$, the whole break or the second part
of a split — or $`0`$ if there is none. The residual is $`R = \Phi - \Phi_\star`$.
The open suffix is timed from the ready instant, the later of $`\tau`$ and the
end of a break still in progress. Its legs are $`\sigma_0,\ldots`$, the first of
them the drive from the current position, and $`\Delta^+ = \sum \sigma`$.

**Lemma 1c.** Under the same rule as Lemmas 1 and 1a — one final break on the
route, and a break already begun left where it is:

* if a final break is behind the driver, the suffix is feasible if and only if
  $`R + \Delta^+ \le D`$ and, with no new break, the suffix has no negative cycle
  from the ready instant;
* otherwise it is feasible if and only if $`\Phi + \Delta^+ \le 2D`$ and either
  $`\Phi + \Delta^+ \le D`$ with that same timing, or some *open* gap is
  admissible for the concatenated driving $`\Phi + \Delta^+`$ in the sense of
  Lemma 1 — an endpoint of the gap lies in $`[\Phi + \Delta^+ - D,\ D]`$ — and
  the system with the break in that gap has no negative cycle. A split break
  puts its second part in such a gap and its first part in an earlier open
  gap, or uses a first part already taken.

*Proof.* The prefix is no longer a decision, and a break with start at most
$`\tau`$ is fixed. In the first case the route's one final break has been used,
so none remains to insert, and the counter restarted at $`\Phi_\star`$: the
driving still to come is $`R + \Delta^+`$. In the second case the final break,
if the total needs one, cannot sit on a prefix gap. Lemmas 1 and 1a applied
to the concatenated driving give $`\Phi + \Delta^+ \le 2D`$ and an admissible
gap; the open gaps are those whose partial sums are at least $`\Phi`$, which is
where a scan of the suffix starts. For a fixed open gap the timing
constraints are those of section 4 on the suffix, the prefix clocks being
already realised. A leg of the whole route longer than $`D`$ is still
inadmissible, by the argument in Lemma 1. $`\square`$

The first part of a split may also be booked into a wait the suffix already
has, at no extra cost. That does not change the statement: it is one of the
placements Lemma 1a already allows.

**Corollary (the snapshot).** Rebuild the open stops as a static route that
starts at the current position, at the ready instant, and give that vehicle
the same break rule with the counter started at $`R`$ after a final break and
at $`\Phi`$ otherwise. If a final break is behind the driver, the static route
may not take another. If only the first part of a split is behind him, the
static rule is a single break of length $`b_2`$: the counter has not reset, and
the first part is no longer an open gap. Then the ordinary test of section 4a
accepts the static route if and only if Lemma 1c accepts the suffix. The
partial sums of the static route are exactly the partial sums of the
concatenated driving on the open gaps, and a break already begun is not one
of those gaps.

The search therefore never proposes a suffix that only a fresh driver could
drive. The dispatcher still keeps a proposal only when the independent
verifier accepts the whole day and the verified cost of section 1 strictly
falls: the snapshot is a feasibility screen, the original day is the cost.
The OR-Tools baseline sets no driver break (OR-Tools has break intervals;
this baseline does not use them), so the re-solve-per-order policy refuses a
day with a rest rule. The Rust repair kernel has no argument for
the offset, so a snapshot that carries one is repaired by the Python
reference.

`route_timing` and `route_exact` are the static test with the offset.
`Dispatcher._place` is Lemma 1c on the original day. A property holds the
offset to the same cut as Lemma 1, and the snapshot of a hand-built
continuation to `_place`.

## 4b. Multi-trip days

A multi-trip type lists reload stops: copies of its depot whose service time
is the reload time. A route visits at most `max_trips - 1` of them; it is
still one vehicle-day, so windows, the shift cap $`T_k`$, the rest rule and the
fixed cost apply to the whole day, while capacity applies per trip. With
trips split at reload positions, the load after position $`j`$ in trip $`\theta`$
is

```math
q_j = \sum_{r \in \mathcal D_\theta} q_r \;-\; \sum_{\substack{r \in \mathcal D_\theta\\ d_r \le j}} q_r
\;+\; \sum_{\substack{r \in \mathcal C_\theta\\ p_r \le j}} q_r
\;+\; \sum_{r \text{ pair},\ p_r \le j < d_r} q_r,
```

with $`\mathcal D_\theta`$ the depot deliveries of trip $`\theta`$ (loaded at its
start) and $`\mathcal C_\theta`$ its collections (unloaded at its end). A depot
delivery inserted after position $`i`$ therefore needs room from the start of
its trip to $`i`$, a collection from $`i`$ to the end of its trip; both are prefix
or suffix scans per trip.

Insertion puts orders between the stops a route has, so by itself it can
lengthen a trip but not start one. Reload stops enter plans in three ways:

* before every repair each vehicle with trips to spare gets an empty trip
  before its first trip, between two trips and after the last one. An empty
  trip costs no kilometre, so the repair prices the first order on it at the
  whole way out and back and compares a new trip with a longer one like any
  two places. In half of the steps one trip is also cut in two;
* the merge operator joins two days: $`A \oplus \text{reload} \oplus B`$ keeps
  every trip's loads, so only the timing of the day has to be checked, and
  $`B`$ may come from another (e.g. hired) type if its orders are admissible;
* an order still left out is tried with a reload stop at every place of every
  route that may take one.

Emptied trips are removed (a reload stop that starts, ends or repeats a trip
is dropped), and so is a reload stop whose two trips fit into one load if the
day costs less without it (`vrp/trips.py`).

## 4c. Time-dependent travel

A road profile may carry speed factors $`f_0, f_1, \dots`$ for periods starting
at $`\sigma_0 < \sigma_1 < \dots`$ (Ichoua, Gendreau & Potvin 2003): a trip with
free-flow time $`t`$ leaving at $`x`$ progresses $`f(x)`$ free-flow minutes per
minute. Its arrival $`\alpha_t(x)`$ is continuous, strictly increasing and
piecewise linear (FIFO); its inverse is the latest departure
$`\beta_t(y) = \alpha_t^{-1}(y)`$.

**Lemma 2.** For a fixed sequence, the earliest schedule
$`B_k = \max\big(e_k,\ \alpha_{t_{k-1,k}}(B_{k-1} + s_{k-1})\big)`$ meets all
windows iff any schedule does, and
$`\lambda_k = \min\big(l_k,\ \beta_{t_{k,k+1}}(\lambda_{k+1}) - s_k\big)`$ is the
latest start at $`v_k`$ from which the rest can still be timed.

*Proof.* By induction on $`k`$: every feasible schedule has $`B'_k \ge B_k`$
because $`\alpha`$ and $`\max`$ are monotone; conversely $`B`$ itself respects the
lower bounds and, if $`B'`$ exists, $`B_k \le B'_k \le l_k`$. The statement for
$`\lambda`$ is the mirror argument with the monotone $`\beta`$. $`\square`$

Hence the insertion tests of section 2 stay exact for windows with
$`\alpha`$/$`\beta`$ in place of $`+t`$/$`-t`$. The closed-form shortest duration does
not survive; let $`R(x)`$ be the arrival at the end depot when leaving at $`x`$.

**Lemma 3.** $`R(x) - x`$ is piecewise linear on $`[\max(e_0, a_k), \lambda_0]`$, and its
breakpoints are among the departures that, propagated without waiting, make
some service start at its window opening or make some leg start or end on a
period boundary.

*Proof.* $`R`$ is a composition of the piecewise-linear maps $`\alpha`$ and
$`\max(e_k, \cdot)`$. A map $`\alpha_t`$ bends where its departure or its arrival
crosses a $`\sigma_j`$, and $`\max(e_k,\cdot)`$ bends where its argument equals
$`e_k`$; when some service waits, everything after it is constant in $`x`$ and
adds no breakpoint. Mapping each such event back to the depot through the
$`\beta`$ of the preceding legs gives the stated set. $`\square`$

The verifier evaluates $`R(x) - x`$ at these candidates and at $`\max(e_0, a_k)`$, $`\lambda_0`$
(exact shortest duration, tested against a 400-point grid). The search needs
less: whether some departure keeps the cap $`T_k`$.

**Lemma 3a.** If leaving at $`x`$ takes $`T_k + o`$ minutes with $`o > 0`$, every
departure in $`[x, x + o)`$ is too long as well.

*Proof.* $`R`$ does not decrease, so for $`y`$ in that interval
$`R(y) - y \ge R(x) - y = T_k + o - (y - x) > T_k`$. $`\square`$

One pass along the route from $`x`$ gives $`R(x)`$, the slope of $`R`$ to the right
of $`x`$ and the distance to its next bend, so the linear piece is decided in
closed form and the walk goes on after the bend or after $`x + o`$, whichever is
later. $`R`$ has finitely many bends, so the walk from $`\max(e_0, a_k)`$ ends at the
earliest departure within the cap or passes $`\lambda_0`$ (`traffic.first_within`).
Trying the two ends of the interval is not enough: leaving between two rush
hours may be the only way. Time costs are charged on free-flow minutes.

## 4d. The schedule handed to the driver

The earliest schedule leaves the depot when the shift opens and may wait an
hour at the first window; the latest one may come back later than needed.
Route sheets (`vrp/sheets.py`) use a third schedule
(`schedule.compact_schedule`).

**Lemma 4.** Let the system of section 4 be feasible, $`E`$ the earliest return
($`B_{\text{end}}`$ of the earliest schedule) and
$`c = -\delta(\text{end}, \text{start})`$ the shortest duration. The earliest
schedule of the system with the extra constraint $`B_{\text{start}} \ge E - c`$
exists, returns at $`E`$ and lasts exactly $`c`$.

*Proof.* Eliminating the other variables from a system of difference
constraints (Fourier-Motzkin) leaves difference constraints on
$`(B_{\text{start}}, B_{\text{end}})`$ whose bounds are shortest-path
distances: $`L_0 \le B_{\text{start}} \le U_0`$,
$`L_e \le B_{\text{end}} \le U_e`$ and
$`c \le B_{\text{end}} - B_{\text{start}} \le C`$, so
$`E = \max(L_e, L_0 + c)`$. The point $`(E - c, E)`$ satisfies all of them.
$`E - c \ge L_0`$ because $`E \ge L_0 + c`$. For the upper bound, one path from
the end to the start is $`\text{end} \to z \to \text{start}`$, so
$`\delta(\text{end}, \text{start}) \le -L_e + U_0`$, that is
$`c \ge L_e - U_0`$. If $`E = L_e`$ then $`E - c \le U_0`$; if
$`E = L_0 + c`$ then $`E - c = L_0 \le U_0`$. $`E \le U_e`$ because the earliest
schedule attains $`E`$ and is feasible. The duration of the point is $`c`$, and
$`c \le C`$. So a full schedule with these two values exists, and
the system with $`B_{\text{start}} \ge E - c`$ is feasible. Its earliest
schedule $`B^*`$ is pointwise below that schedule, so $`B^*_{\text{end}} \le E`$,
and $`B^*_{\text{end}} \ge E`$ by the definition of $`E`$. Then
$`B^*_{\text{end}} - B^*_{\text{start}} \le c`$, and it is at least $`c`$ by the
definition of $`c`$. $`\square`$

One more Bellman-Ford run gives $`B^*`$; with a rest the gap is the one the
verifier chose. Under traffic $`R(x) - x`$ need not be monotone, so the
departure is the minimiser of Lemma 3 (the earliest among ties) and the
return may be later than $`E`$. A sheet adds arrivals
$`A_{k+1} = B_k + s_k + t_{k,k+1}`$ (plus $`b`$ in the rest gap, $`\alpha`$ in
place of $`+t`$ under traffic) and waiting $`B_k - A_k`$. Property tests hold
$`B^*`$ to every arc of the constraint graph and to the verifier's $`E`$ and $`c`$
on random routes with ride limits and rests, and to the windows, the FIFO
travel function and the shortest duration under traffic.

## 5. Lateness instead of soft windows

Soft windows hide how late a plan is. The repository keeps windows hard and
prices a delay explicitly (`vrp/lateness.py`):

* The minimal maximum lateness is the least $`\delta`$ such that replacing every
  $`l_k`$ by $`l_k + \delta`$ removes all negative cycles; bisection on
  Bellman-Ford. For a single conflicting window it equals the certificate's
  deficit.
* The minimal total lateness is
  $`\min \sum_k w_k \lambda_k`$ subject to $`B_k \le l_k + \lambda_k`$,
  $`\lambda_k \ge 0`$ and the other constraints of section 4, solved by GLOP.
  The constraint matrix is a network matrix, so the dual is a min-cost flow.

Only windows may be broken. A route that needs a break is solved for every
admissible place of it (Lemmas 1 and 1a) and the least late one is taken. Under
traffic every start time is a non-decreasing function of the departure, so the
earliest departure that keeps the shift cap (Lemma 3a) is the least late at
every stop at once, for the maximum and for any weighted sum.

## 6. Exact CP-SAT model

One `AddCircuit` per vehicle unit over its depot and the service nodes it may
serve; a self-loop means "skip this node", a depot self-loop means "unit
unused". Literal $`x^u_{ij} \Rightarrow B^u_j \ge B^u_i + s_i + t^u_{ij}`$ and
$`Q^u_j = Q^u_i + q_j`$; pairs share the visit literal; ride limits and the
shift cap are linear constraints guarded by it; identical units are used in
order (symmetry breaking). A delivery starts at least $`g_{pd}`$ after its pickup,
where $`g_{pd}`$ is the quickest way from one to the other over any stops, their
service included (Floyd-Warshall): on a road matrix the direct leg can be
longer than a detour and would cut off feasible plans. Travel is rounded
**up** on a 0.01 min grid, so any
model solution is feasible in reals; the verifier re-prices it.

CP-SAT proves the optimum of all 40 random instances of the full model in
[benchmarks/exact-vs-alns.md](benchmarks/exact-vs-alns.md); ALNS reaches it on
all 40.

## 7. Cordeau (2006) DARP as published

`benchmarks/cordeau_exact.py` solves the published model exactly:

* CP-SAT with `AddMultipleCircuit`, route labels ($`V_j = V_i`$ along arcs, the
  first pickup names the route, $`V_i = V_{n+i}`$), load and time propagation,
  ride rows; travel rounded up on a $`10^{-3}`$ grid;
* the compact two-index MIP of Furtado, Munari & Morabito (2017) with
  arc-specific big-M $`M_{ij} = \max(0, l_i + s_i + t_{ij} - e_j)`$, solved by
  SCIP, HiGHS or CBC, and its LP relaxation as a bound.

a2-16: CP-SAT proves 294.25 in 0.6 s; SCIP and HiGHS reach it in 25.9 s and
40.4 s; the LP bound is 85.27 (big-M is weak: 71% gap) —
[benchmarks/solver-lab-a2-16.md](benchmarks/solver-lab-a2-16.md).

## 8. Paratransit kernel specifics

Integer minutes on a zone graph (Floyd-Warshall), curb dwell
$`\max(\text{board}, 5)`$, alighting no earlier than 30 min before an
appointment, detour cap, wheelchair places, accessibility skills, quotas,
linked trips. Valid inequality used by search and verifier alike:

```math
B_{p_r} \ge \max\big(e_r,\ \underline{a}_r - \bar L_r - s_r\big),
\qquad \underline{a}_r = \max(0, \text{appt}_r - 30),\ \bar L_r = \min(L_r, \text{detour}_r)
```

(Dumas, Desrosiers & Soumis 1991).

## 9. How results are compared

A heuristic's result on one instance and one seed is one draw. Method
comparisons in this repository run several seeds per instance and report the
mean, standard deviation and best run; two configurations are compared on
paired runs (same instance, same seed) by the two-sided Wilcoxon
signed-rank test (Wilcoxon 1945; exact null distribution up to 25 untied
pairs, normal approximation with tie and continuity corrections above):
[benchmarks/seed-study.md](benchmarks/seed-study.md). Gaps to published
values are quoted only for verified plans that serve every order, and only
at the reference vehicle count when the reference ranks vehicles first.

## 10. Fleet indicators

A plan's cost does not say how the vehicles worked. `vrp/kpi.py` reads a
feasible plan through its route sheets and reports, per route and for the
day, the indicators of Russian freight practice. With legs $`\ell`$ of length
$`d_\ell`$ and load vector $`q_\ell`$ on board (after the tail stop), capacity
$`Q`$ of the route's vehicle type:

```math
L = \sum_\ell d_\ell,\qquad
L_{\text{гр}} = \sum_{\ell:\, q_\ell \ne 0} d_\ell,\qquad
\beta = \frac{L_{\text{гр}}}{L},\qquad
\gamma^{(k)}_{\text{д}} = \frac{\sum_\ell q^{(k)}_\ell d_\ell}{Q^{(k)} \, L_{\text{гр}}}
```

$`\beta`$ is the mileage utilisation (коэффициент использования пробега),
$`L - L_{\text{гр}}`$ the empty (deadhead) kilometres, $`\gamma_{\text{д}}`$ the
dynamic load utilisation of dimension $`k`$ (динамический коэффициент
использования грузоподъёмности): the transport work done over the work the
body could do on its loaded legs. Empty running is $`\beta`$'s, so
$`\beta\gamma_{\text{д}} = \sum q d / (Q L)`$ is the share of the possible work
over the whole mileage. Day values sum numerators and denominators over
routes (not averages of ratios). Time on duty is the sheet's departure to
return; it splits into driving, service, rest and waiting, and the four add
up to it (tested).

For a depot-delivery day $`\beta < 1`$ always: the run back is empty. For
pickup-and-delivery work between workshops the empty legs are the drives
from one drop to the next pickup, which is what dispatching aims to cut;
the dispatcher's report gives them for a whole replayed shift.

## References

* Berbeglia, G., Cordeau, J.-F., Laporte, G. (2010). Dynamic pickup and delivery problems. *EJOR* 202(1):8–15.
* Boysen, N., Emde, S., Hoeck, M., Kauderer, M. (2015). Part logistics in the automotive industry: decision problems, literature review and research agenda. *EJOR* 242(1):107–120.
* Campbell, A.M., Savelsbergh, M. (2004). Efficient insertion heuristics for vehicle routing and scheduling problems. *Transportation Science* 38(3):369–378.
* Cattaruzza, D., Absi, N., Feillet, D. (2016). Vehicle routing problems with multiple trips. *4OR* 14(3):223–259.
* Christiaens, J., Vanden Berghe, G. (2020). Slack induction by string removals for vehicle routing problems. *Transportation Science* 54(2):417–433.
* Cordeau, J.-F. (2006). A branch-and-cut algorithm for the dial-a-ride problem. *Operations Research* 54(3):573–586.
* Dumas, Y., Desrosiers, J., Soumis, F. (1991). The pickup and delivery problem with time windows. *EJOR* 54(1):7–22.
* Emde, S., Boysen, N. (2012). Optimally routing and scheduling tow trains for JIT-supply of mixed-model assembly lines. *EJOR* 217(2):287–299.
* European Parliament and Council (2006). Regulation (EC) No 561/2006 on driving times and rest periods, art. 7.
* Feillet, D. (2010). A tutorial on column generation and branch-and-price for vehicle routing problems. *4OR* 8(4):407–424.
* Furtado, M., Munari, P., Morabito, R. (2017). Pickup and delivery problem with time windows: a new compact two-index formulation. *Operations Research Letters* 45(4):334–341.
* Goel, A. (2009). Vehicle scheduling and routing with drivers' working hours. *Transportation Science* 43(1):17–26.
* Ho, S.C., Szeto, W.Y., Kuo, Y.-H., Leung, J.M.Y., Petering, M., Tou, T.W.H. (2018). A survey of dial-a-ride problems: literature review and recent developments. *Transportation Research Part B* 111:395–421.
* Ichoua, S., Gendreau, M., Potvin, J.-Y. (2003). Vehicle dispatching with time-dependent travel times. *EJOR* 144(2):379–396.
* Kindervater, G.A.P., Savelsbergh, M.W.P. (1997). Vehicle routing: handling edge exchanges. In Aarts & Lenstra (eds.), *Local Search in Combinatorial Optimization*, Wiley, 337–360.
* Kok, A.L., Meyer, C.M., Kopfer, H., Schutten, J.M.J. (2010). A dynamic programming heuristic for the vehicle routing problem with time windows and European Community social legislation. *Transportation Science* 44(4):442–454.
* Lübbecke, M.E., Desrosiers, J. (2005). Selected topics in column generation. *Operations Research* 53(6):1007–1023.
* Nagata, Y., Bräysy, O. (2009). A powerful route minimization heuristic for the vehicle routing problem with time windows. *Operations Research Letters* 37(5):333–338.
* Potvin, J.-Y., Rousseau, J.-M. (1993). A parallel route building algorithm for the VRPTW. *EJOR* 66(3):331–340.
* Prescott-Gagnon, E., Desaulniers, G., Drexl, M., Rousseau, L.-M. (2010). European driver rules in vehicle routing with time windows. *Transportation Science* 44(4):455–473.
* Rochat, Y., Taillard, É.D. (1995). Probabilistic diversification and intensification in local search for vehicle routing. *Journal of Heuristics* 1(1):147–167.
* Ropke, S., Cordeau, J.-F., Laporte, G. (2007). Models and branch-and-cut algorithms for pickup and delivery problems with time windows. *Networks* 49(4):258–272.
* Ropke, S., Pisinger, D. (2006). An adaptive large neighborhood search heuristic for the pickup and delivery problem with time windows. *Transportation Science* 40(4):455–472.
* Sartori, C.S., Buriol, L.S. (2020). A study on the pickup and delivery problem with time windows: matheuristics and new instances. *Computers & Operations Research* 124:105065.
* Savelsbergh, M.W.P. (1992). The vehicle routing problem with time windows: minimizing route duration. *ORSA Journal on Computing* 4(2):146–154.
* Shaw, P. (1998). Using constraint programming and local search methods to solve vehicle routing problems. *CP 1998*, LNCS 1520:417–431.
* Subramanian, A., Uchoa, E., Ochi, L.S. (2013). A hybrid algorithm for a class of vehicle routing problems. *Computers & Operations Research* 40(10):2519–2531.
* Toth, P., Vigo, D. (2003). The granular tabu search and its application to the vehicle-routing problem. *INFORMS Journal on Computing* 15(4):333–346.
* Vidal, T. (2022). Hybrid genetic search for the CVRP: open-source implementation and SWAP* neighborhood. *Computers & Operations Research* 140:105643.
* Vidal, T., Crainic, T.G., Gendreau, M., Prins, C. (2013). A hybrid genetic algorithm with adaptive diversity management for a large class of vehicle routing problems with time-windows. *Computers & Operations Research* 40(1):475–489.
* Wilcoxon, F. (1945). Individual comparisons by ranking methods. *Biometrics Bulletin* 1(6):80–83.
* Wouda, N.A., Lan, L., Kool, W. (2024). PyVRP: a high-performance VRP solver package. *INFORMS Journal on Computing* 36(4):943–955.
