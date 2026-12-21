"""Merge two routes onto one vehicle, possibly of another type.

Insertion keeps the vehicle type of a route, and :class:`~mobiroute.vrp.fleet.TypeAssigner`
re-types finished routes one by one. Neither can replace two small routes
by one route on a larger vehicle: every single step on the way is worse
(the first order moved leaves two half-empty routes, both paying their fee).
This operator makes the whole step at once:

* for a pair of routes ``(A, B)`` and a vehicle type ``k`` that may carry
  every order of both (skills, capacity of each order), start from ``A``
  re-timed on ``k`` and insert the orders of ``B`` one by one, cheapest
  first, with the same exact feasibility tests as the repair step;
* the merge is worth it when the merged route costs less than ``A`` and
  ``B`` together; the best merge over all pairs and types is applied, and
  the scan repeats until no merge saves money;
* the types of the result are then re-picked by the transportation model.

Type ``k`` needs a unit once ``A`` and ``B`` are gone. When all of them are
out, one can be freed: its route moves to another type, whose route may move
on in turn, until a type with a spare unit (or an optional order's price)
ends the chain. The cheapest chain is a shortest path in the residual graph
of the transportation problem and is charged to the merge
(:meth:`RouteMerger._unit_prices`). Without it the large vehicle stays with
whatever small route got it first, and the two routes that together need it
are never tried on it.

On instances with multi-trip vehicles the same scan also *chains* trips:
``A + reload + B`` on a multi-trip type keeps every trip's loads, so only the
day's timing is checked, and either may be a hired vehicle's route moved onto
an own vehicle's trip (:meth:`RouteMerger._chain`). Routes that already
reload keep their type and are only chained.

Pairs are pruned before any insertion: the combined peak load must fit the
largest admissible type, and only the ``neighbours`` routes nearest to a
route (by the distance between their stop centroids) are tried with it.
The operator is deterministic and uses the repair kernel's insertion when
it is available, so both backends produce identical plans.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from itertools import combinations

from mobiroute.vrp.fleet import TypeAssigner, peak_load, route_money
from mobiroute.vrp.insertion import EPS, Compiled, apply_insertion
from mobiroute.vrp.solution import Route, Solution

#: ``(vehicle type, current nodes, request) -> (delta cost, i, j)`` or ``None``.
InsertFn = Callable[[int, list[int], int], "tuple[float, int, int] | None"]
#: ``(vehicle type, nodes) -> feasible``, timing checked exactly.
RouteCheck = Callable[[int, list[int]], bool]
#: Money and stops of two routes on one vehicle, ``None`` if it cannot be driven.
_Merged = tuple[float, list[int]] | None
#: ``(from type, to type) -> [(extra money, route), ...]``, cheapest first.
_Exchanges = dict[tuple[int, int], list[tuple[float, int]]]


class RouteMerger:
    """Best-improvement merging of route pairs (see module docstring)."""

    def __init__(
        self,
        c: Compiled,
        insert: InsertFn,
        route_ok: RouteCheck,
        assigner: TypeAssigner,
        *,
        neighbours: int = 4,
    ) -> None:
        self.c = c
        self.insert = insert
        self.route_ok = route_ok
        self.assigner = assigner
        self.neighbours = neighbours
        inst = c.inst
        self.x = [nd.x for nd in inst.nodes]
        self.y = [nd.y for nd in inst.nodes]
        #: Merged routes and their money by (type, A, B), ``None`` if infeasible.
        self._tried: dict[
            tuple[int, tuple[int, ...], tuple[int, ...]], tuple[float, list[int]] | None
        ] = {}

    # -- pruning ---------------------------------------------------------
    def _centroid(self, nodes: Sequence[int]) -> tuple[float, float]:
        n = len(nodes)
        return (sum(self.x[v] for v in nodes) / n, sum(self.y[v] for v in nodes) / n)

    def _candidate_pairs(self, routes: list[Route]) -> list[tuple[int, int]]:
        # Routes with reload stops keep their type and are only chained.
        plain = [k for k, r in enumerate(routes) if not self._reloads(r.nodes)]
        cents = {k: self._centroid(routes[k].nodes) for k in plain}
        pairs: set[tuple[int, int]] = set()
        for a in plain:
            ax, ay = cents[a]
            near = sorted(
                (math.hypot(ax - cents[b][0], ay - cents[b][1]), b) for b in plain if b != a
            )
            for _, b in near[: self.neighbours]:
                pairs.add((min(a, b), max(a, b)))
        return sorted(pairs)

    def _reloads(self, nodes: Sequence[int]) -> int:
        c = self.c
        return sum(1 for n in nodes if c.reload_of[n] >= 0) if c.has_reload else 0

    # -- a unit for the merged route -----------------------------------------
    def _exchanges(self, routes: list[Route], money: list[float]) -> _Exchanges:
        """For each pair of types, the three routes that move between them for least money."""
        refuse = bool(self.assigner.optional)
        moves: _Exchanges = {}
        for x, route in enumerate(routes):
            prices = self.assigner.prices(self.assigner.offers(route), refuse)
            for u, price in prices.items():
                if u != route.vehicle_type:
                    key = (route.vehicle_type, u)
                    moves.setdefault(key, []).append((price - money[x], x))
        # Two routes are gone when a merge asks, so three always leave one.
        return {key: sorted(found)[:3] for key, found in moves.items()}

    def _unit_prices(self, spare: list[int], moves: _Exchanges, a: int, b: int) -> list[float]:
        """Money for one more unit of each type once routes ``a`` and ``b`` are gone.

        Zero where a unit is spare. Elsewhere the shortest path to a type with
        a spare unit, each arc being the cheapest route that can change over;
        a vehicle whose route is refused stays home and is spare by itself.
        """
        n = self.c.n_types
        price = [0.0 if units > 0 else math.inf for units in spare]
        price.append(0.0)  # the vehicle that stays home
        arcs = []
        for (t, u), found in moves.items():
            if spare[t] > 0:
                continue
            step = next((delta for delta, x in found if x not in (a, b)), None)
            if step is not None:
                arcs.append((t, u, step))
        for _ in range(n):
            shorter = False
            for t, u, step in arcs:
                if step + price[u] < price[t] - 1e-9:
                    price[t] = step + price[u]
                    shorter = True
            if not shorter:
                break
        return price

    # -- chaining trips ----------------------------------------------------
    def _chain(self, t: int, first: Route, second: Route, stop: int) -> _Merged:
        """``first``, a reload, ``second`` as one day of type ``t``.

        Each trip keeps its own loads, so capacity holds per trip, and the
        exact check covers windows, the shift cap and the rest rule over the
        whole day. The day saves a vehicle and pays the reload stop.
        """
        nodes = [*first.nodes, stop, *second.nodes]
        key = (t, (*first.nodes, -1), tuple(second.nodes))
        if key not in self._tried:
            ok = self.route_ok(t, nodes)
            self._tried[key] = (route_money(self.c, t, nodes), nodes) if ok else None
        found = self._tried[key]
        # The reload stops of a type are copies of one place, so the answer
        # holds for any of them, but only ``stop`` is known to be free now.
        return None if found is None else (found[0], nodes)

    def _chainable(self, t: int, route: Route) -> bool:
        """Whether ``route`` can be a trip of type ``t``, timing aside."""
        c = self.c
        if route.vehicle_type == t:
            return True
        if self._reloads(route.nodes):
            return False  # its reload stops belong to its own type
        if any(t not in c.allowed[r] for r in c.requests_of(route.nodes)):
            return False
        peak = peak_load(c, route.nodes)
        return all(peak[d] <= c.cap[t][d] + EPS for d in range(c.dims))

    def _types_for(self, a: Route, b: Route) -> list[int]:
        c = self.c
        requests = c.requests_of(a.nodes) | c.requests_of(b.nodes)
        allowed = set(range(c.n_types))
        for r in requests:
            allowed &= set(c.allowed[r])
        peak_a = peak_load(c, a.nodes)
        peak_b = peak_load(c, b.nodes)
        # The merged peak is at least each route's own peak.
        return [
            t
            for t in sorted(allowed)
            if all(max(peak_a[d], peak_b[d]) <= c.cap[t][d] + EPS for d in range(c.dims))
        ]

    # -- one merge -------------------------------------------------------
    def _merge(self, t: int, base: Route, other: Route) -> list[int] | None:
        """Orders of ``other`` inserted into ``base`` re-timed on type ``t``."""
        c = self.c
        nodes = list(base.nodes)
        if t != base.vehicle_type and not self.route_ok(t, nodes):
            return None
        todo = sorted(c.requests_of(other.nodes))
        while todo:
            best: tuple[float, int, int, int] | None = None
            for r in todo:
                found = self.insert(t, nodes, r)
                if found is not None and (best is None or (found[0], r) < (best[0], best[1])):
                    best = (found[0], r, found[1], found[2])
            if best is None:
                return None
            _, r, i, j = best
            nodes = apply_insertion(c, nodes, r, i, j)
            todo.remove(r)
        return nodes

    def _merged(self, t: int, big: Route, small: Route) -> _Merged:
        key = (t, tuple(big.nodes), tuple(small.nodes))
        if key not in self._tried:
            nodes = self._merge(t, big, small)
            self._tried[key] = None if nodes is None else (route_money(self.c, t, nodes), nodes)
        return self._tried[key]

    def _proposals(
        self, routes: list[Route]
    ) -> Iterator[tuple[int, int, int, Callable[[], _Merged]]]:
        """``(a, b, type, route)`` of every merge and chain worth pricing."""
        c = self.c
        if c.has_reload:
            taken = {n for r in routes for n in r.nodes if c.reload_of[n] >= 0}
            trips = [self._reloads(r.nodes) for r in routes]
            for t in range(c.n_types):
                stop = next((n for n in c.reload_nodes[t] if n not in taken), None)
                if stop is None:
                    continue
                able = [k for k, r in enumerate(routes) if self._chainable(t, r)]
                for a, b in combinations(able, 2):
                    if trips[a] + trips[b] < c.max_reloads[t]:
                        for x, y in ((a, b), (b, a)):
                            yield a, b, t, partial(self._chain, t, routes[x], routes[y], stop)
        for a, b in self._candidate_pairs(routes):
            # Insert the shorter route into the longer one.
            big, small = routes[a], routes[b]
            if len(big.nodes) < len(small.nodes):
                big, small = small, big
            for t in self._types_for(big, small):
                yield a, b, t, partial(self._merged, t, big, small)

    def _best(self, routes: list[Route]) -> tuple[int, int, int, list[int], bool] | None:
        """The merge that saves most: ``(a, b, type, nodes, whether a unit must be freed)``."""
        c = self.c
        used = [0] * c.n_types
        for r in routes:
            used[r.vehicle_type] += 1
        money = [route_money(c, r.vehicle_type, r.nodes) for r in routes]
        moves: _Exchanges | None = None
        best: tuple[float, int, int, int, list[int]] | None = None
        freed = False
        for a, b, t, route in self._proposals(routes):
            spare = [have - out for have, out in zip(c.count, used, strict=True)]
            spare[routes[a].vehicle_type] += 1
            spare[routes[b].vehicle_type] += 1
            unit = 0.0
            if spare[t] < 1:
                if moves is None:
                    moves = self._exchanges(routes, money)
                unit = self._unit_prices(spare, moves, a, b)[t]
                if unit == math.inf:
                    continue
            found = route()
            if found is None:
                continue
            saving = money[a] + money[b] - found[0] - unit
            cand = (-saving, a, b, t, found[1])
            if saving > 1e-9 and (best is None or cand[:4] < best[:4]):
                best, freed = cand, spare[t] < 1
        return None if best is None else (*best[1:], freed)

    def improve(self, sol: Solution) -> Solution:
        routes = [r.copy() for r in sol.routes if r.nodes]
        unassigned: set[int] = set(sol.unassigned)
        changed = False
        while len(routes) >= 2:
            best = self._best(routes)
            if best is None:
                break
            a, b, t, nodes, freed = best
            merged = [r for k, r in enumerate(routes) if k not in (a, b)]
            merged.append(Route(t, list(nodes)))
            if freed:
                refuse = bool(self.assigner.optional)
                found = self.assigner.assign(merged, unassigned, refuse=refuse)
                assert found is not None  # the chain of moves is one such plan
                merged, unassigned = found[1].routes, found[1].unassigned
            routes = merged
            changed = True
        if len(self._tried) > 100_000:
            self._tried.clear()
        if not changed:
            return sol
        return self.assigner.improve(Solution(routes, unassigned))
