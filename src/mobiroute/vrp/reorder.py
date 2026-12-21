"""Move orders inside their routes when waiting is paid for.

Insertion and removal price an order by the legs around it. With
``time_cost == "duty"`` a route also pays for the minutes it waits, which
those prices leave out, so the place with the shortest legs need not be the
cheapest one. On a plan about to become the best, every order is tried at
every place of its own route and priced in full, the best move is made, and
this repeats until no order gains.

The fee, the legs and the service are what the route costs before any
waiting, so they bound its money from below. A place whose bound is not
below the money of the route as it stands is skipped without a schedule:
on a route that waits little, nearly all of them are.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from itertools import pairwise

from mobiroute.vrp.fleet import RouteCheck, peak_load, route_money
from mobiroute.vrp.insertion import EPS, Compiled
from mobiroute.vrp.solution import Route, Solution


class Reorder:
    """Best moves of single orders within a route (see module docstring)."""

    def __init__(self, c: Compiled, route_ok: RouteCheck) -> None:
        self.c = c
        self.route_ok = route_ok
        self.enabled = c.inst.time_cost == "duty"
        #: Pay per free-flow minute that the fastest period of the day may save.
        self.saved = [
            rate * (1.0 - 1.0 / max(1.0, *speed.factors)) if speed is not None else 0.0
            for rate, speed in zip(c.svc_rate, c.speed, strict=True)
        ]
        self._done: dict[tuple[int, tuple[int, ...]], list[int]] = {}

    def improve(self, sol: Solution) -> Solution:
        """``sol`` with the stops of each route in an order no single move improves."""
        if not self.enabled:
            return sol
        routes = [Route(r.vehicle_type, self.settle(r.vehicle_type, r.nodes)) for r in sol.routes]
        return Solution(routes, set(sol.unassigned))

    def settle(self, t: int, nodes: list[int]) -> list[int]:
        """``nodes`` after every gaining move of one order within the route."""
        key = (t, tuple(nodes))
        done = self._done.get(key)
        if done is None:
            cur, money = nodes, route_money(self.c, t, nodes)
            while True:
                moved = min(self._moves(t, cur, money), default=None)
                if moved is None:
                    break
                money, cur = moved
            if len(self._done) > 200_000:
                self._done.clear()
            done = self._done[key] = cur
        return list(done)

    def _moves(self, t: int, nodes: list[int], money: float) -> Iterator[tuple[float, list[int]]]:
        """Legal single-order moves that cost less than ``money``."""
        c = self.c
        for r in sorted(c.requests_of(nodes)):
            stops = [n for n in (c.pick[r], c.deliv[r]) if n >= 0]
            rest = [n for n in nodes if n not in stops]
            for cand in self._places(rest, stops):
                if self._before_waiting(t, cand) >= money - 1e-6:
                    continue
                peak = peak_load(c, cand)
                if any(peak[d] > c.cap[t][d] + EPS for d in range(c.dims)):
                    continue
                if not self.route_ok(t, cand):
                    continue
                price = route_money(c, t, cand)
                if price < money - 1e-6:
                    yield price, cand

    def _before_waiting(self, t: int, nodes: Sequence[int]) -> float:
        """The fee, the legs at the best speed of the day and the service."""
        c = self.c
        seq = [c.start[t], *nodes, c.end[t]]
        cost, time, saved = c.cost[t], c.time[t], self.saved[t]
        total = c.open_cost[t] + c.svc_rate[t] * sum(c.s[n] for n in nodes)
        for a, b in pairwise(seq):
            total += cost[a][b] - saved * time[a][b]
        return total

    @staticmethod
    def _places(rest: list[int], stops: list[int]) -> Iterator[list[int]]:
        """``rest`` with one or two stops at every pair of places, in their order."""
        for i in range(len(rest) + 1):
            one = [*rest[:i], stops[0], *rest[i:]]
            if len(stops) == 1:
                yield one
                continue
            for j in range(i + 1, len(one) + 1):
                yield [*one[:j], stops[1], *one[j:]]


__all__ = ["Reorder"]
