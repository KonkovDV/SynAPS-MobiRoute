"""What a promised time costs: the price of every moment of the day, and of moving one.

A customer is promised a window, and the plan pays for it in kilometres,
waiting and vehicles. This module takes a finished plan and answers two
questions about its windows without planning again:

* what an order costs in every window it could be promised (:class:`PriceCurve`);
* which promise already given is worth moving, by how many minutes, and what
  the move saves (:meth:`Promises.deals`).

**One place, one interval.** Put stop :math:`u` of an order into a route after
position :math:`k` and open its window for the whole day. The schedules of
the new route are the solutions of a system of difference constraints, a
convex set, so the moments at which the service at :math:`u` can start form an
interval :math:`[A_k, B_k]` (:func:`mobiroute.vrp.insertion.start_range`, two
shortest paths). A driver's break gives one interval per place it can be
taken, traffic under a shift cap a few
(:func:`mobiroute.vrp.traffic.start_ranges`). The place costs
:math:`c_k`: the detour, the service, the fee of a vehicle that would
otherwise stay at the depot.

**One pass, all windows.** The order can be served at place :math:`k` within
the window :math:`[l, h]` iff the two intervals meet, so the cheapest
insertion into the plan costs

.. math::

    p(l, h) = \\min \\{ c_k : A_k \\le h,\\; B_k \\ge l \\}

for every window at once. The scan that prices one window prices them all.
Where a shift is paid with its waiting (``time_cost == "duty"``) a place also
costs the minutes its day grows by, which are zero on an inner interval and
rise by one per minute on either side of it
(:func:`mobiroute.vrp.insertion.shortest_days`).

**What a price means.** It is the money of a plan that exists: the route with
the order in it is part of the answer (:attr:`Spot.nodes`) and can be
verified. A search over the whole day may find a cheaper plan, so for the
company :math:`p` is an upper bound on what the order costs. For the same
reason a move is priced against the plan that will be driven otherwise, and
only after :meth:`Promises.improve` has made every move of one order that
needs nobody's consent: a discount must not buy what the plan could do for
free.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Iterable, Iterator, Sequence, Set
from dataclasses import dataclass, replace
from itertools import pairwise

from mobiroute.vrp import traffic
from mobiroute.vrp.fleet import road_money, route_money
from mobiroute.vrp.insertion import (
    EPS,
    Compiled,
    RouteState,
    apply_insertion,
    drive_delta,
    exact_feasible,
    insertions,
    placed_range,
    remainder_ok,
    rest_options,
    route_exact,
    shortest_days,
    start_range,
    tidy_reloads,
)
from mobiroute.vrp.model import Instance
from mobiroute.vrp.solution import Route, Solution

#: Least saving a move must bring; less is rounding.
PAYS = 1e-6

Window = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Spot:
    """One place for an order in the plan, and when its service can start there."""

    #: What the day pays for the order here, at the best moment.
    cost: float
    #: The moments at which the service at the opened stop can start.
    start: Window
    vehicle_type: int
    #: Index of the route in the plan, ``-1`` for a vehicle that stayed at the depot.
    route: int
    #: The route with the order in it.
    nodes: tuple[int, ...]
    #: Moments at which :attr:`cost` holds; a minute before or after them
    #: costs :attr:`rate` more (only where waiting is paid).
    calm: Window
    rate: float = 0.0

    def price(self, lo: float, hi: float) -> float | None:
        """Money of the order here if its service must start within ``[lo, hi]``."""
        lo, hi = max(lo, self.start[0]), min(hi, self.start[1])
        if lo > hi + EPS:
            return None
        return self.cost + self.rate * max(0.0, lo - self.calm[1], self.calm[0] - hi)

    def outside(self, window: Window) -> float:
        """Minutes between the window and this place: below zero earlier, above zero later."""
        if self.start[0] > window[1] + EPS:
            return self.start[0] - window[1]
        if self.start[1] < window[0] - EPS:
            return self.start[1] - window[0]
        return 0.0


@dataclass(frozen=True, slots=True)
class PriceCurve:
    """What one order costs in every window it could be promised."""

    #: Places in the plan, cheapest first.
    spots: tuple[Spot, ...]

    def price(self, lo: float, hi: float) -> tuple[float, Spot] | None:
        """The least money for a service that starts within ``[lo, hi]``, and the place."""
        best: tuple[float, Spot] | None = None
        for spot in self.spots:
            if best is not None and spot.cost >= best[0]:
                break
            money = spot.price(lo, hi)
            if money is not None and (best is None or money < best[0]):
                best = money, spot
        return best

    def nearest(self, window: Window) -> tuple[float, Spot] | None:
        """Minutes to the closest moment the order can be served, and the place.

        The cheapest place among the equally close ones; ``None`` if no
        vehicle can serve the order at any moment.
        """
        best: tuple[float, Spot] | None = None
        for spot in self.spots:
            away = spot.outside(window)
            if best is None or abs(away) < abs(best[0]) - EPS:
                best = away, spot
        return best


@dataclass(frozen=True, slots=True)
class Ask:
    """One request to one customer: another window instead of the promised one."""

    order: int
    #: The stop whose window moves.
    node: int
    now: Window
    window: Window

    @property
    def minutes(self) -> float:
        """How far the new window lies from today's; zero if they touch."""
        return max(0.0, self.window[0] - self.now[1], self.now[0] - self.window[1])

    @property
    def later(self) -> bool:
        return self.window[0] + self.window[1] > self.now[0] + self.now[1]


@dataclass(frozen=True, slots=True)
class Deal:
    """Asks that pay together: if every customer agrees, ``plan`` is driven instead."""

    asks: tuple[Ask, ...]
    #: What the day gets cheaper by. Discounts that add up to more lose money.
    #: An order the plan leaves out counts with its penalty.
    worth: float
    plan: Solution
    #: Orders the plan leaves out today and serves after the deal.
    rescued: tuple[int, ...] = ()


@dataclass(slots=True)
class Slot:
    """A route an order may join; ``extra`` is money its plan does not show yet."""

    route: int
    state: RouteState
    extra: float = 0.0


def _work(c: Compiled, t: int, nodes: Sequence[int]) -> float:
    """Driving and service minutes of the route."""
    seq = [c.start[t], *nodes, c.end[t]]
    return sum(c.time[t][a][b] for a, b in pairwise(seq)) + sum(c.s[n] for n in nodes)


def paid_waiting(c: Compiled, t: int, nodes: Sequence[int]) -> float:
    """What the route pays for waiting (only where the whole shift is paid).

    Taken from the windows of ``c``, which a search may have changed since
    the instance was read.
    """
    if c.inst.time_cost != "duty" or not nodes:
        return 0.0
    days = [
        shortest_days(c, t, nodes, 0, rests)[0]
        for rests in rest_options(c, t, nodes)
        if exact_feasible(c, t, nodes, rests)
    ]
    return c.svc_rate[t] * (min(days) - _work(c, t, nodes)) if days else 0.0


def slots_of(c: Compiled, k: int, t: int, nodes: Sequence[int], taken: Set[int]) -> list[Slot]:
    """Route ``k`` as it is, and with one empty trip more wherever it may start one.

    ``taken`` are the reload stops that other trips use.
    """
    waiting = paid_waiting(c, t, nodes)
    slots = [Slot(k, RouteState(c, t, nodes), -waiting)]
    reloads = [x for x, n in enumerate(nodes) if c.reload_of[n] >= 0]
    if not nodes or len(reloads) >= c.max_reloads[t]:
        return slots
    stop = next((n for n in c.reload_nodes[t] if n not in taken), None)
    if stop is None:
        return slots
    money = road_money(c, t, nodes)
    for x in (0, *reloads, len(nodes)):
        longer = [*nodes[:x], stop, *nodes[x:]]
        if route_exact(c, t, longer):
            extra = road_money(c, t, longer) - money - waiting
            slots.append(Slot(k, RouteState(c, t, longer), extra))
    return slots


#: ``(start, calm, rate, paid waiting)``: an interval of moments at which a
#: stop can be served, the part of it that costs no waiting beyond the last
#: item, and what a minute outside that part costs.
Moments = tuple[Window, Window, float, float]


def moments(c: Compiled, st: RouteState, r: int, u: int, i: int, j: int) -> Iterable[Moments]:
    """Every interval of moments for stop ``u`` once order ``r`` is inserted at ``(i, j)``."""
    t = st.t
    if c.speed[t] is None:
        # Without the route's own rules the interval is exact, with them an outer bound.
        start = placed_range(c, st, r, u, i, j)
        if start is None:
            return ()
        if c.inst.time_cost != "duty" and not (
            c.has_ride and (st.has_ride or c.max_ride[r] < math.inf)
        ):
            limit = c.brk_drive[t] - c.prior_drive[t]
            if limit == math.inf or st.drive + drive_delta(c, st, r, i, j) <= limit + EPS:
                return ((start, start, 0.0, 0.0),)
    nodes = apply_insertion(c, st.nodes, r, i, j)
    return starts(c, t, nodes, nodes.index(u))


def starts(c: Compiled, t: int, nodes: Sequence[int], k: int) -> Iterator[Moments]:
    """Every interval of moments of ``nodes[k]``, for any rule of the route."""
    if c.speed[t] is not None:
        for start in traffic.start_ranges(c, t, nodes, k):
            yield start, start, 0.0, 0.0
        return
    duty = c.inst.time_cost == "duty"
    seen: set[Window] = set()
    for rests in rest_options(c, t, nodes):
        found = start_range(c, t, nodes, k, rests)
        if found is None:
            continue
        if not duty:
            if found not in seen:
                seen.add(found)
                yield found, found, 0.0, 0.0
            continue
        day, lo, hi = shortest_days(c, t, nodes, k, rests)
        rate = c.svc_rate[t]
        yield found, (lo, hi), rate, rate * (day - _work(c, t, nodes))


class Promises:
    """A plan and the prices of its promises.

    ``hours`` are the moments a customer may be asked for: by default from
    the earliest opening to the latest closing among the windows of the day,
    so that nobody is asked for a time no customer of the day keeps.
    """

    def __init__(self, c: Compiled, plan: Solution, *, hours: Window | None = None) -> None:
        refuse_unpriced(c)
        self.c = c
        self.routes = [route.copy() for route in plan.routes if route.nodes]
        served = {r for route in self.routes for r in c.requests_of(route.nodes)}
        self.left = set(range(c.inst.n_requests)) - served
        self.hours = day_hours(c) if hours is None else hours
        self._slots: dict[int, list[Slot]] = {}

    @property
    def plan(self) -> Solution:
        return Solution([route.copy() for route in self.routes], set(self.left))

    @property
    def money(self) -> float:
        """The search objective of the plan: routes and orders left out."""
        c = self.c
        return sum(route_money(c, r.vehicle_type, r.nodes) for r in self.routes) + sum(
            c.penalty[r] for r in self.left
        )

    # -- places -------------------------------------------------------------

    def without(self, r: int) -> tuple[list[Slot], float] | None:
        """The routes order ``r`` may join, and the money the day pays for it now.

        ``None`` if its route cannot be driven without it (road times where
        a detour is faster than the direct leg).
        """
        c = self.c
        mine = {c.pick[r], c.deliv[r]}
        slots: list[Slot] = []
        taken = {n for route in self.routes for n in route.nodes if c.reload_of[n] >= 0}
        used = [0] * c.n_types
        now = c.penalty[r]
        for k, route in enumerate(self.routes):
            t, nodes = route.vehicle_type, route.nodes
            if r not in self.left and not mine.isdisjoint(nodes):
                kept = tidy_reloads(c, [n for n in nodes if n not in mine])
                now = route_money(c, t, nodes)
                if not kept:
                    continue
                if not remainder_ok(c, t, nodes, kept):
                    return None
                now -= route_money(c, t, kept)
                slots += slots_of(c, k, t, kept, taken)
            else:
                if k not in self._slots:
                    self._slots[k] = slots_of(c, k, t, nodes, taken)
                slots += self._slots[k]
            used[t] += 1
        for t in range(c.n_types):
            if used[t] < c.count[t]:
                slots.append(Slot(-1, RouteState(c, t, [])))
        return slots, now

    def paid(self, r: int) -> float | None:
        """What the plan pays for order ``r`` now; ``None`` if its route needs it to be legal."""
        day = self.without(r)
        return None if day is None else day[1]

    def _spots(
        self, r: int, u: int, slots: Sequence[Slot], window: Window, below: float
    ) -> list[Spot]:
        """Places for ``r`` that cost less than ``below`` when ``u`` may start within ``window``."""
        free = copy.copy(self.c)
        free.e, free.l = list(free.e), list(free.l)
        free.e[u], free.l[u] = window
        spots: list[Spot] = []
        for slot in slots:
            t = slot.state.t
            for delta, i, j in insertions(free, slot.state, r):
                cost = delta + slot.extra
                if cost >= below:
                    break
                nodes = tuple(apply_insertion(free, slot.state.nodes, r, i, j))
                if free.has_reload and tidy_reloads(free, nodes) != list(nodes):
                    continue  # the trip opened for the order stayed empty
                for start, calm, rate, waiting in moments(free, slot.state, r, u, i, j):
                    if cost + waiting < below:
                        spots.append(Spot(cost + waiting, start, t, slot.route, nodes, calm, rate))
        spots.sort(key=lambda s: (s.cost, s.start, s.route, s.nodes))
        return spots

    def _stop(self, r: int) -> int:
        """The stop a window is promised for: the delivery, or the pickup of a collection."""
        return self.c.deliv[r] if self.c.deliv[r] >= 0 else self.c.pick[r]

    # -- the price of a promise ----------------------------------------------

    def curve(self, r: int, u: int | None = None) -> PriceCurve:
        """What order ``r`` costs by the moment stop ``u`` (its delivery) is served.

        The rest of the plan stays as it is; if the plan serves ``r`` already,
        it is priced as if it had not been placed yet.
        """
        day = self.without(r)
        if day is None:
            return PriceCurve(())
        node = self._stop(r) if u is None else u
        return PriceCurve(tuple(self._spots(r, node, day[0], self.hours, math.inf)))

    # -- moves that ask nobody ------------------------------------------------

    def improve(self) -> float:
        """Make every move of one order that pays within its promises; the money saved."""
        c = self.c
        before = self.money
        moved = True
        while moved:
            moved = False
            for r in range(c.inst.n_requests):
                day = self.without(r)
                if day is None:
                    continue
                u = self._stop(r)
                spots = self._spots(r, u, day[0], (c.e[u], c.l[u]), day[1] - PAYS)
                if spots:
                    self._move(r, spots[0])
                    moved = True
        return before - self.money

    def _move(self, r: int, spot: Spot) -> None:
        mine = {self.c.pick[r], self.c.deliv[r]}
        for k, route in enumerate(self.routes):
            if k == spot.route:
                route.nodes = list(spot.nodes)
            elif not mine.isdisjoint(route.nodes):
                route.nodes = tidy_reloads(self.c, [n for n in route.nodes if n not in mine])
        if spot.route < 0:
            self.routes.append(Route(spot.vehicle_type, list(spot.nodes)))
        self.routes = [route for route in self.routes if route.nodes]
        self.left.discard(r)
        self._slots.clear()

    # -- what to ask -----------------------------------------------------------

    def deals(self, *, width: float = 60.0, grid: float = 5.0, least: float = 1.0) -> list[Deal]:
        """Changes of one promised window that make the day cheaper, dearest first.

        For every stop and either direction the shortest change comes first
        and a longer one only if it is worth more. The new window is
        ``width`` minutes wide and starts and ends on a multiple of ``grid``
        (:func:`ask_window`); ``least`` is the smallest worth to report.
        """
        c = self.c
        found: list[tuple[float, Ask, Spot]] = []
        for r in range(c.inst.n_requests):
            day = self.without(r)
            if day is None:
                continue
            slots, now = day
            for u in (c.pick[r], c.deliv[r]):
                if u >= 0:
                    window = (c.e[u], c.l[u])
                    spots = self._spots(r, u, slots, self.hours, now - least)
                    for later in (False, True):
                        best = least
                        for spot in _side(spots, window, later):
                            new = ask_window(spot.start, later, width, grid, self.hours)
                            money = spot.price(*new)
                            if money is not None and now - money > best:
                                best = now - money
                                found.append((best, Ask(r, u, window, new), spot))
        found.sort(key=lambda f: (-f[0], f[1].minutes, f[1].order, f[1].node))
        return [
            Deal(
                (ask,), worth, self.moved(ask.order, spot), (ask.order,) * (ask.order in self.left)
            )
            for worth, ask, spot in found
        ]

    def moved(self, r: int, spot: Spot) -> Solution:
        """The plan with order ``r`` moved to ``spot``."""
        twin = copy.copy(self)
        twin.routes, twin.left, twin._slots = [q.copy() for q in self.routes], set(self.left), {}
        twin._move(r, spot)
        return twin.plan


def refuse_unpriced(c: Compiled) -> None:
    """Paid waiting in traffic has no closed form here: say so instead of guessing."""
    if c.inst.time_cost == "duty" and c.inst.has_traffic:
        raise ValueError("PROMISE_DUTY_IN_TRAFFIC_UNSUPPORTED")


def agreed(inst: Instance, asks: Iterable[Ask]) -> Instance:
    """The day once these customers have said yes."""
    nodes = list(inst.nodes)
    for a in asks:
        nodes[a.node] = replace(nodes[a.node], earliest=a.window[0], latest=a.window[1])
    return replace(inst, nodes=tuple(nodes))


def day_hours(c: Compiled) -> Window:
    """From the earliest opening to the latest closing among the windows of the day."""
    stops = [n for r in range(c.inst.n_requests) for n in (c.pick[r], c.deliv[r]) if n >= 0]
    return min((c.e[n] for n in stops), default=0.0), max((c.l[n] for n in stops), default=0.0)


def _side(spots: Iterable[Spot], now: Window, later: bool) -> list[Spot]:
    """Places before or after today's window, the closest first."""
    side = [spot for spot in spots if (spot.outside(now) > 0.0 if later else spot.outside(now) < 0)]
    return sorted(side, key=lambda spot: abs(spot.outside(now)))


def ask_window(start: Window, later: bool, width: float, grid: float, hours: Window) -> Window:
    """The window to ask for: the closest one to today's that holds a possible moment.

    It starts and ends on the grid and is ``width`` minutes wide, however
    short the possible moments are: the customer needs a promise a driver can
    keep. Within ``hours`` it may have to start earlier.
    """
    first, last = start
    if later:
        lo = math.ceil(first / grid - EPS) * grid
        if lo > last + EPS:  # no mark of the grid fits: the one before
            lo -= grid
        lo = max(min(lo, hours[1] - width), hours[0])
        return lo, min(lo + width, hours[1])
    hi = math.floor(last / grid + EPS) * grid
    if hi < first - EPS:
        hi += grid
    hi = min(max(hi, hours[0] + width), hours[1])
    return max(hi - width, hours[0]), hi
