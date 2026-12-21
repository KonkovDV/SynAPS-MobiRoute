"""Second and later trips of a multi-trip vehicle: open one, or do without one.

A route enters its next trip at a reload stop. Insertion puts orders between
the stops a route already has, so it can lengthen a trip but never start one.
Left at that, the search keeps paying for hired trucks while its own vans
make one trip of the three they could, and one van with room for 5 pallets
and two orders of 4 leaves the second order at the depot. A new trip must be
a place like any other:

* :meth:`Trips.offer` puts an empty trip, a bare reload stop, before the
  first trip, between two trips and after the last one of every vehicle with
  trips to spare. The repair then prices a new trip and a longer one the same
  way. Trips that stay empty are dropped again (:meth:`Trips.tidy`);
* :meth:`Trips.seed` cuts a trip in two at a random place, so that the repair
  may fill both halves;
* :meth:`Trips.open_for` puts a left-out order on a new trip. For every
  multi-trip route with a trip to spare it tries a reload stop at each place,
  both ends included, and inserts the order into the route that results: the
  reload empties the vehicle, so the order may fit on either side of it. The
  cheapest legal result is taken when it costs less than leaving the order
  out: always for an order that must be served, up to its price for an
  optional one;
* :meth:`Trips.shorten` takes out a reload stop whose two trips fit into one.
"""

from __future__ import annotations

import random
from collections.abc import Sequence

from mobiroute.vrp.fleet import peak_load, route_money
from mobiroute.vrp.insertion import EPS, Compiled, apply_insertion, remainder_ok, tidy_reloads
from mobiroute.vrp.merge import InsertFn, RouteCheck
from mobiroute.vrp.solution import Route, Solution


class Trips:
    """Opens, seeds and drops trips of multi-trip vehicles (see module docstring)."""

    def __init__(self, c: Compiled, insert: InsertFn, route_ok: RouteCheck) -> None:
        self.c = c
        self.insert = insert
        self.route_ok = route_ok
        self.enabled = c.has_reload

    def _spare_stop(self, sol: Solution, route: Route) -> int | None:
        """A reload stop nobody uses, if ``route`` may still open a trip."""
        c = self.c
        t = route.vehicle_type
        if sum(1 for n in route.nodes if c.reload_of[n] >= 0) >= c.max_reloads[t]:
            return None
        used = {n for r in sol.routes if r.vehicle_type == t for n in r.nodes}
        return next((n for n in c.reload_nodes[t] if n not in used), None)

    def open_for(self, sol: Solution) -> Solution | None:
        """``sol`` with one left-out order on a new trip, or ``None`` if none pays."""
        c = self.c
        if not self.enabled or not sol.unassigned:
            return None
        best: tuple[float, int, int, list[int]] | None = None
        for ri, route in enumerate(sol.routes):
            t = route.vehicle_type
            stop = self._spare_stop(sol, route)
            if stop is None or not route.nodes:
                continue
            money = route_money(c, t, route.nodes)
            for r in sorted(sol.unassigned):
                if t not in c.allowed[r]:
                    continue
                for k in range(len(route.nodes) + 1):
                    found = self._with_reload(t, route.nodes, k, stop, r)
                    if found is None:
                        continue
                    gain = c.penalty[r] - (route_money(c, t, found) - money)
                    if gain > 1e-9 and (best is None or (gain, -r) > (best[0], -best[1])):
                        best = (gain, r, ri, found)
        if best is None:
            return None
        _, r, ri, nodes = best
        routes = [route.copy() for route in sol.routes]
        routes[ri] = Route(routes[ri].vehicle_type, nodes)
        return Solution(routes, set(sol.unassigned) - {r})

    def _with_reload(self, t: int, nodes: list[int], k: int, stop: int, r: int) -> list[int] | None:
        """``nodes`` with a reload after position ``k`` and order ``r`` at its best place."""
        c = self.c
        base = [*nodes[:k], stop, *nodes[k:]]
        found = self.insert(t, base, r)
        if found is None:
            return None
        out = tidy_reloads(c, apply_insertion(c, base, r, found[1], found[2]))
        # The reload alone may break a window, which insertion takes for granted.
        return out if self.route_ok(t, out) else None

    def seed(self, sol: Solution, rng: random.Random) -> Solution:
        """``sol`` with a reload stop at a random place of a random route that may take one."""
        spare = [
            (ri, stop)
            for ri, route in enumerate(sol.routes)
            if route.nodes and (stop := self._spare_stop(sol, route)) is not None
        ]
        if not spare:
            return sol
        ri, stop = spare[rng.randrange(len(spare))]
        t, nodes = sol.routes[ri].vehicle_type, sol.routes[ri].nodes
        k = rng.randrange(len(nodes) + 1)
        cut = [*nodes[:k], stop, *nodes[k:]]
        if not self.route_ok(t, cut):
            return sol
        routes = list(sol.routes)
        routes[ri] = Route(t, cut)
        return Solution(routes, set(sol.unassigned))

    def offer(self, sol: Solution, rng: random.Random) -> Solution:
        """``sol`` with an empty trip wherever a vehicle may still start one.

        The places are the two ends of the day and the gaps between two trips;
        a vehicle with fewer trips left than places gets them at random ones.
        """
        c = self.c
        used = {n for r in sol.routes for n in r.nodes if c.reload_of[n] >= 0}
        spare = [[n for n in c.reload_nodes[t] if n not in used] for t in range(c.n_types)]
        routes = []
        for route in sol.routes:
            t, nodes = route.vehicle_type, route.nodes
            stops = [k for k, n in enumerate(nodes) if c.reload_of[n] >= 0]
            left = min(c.max_reloads[t] - len(stops), len(spare[t]))
            if nodes and left > 0:
                places = [0, *stops, len(nodes)]
                if left < len(places):
                    places = sorted(rng.sample(places, left))
                for k in reversed(places):
                    cut = [*nodes[:k], spare[t][-1], *nodes[k:]]
                    if self.route_ok(t, cut):
                        spare[t].pop()
                        nodes = cut
            routes.append(Route(t, nodes))
        return Solution(routes, set(sol.unassigned))

    def tidy(self, sol: Solution) -> Solution:
        """``sol`` without the reload stops that start, end or repeat a trip."""
        c = self.c
        routes = [Route(r.vehicle_type, tidy_reloads(c, r.nodes)) for r in sol.routes]
        return Solution([r for r in routes if r.nodes], set(sol.unassigned))

    def shorten(self, sol: Solution) -> Solution:
        """``sol`` without the reload stops whose two trips fit into one and cost less so."""
        routes: list[Route] | None = None
        for ri, route in enumerate(sol.routes):
            nodes = self._shorter(route.vehicle_type, route.nodes)
            if nodes is not None:
                routes = routes or [r.copy() for r in sol.routes]
                routes[ri] = Route(route.vehicle_type, nodes)
        return sol if routes is None else Solution(routes, set(sol.unassigned))

    def _shorter(self, t: int, nodes: Sequence[int]) -> list[int] | None:
        c = self.c
        cur = list(nodes)
        changed = False
        k = 0
        while k < len(cur):
            if c.reload_of[cur[k]] >= 0:
                rest = [*cur[:k], *cur[k + 1 :]]
                peak = peak_load(c, rest)
                if (
                    all(peak[d] <= c.cap[t][d] + EPS for d in range(c.dims))
                    and route_money(c, t, rest) < route_money(c, t, cur) - 1e-9
                    and remainder_ok(c, t, cur, rest, self.route_ok)
                ):
                    cur, changed = rest, True
                    continue
            k += 1
        return cur if changed else None
