"""Best vehicle type for every route and the orders to refuse: a transportation problem.

Insertion builds routes one order at a time, so a vehicle whose fixed fee is
charged up front is never attractive for a single order, even when the whole
route would be cheaper on it. It also takes every order that fits, whatever
the order is worth. After each repair the engine therefore decides anew, for
every finished route, which type drives it and which of its optional orders
are refused:

* a route may move to any type whose capacity, skills, profile, shift and cap
  keep it feasible (checked exactly, schedule included);
* an order with a finite ``penalty`` may be left out at that price;
* type ``k`` offers at most ``count_k`` units.

The two decisions are one problem. Taken in turn, the cheap vehicle goes to
the route it saves most on; that route is then refused, and so is an order
that would have paid on the cheap vehicle but not on the dear one it was
left with. Let ``v_t(r)`` be the least money route ``r`` can cost on type
``t``, over the subsets ``S`` of its optional orders whose absence leaves a
route legal on ``t``: the money of ``r`` without ``S`` plus the prices of
``S``. If every order of ``r`` is optional, the vehicle may also stay at the
depot for the sum of their prices, and any number of routes may choose that.

With the stop sequences fixed, the least objective over all choices of types
and refusals is the optimum of the transportation problem with costs
``v_t(r)``: routes share nothing but the units of a type, so inside a cell
the best ``S`` can be picked on its own, and a route that is not driven takes
no unit. The problem is solved exactly as a min-cost flow (source → route →
type → sink) by successive shortest paths with Bellman-Ford on the residual
graph. ``v`` itself is exact up to ``EXACT_REFUSAL`` optional orders on a
route; on a longer one orders are refused one at a time while that gains.

Offers per route are cached by its stop sequence, because ALNS leaves most
routes untouched between iterations, and nothing is solved when no route has
an offer below what it costs now.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from itertools import combinations, pairwise

from mobiroute.vrp.insertion import EPS, Compiled, remainder_ok, route_loads, tidy_reloads
from mobiroute.vrp.solution import Route, Solution, charged_time, route_cost

#: Optional orders on one route up to which every subset of them is priced for
#: refusal. Two orders may each be worth refusing while the other one stays,
#: and taking out the wrong one first ends with an empty route.
EXACT_REFUSAL = 4

RouteCheck = Callable[[int, list[int]], bool]
Assignment = Callable[[Sequence[dict[int, float]], Sequence[int]], "list[int] | None"]


def road_money(c: Compiled, t: int, nodes: Sequence[int]) -> float:
    """Fee, arcs and service of this route on type ``t``: its price before any waiting."""
    cost = c.cost[t]
    seq = [c.start[t], *nodes, c.end[t]]
    total = c.open_cost[t]
    for a, b in pairwise(seq):
        total += cost[a][b]
    service = 0.0
    for n in nodes:  # sum() rounds differently from the kernel
        service += c.s[n]
    return total + c.svc_rate[t] * service


def route_money(c: Compiled, t: int, nodes: Sequence[int]) -> float:
    """What the search pays for this route on type ``t``.

    With ``time_cost == "duty"`` the waiting of the shortest schedule is
    added at the time rate, so the plan is priced as ``evaluate`` prices it.
    """
    total = road_money(c, t, nodes)
    if c.inst.time_cost == "duty" and nodes:
        key = (t, tuple(nodes))
        extra = c.duty_extra.get(key)
        if extra is None:
            _d, driving, service = route_cost(c.inst, t, nodes)
            extra = c.svc_rate[t] * (charged_time(c.inst, t, nodes) - driving - service)
            c.duty_extra[key] = extra
        total += extra
    return total


def peak_load(c: Compiled, nodes: Sequence[int]) -> list[float]:
    """Highest load per dimension along a route (per trip if it reloads)."""
    rows = route_loads(c, nodes)
    return [max(row[d] for row in rows) for d in range(c.dims)]


def min_cost_assignment(
    options: Sequence[dict[int, float]], capacity: Sequence[int]
) -> list[int] | None:
    """Assign every row one column, column ``k`` at most ``capacity[k]`` times.

    Successive shortest paths: push one unit at a time along the cheapest
    source-to-sink path of the residual graph (Bellman-Ford, since reverse
    arcs carry negative costs). Returns the column per row, or ``None`` if no
    complete assignment exists.
    """
    rows = len(options)
    cols = len(capacity)
    source, sink = rows + cols, rows + cols + 1
    n = rows + cols + 2
    # Arc lists: to, residual capacity, cost, index of the reverse arc.
    graph: list[list[list[float]]] = [[] for _ in range(n)]

    def add(u: int, v: int, cap: int, cost: float) -> None:
        graph[u].append([v, cap, cost, len(graph[v])])
        graph[v].append([u, 0, -cost, len(graph[u]) - 1])

    for r in range(rows):
        add(source, r, 1, 0.0)
        for k, cost in sorted(options[r].items()):
            add(r, rows + k, 1, cost)
    for k in range(cols):
        if capacity[k] > 0:
            add(rows + k, sink, capacity[k], 0.0)
    for _ in range(rows):
        dist = [math.inf] * n
        prev: list[tuple[int, int] | None] = [None] * n
        dist[source] = 0.0
        for _ in range(n - 1):
            changed = False
            for u in range(n):
                if dist[u] == math.inf:
                    continue
                for idx, (v, cap, cost, _rev) in enumerate(graph[u]):
                    if cap > 0 and dist[u] + cost < dist[int(v)] - 1e-12:
                        dist[int(v)] = dist[u] + cost
                        prev[int(v)] = (u, idx)
                        changed = True
            if not changed:
                break
        if dist[sink] == math.inf:
            return None
        v = sink
        while v != source:
            step = prev[v]
            assert step is not None
            u, idx = step
            arc = graph[u][idx]
            arc[1] -= 1
            graph[v][int(arc[3])][1] += 1
            v = u
    out = [-1] * rows
    for r in range(rows):
        for v, cap, _cost, _rev in graph[r]:
            if rows <= v < rows + cols and cap == 0:
                out[r] = int(v) - rows
    return out


@dataclass(frozen=True, slots=True)
class Offer:
    """The cheapest way to drive a route on one vehicle type, or not to drive it."""

    #: What the plan pays: the route and the prices of the refused orders.
    money: float
    nodes: tuple[int, ...]
    refused: frozenset[int]


@dataclass(frozen=True, slots=True)
class _Offers:
    #: The route as it stands, on its own type and on every other that may drive it.
    whole: dict[int, float]
    #: The best offer per type; column ``n_types`` is the vehicle that stays home.
    best: dict[int, Offer]


class TypeAssigner:
    """Re-picks vehicle types and refused orders of a plan (see module docstring)."""

    def __init__(
        self,
        c: Compiled,
        route_ok: RouteCheck,
        optional: AbstractSet[int] = frozenset(),
        solve: Assignment | None = None,
    ) -> None:
        self.c = c
        self.route_ok = route_ok
        self.optional = optional
        self.solve = solve or min_cost_assignment
        self.cache: dict[tuple[int, ...], _Offers] = {}

    def offers(self, route: Route) -> _Offers:
        """What each type can do for ``route``."""
        key = tuple(route.nodes)
        cached = self.cache.get(key)
        if cached is not None and route.vehicle_type in cached.whole:
            return cached
        c = self.c
        own = route.vehicle_type
        on = c.requests_of(route.nodes)
        free = on & self.optional
        types: Sequence[int] = range(c.n_types)
        if c.has_reload and any(c.reload_of[n] >= 0 for n in route.nodes):
            types = (own,)  # reload stops belong to one vehicle type
        peak = peak_load(c, route.nodes)
        whole: dict[int, float] = {}
        best: dict[int, Offer] = {}
        for t in types:
            if t == own or (
                all(t in c.allowed[r] for r in on)
                and all(peak[d] <= c.cap[t][d] + EPS for d in range(c.dims))
                and self.route_ok(t, route.nodes)
            ):
                whole[t] = route_money(c, t, route.nodes)
            offer = self._offer(t, route.nodes, on, free, whole.get(t))
            if offer is not None:
                best[t] = offer
        if free == on:
            best[c.n_types] = Offer(math.fsum(c.penalty[r] for r in on), (), frozenset(on))
        found = _Offers(whole, best)
        if len(self.cache) > 200_000:
            self.cache.clear()
        self.cache[key] = found
        return found

    def _offer(
        self, t: int, nodes: list[int], on: set[int], free: set[int], whole: float | None
    ) -> Offer | None:
        """The least of ``v_t`` over the subsets tried; ``whole`` is the route's own money."""
        c = self.c
        base = None if whole is None else Offer(whole, tuple(nodes), frozenset())
        if not free:
            return base
        out = frozenset(r for r in on if t not in c.allowed[r])
        if not out <= free:
            return None  # an order that must be served may not ride on this type
        choice = sorted(free - out)
        if len(choice) > EXACT_REFUSAL:
            best = base if not out else self._without(t, nodes, out, whole is not None)
            while best is not None:
                steps = (
                    self._without(t, nodes, best.refused | {r}, whole is not None)
                    for r in choice
                    if r not in best.refused
                )
                step = min((x for x in steps if x is not None), key=_by_money, default=None)
                if step is None or step.money >= best.money - 1e-9:
                    return best
                best = step
            return None
        best = base
        for size in range(0 if out else 1, len(choice) + 1):
            for more in combinations(choice, size):
                step = self._without(t, nodes, out | set(more), whole is not None)
                if step is not None and (best is None or step.money < best.money - 1e-9):
                    best = step
        return best

    def _without(
        self, t: int, nodes: list[int], refused: frozenset[int], legal: bool
    ) -> Offer | None:
        """``nodes`` on type ``t`` without some orders; ``legal`` if the whole route is."""
        c = self.c
        rest = [n for n in nodes if c.node_req[n] not in refused]
        if c.has_reload:
            rest = tidy_reloads(c, rest)
        if not rest:
            return None  # the vehicle that stays home is a column of its own
        if legal:
            if not remainder_ok(c, t, nodes, rest, self.route_ok):
                return None
        else:
            peak = peak_load(c, rest)
            if any(peak[d] > c.cap[t][d] + EPS for d in range(c.dims)):
                return None
            if not self.route_ok(t, rest):
                return None
        prices = math.fsum(c.penalty[r] for r in refused)
        return Offer(route_money(c, t, rest) + prices, tuple(rest), refused)

    def improve(self, sol: Solution, *, refuse: bool = False) -> Solution:
        """``sol`` with the best types for its routes and, if ``refuse``, the best refusals."""
        refuse = refuse and bool(self.optional)
        if self.c.n_types == 1 and not refuse:
            return sol
        routes = [r for r in sol.routes if r.nodes]
        if not routes:
            return sol
        rows = [self.offers(r) for r in routes]
        now = [row.whole[r.vehicle_type] for row, r in zip(rows, routes, strict=True)]
        least = (min(self.prices(row, refuse).values()) for row in rows)
        if not any(low < money - 1e-9 for low, money in zip(least, now, strict=True)):
            return sol
        found = self.assign(routes, sol.unassigned, refuse=refuse)
        return sol if found is None or found[0] >= sum(now) - 1e-9 else found[1]

    @staticmethod
    def prices(row: _Offers, refuse: bool) -> dict[int, float]:
        """Money of a route per type, with refusals (and the vehicle at home) or without."""
        return {t: o.money for t, o in row.best.items()} if refuse else row.whole

    def assign(
        self, routes: Sequence[Route], unassigned: AbstractSet[int], *, refuse: bool
    ) -> tuple[float, Solution] | None:
        """The optimum of the transportation problem and its plan, ``None`` if there is none.

        The types the routes have now need not respect the size of the fleet.
        """
        rows = [self.offers(r) for r in routes]
        options = [self.prices(row, refuse) for row in rows]
        units = [*self.c.count, len(routes)] if refuse else self.c.count
        choice = self.solve(options, units)
        if choice is None:
            return None
        after = sum(o[t] for o, t in zip(options, choice, strict=True))
        if not refuse:
            moved = [Route(t, list(r.nodes)) for t, r in zip(choice, routes, strict=True)]
            return after, Solution(moved, set(unassigned))
        picked = [(t, row.best[t]) for row, t in zip(rows, choice, strict=True)]
        return after, Solution(
            [Route(t, list(o.nodes)) for t, o in picked if o.nodes],
            set(unassigned).union(*(o.refused for _t, o in picked)),
        )


def _by_money(offer: Offer) -> float:
    return offer.money
