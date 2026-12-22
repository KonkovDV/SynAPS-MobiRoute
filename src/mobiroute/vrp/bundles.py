"""Which promises to move together: sets of asks that pay only as a set.

On a day that is planned well, moving one promise rarely saves anything. The
money sits in sets: a hired truck is not needed if three of its customers
each take another hour, and none of the three is worth a call on its own.

**Exploring.** Destroy and repair, as in the engine, with one more choice for
every order put back: keep the promise, or serve a stop outside its window
and pay for it what an ask takes from a deal
(:meth:`mobiroute.vrp.consent.Consent.takes`): the discount, the risk of a
refusal, the call. The place of an order in a route gives the exact moments
its service can start (:mod:`mobiroute.vrp.promise`), so the change asked for
is the shortest one that makes the place possible, and the window agreed on
binds every later step. All other rules stay hard: capacity, skills, ride
limits, shifts, breaks, second trips, traffic.

What an ask takes depends on the stake, the money the deal keeps. The search
runs in stages with a growing stake: while asks are cheap it empties whole
routes, and as they grow dearer the asks a deal can do without are taken
back. In every stage a few searches start from the same plan and take
different turns; the kernel runs them side by side.

**Composing.** The routes of every plan accepted are kept with their asks.
After each stage the set-partitioning model of :mod:`mobiroute.vrp.setpart`
picks the best plan made of them at the current stake, and the next stage
starts there. The same model over the routes without asks gives the best plan
that asks nobody; deals are measured against that one, since a discount must
not buy what the plan could do for free.

**Deals.** The plan composed at every stake is compared with that one route by
route. Routes that share an order, before or after, belong together; the
connected groups are changes that can be made one without the other. A group
with asks is a deal: its worth is the money of its routes before less their
money after. A group that lacks a vehicle is joined with the change that sets
one free, so every deal can be made on its own. A large deal is best at a high
stake and a small one at a low stake, so the deals of all plans are put
together: a small exact model picks those that do not touch each other's
orders and are expected to save most.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Iterable, Sequence, Set
from dataclasses import dataclass

from mobiroute.vrp.consent import Consent, Offer
from mobiroute.vrp.fleet import road_money
from mobiroute.vrp.insertion import (
    EPS,
    Compiled,
    RouteState,
    SplitMix64,
    apply_insertion,
    insertions,
    placed_range,
    remainder_ok,
    tidy_reloads,
)
from mobiroute.vrp.native import build_kernel
from mobiroute.vrp.promise import (
    PAYS,
    Ask,
    Deal,
    Slot,
    Spot,
    Window,
    ask_window,
    day_hours,
    moments,
    paid_waiting,
    refuse_unpriced,
    slots_of,
)
from mobiroute.vrp.setpart import RoutePool, solve_set_partitioning
from mobiroute.vrp.solution import Route, Solution

#: Stages of a search, and the stake of the first and the last one as shares
#: of the money of the day.
STAGES = 6
TIMID, BOLD = 0.0005, 0.03
#: First and last temperature of a stage, in the same shares.
HOT, COLD = 0.004, 0.0002
#: Most orders one round takes out of a single route.
STRETCH = 12
#: Searches side by side in every stage.
CHAINS = 4
#: Deterministic time for one composition, about a second per unit.
EFFORT = 0.3
#: Rounds of every search by default: with the kernel, and without it.
ROUNDS, FEW_ROUNDS = 24_000, 1_200


@dataclass(frozen=True, slots=True)
class Found:
    """What a search came back with."""

    #: The best plan that asks nobody.
    plan: Solution
    #: What it saves against the plan the search started from.
    free: float
    #: Changes of ``plan`` that need consent, best expected gain first. Any of
    #: them can be made without the others.
    deals: tuple[Deal, ...]


@dataclass(frozen=True, slots=True)
class _Column:
    """A route some plan of the search had, with the asks it needs."""

    t: int
    nodes: tuple[int, ...]
    asks: tuple[Ask, ...]
    money: float
    #: Its orders, sorted, and the minutes of its asks: every composition needs them.
    orders: tuple[int, ...]
    minutes: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Terms:
    """What the kernel needs to know beside the day itself."""

    penalty: list[float]
    never: list[bool]
    near: list[list[int]]
    reload_nodes: Sequence[Sequence[int]]
    max_reloads: list[int]
    hours: Window
    width: float
    grid: float
    per_ask: float
    per_hour: float
    call: float
    stake: float


class _Road:
    """One route of a plan under search; never changed, only replaced."""

    __slots__ = ("asks", "memo", "money", "nodes", "slots", "t", "takes")

    def __init__(
        self, c: Compiled, t: int, nodes: Sequence[int], asks: tuple[Ask, ...], takes: float
    ) -> None:
        self.t = t
        self.nodes = tuple(nodes)
        self.asks = asks
        #: What its asks take from a deal.
        self.takes = takes
        self.money = road_money(c, t, nodes) + paid_waiting(c, t, nodes) if nodes else 0.0
        #: Built when an order is first tried here.
        self.slots: list[Slot] | None = None
        self.memo: dict[int, _Place | None] = {}


@dataclass(slots=True)
class _Plan:
    roads: list[_Road]
    left: list[int]
    #: Routes and penalties.
    money: float
    #: The same with what the asks take.
    value: float


@dataclass(frozen=True, slots=True)
class _Place:
    total: float
    nodes: tuple[int, ...]
    ask: Ask | None


class BundleSearch:
    """Looks for sets of promises worth moving (see module docstring).

    ``never`` are orders whose customers must not be asked: they have
    answered already, or their window is a contract. The same arguments give
    the same deals.
    """

    def __init__(
        self,
        c: Compiled,
        plan: Solution,
        *,
        consent: Consent | None = None,
        hours: Window | None = None,
        never: Set[int] = frozenset(),
        width: float = 60.0,
        grid: float = 5.0,
        seed: int = 0,
    ) -> None:
        refuse_unpriced(c)
        self.base = c
        # Windows agreed on during the search are written here, not into ``c``.
        self.c = copy.copy(c)
        self.c.e, self.c.l = list(c.e), list(c.l)
        self.consent = Consent() if consent is None else consent
        self.hours = day_hours(c) if hours is None else hours
        self.never = never
        self.width, self.grid = width, grid
        self.seed = seed
        self.stake = 0.0
        self.near = _neighbours(c)
        # The kernel has neither traffic nor paid waiting here.
        self.kernel = None if c.has_traffic or c.inst.time_cost == "duty" else build_kernel(c)
        self.pool: dict[tuple[int, tuple[int, ...], tuple[Window, ...]], _Column] = {}
        self.known: list[tuple[list[_Column], set[int], float]] = []
        self._memo: dict[tuple[float, float], float] = {}
        today = [(r.vehicle_type, tuple(r.nodes)) for r in plan.routes if r.nodes]
        served = {q for _, nodes in today for q in c.requests_of(nodes)}
        left = sorted(set(range(c.inst.n_requests)) - served)
        self.today = self._sum([self._road(t, nodes, ()) for t, nodes in today], left)

    def run(self, rounds: int | None = None) -> Found:
        """The deals of the best plan found.

        Each of the ``CHAINS`` searches makes this many rounds of destroy and
        repair, shared among the stages. More rounds find dearer deals.
        """
        if rounds is None:
            rounds = FEW_ROUNDS if self.kernel is None else ROUNDS
        scale = sum(r.money for r in self.today.roads)
        if not scale:
            return self._found(self.today, [])
        stakes = [scale * TIMID * (BOLD / TIMID) ** (k / (STAGES - 1)) for k in range(STAGES)]
        plan = self.today
        self._know(self._columns(self.today.roads))
        for k, stake in enumerate(stakes):
            self.stake = stake
            now = self._plan(self._columns(plan.roads), plan.left)
            share = rounds * (k + 1) // STAGES - rounds * k // STAGES
            first = (self.seed * STAGES + k) * CHAINS
            self._explore(now, share, scale, range(first, first + CHAINS))
            plan = self._compose()
        base = self._compose(asking=False)
        parts: list[tuple[_Plan, list[_Group]]] = []
        for stake in stakes:
            self.stake = stake
            plan = self._compose()
            parts += [(plan, part) for part in self._parts(base, plan)]
        return self._found(base, parts)

    # -- plans ----------------------------------------------------------------

    def _road(self, t: int, nodes: Sequence[int], asks: tuple[Ask, ...]) -> _Road:
        takes = _add(0.0, (self._takes(a.minutes) for a in asks))
        return _Road(self.c, t, nodes, asks, takes)

    def _plan(self, columns: Iterable[_Column], left: Iterable[int]) -> _Plan:
        """These routes as a plan under search, priced at the current stake."""
        columns = list(columns)
        self._use(columns)
        roads = [self._road(x.t, x.nodes, x.asks) for x in columns]
        self._columns(roads)
        return self._sum(roads, left)

    def _columns(self, roads: Iterable[_Road]) -> list[_Column]:
        """These routes in the pool; the ones it has not seen join it."""
        return [self._keep(road.t, road.nodes, road.asks, road.money) for road in roads]

    def _keep(self, t: int, nodes: tuple[int, ...], asks: tuple[Ask, ...], money: float) -> _Column:
        key = (t, nodes, tuple(a.window for a in asks))
        column = self.pool.get(key)
        if column is None:
            orders = tuple(sorted(self.base.requests_of(nodes)))
            column = _Column(t, nodes, asks, money, orders, tuple(a.minutes for a in asks))
            self.pool[key] = column
        return column

    def _know(self, columns: list[_Column]) -> None:
        """Remember a whole plan: composing starts from the best one known."""
        served = {r for x in columns for r in x.orders}
        left = set(range(self.base.inst.n_requests)) - served
        money = sum(x.money for x in columns) + sum(self.base.penalty[r] for r in sorted(left))
        self.known.append((columns, left, money))

    def _sum(self, roads: list[_Road], left: Iterable[int]) -> _Plan:
        left = sorted(left)
        money = _add(_add(0.0, (r.money for r in roads)), (self.base.penalty[r] for r in left))
        return _Plan(roads, left, money, _add(money, (r.takes for r in roads)))

    def _use(self, roads: Iterable[_Road | _Column]) -> None:
        """Write the windows these routes agreed on into the working copy."""
        self.c.e[:], self.c.l[:] = self.base.e, self.base.l
        for road in roads:
            for a in road.asks:
                self.c.e[a.node], self.c.l[a.node] = a.window

    def _takes(self, minutes: float) -> float:
        key = (minutes, self.stake)
        takes = self._memo.get(key)
        if takes is None:
            takes = self._memo[key] = self.consent.takes(minutes, self.stake)
        return takes

    # -- exploring --------------------------------------------------------------

    def _explore(self, now: _Plan, rounds: int, scale: float, seeds: Sequence[int]) -> None:
        """Destroy and repair with annealing, once per seed.

        The routes of every plan accepted go to the pool. The kernel returns
        the same routes in the same order.
        """
        heat = scale * HOT
        cooling = (COLD / HOT) ** (1.0 / max(1, rounds - 1))
        if self.kernel is not None:
            roads = [(r.t, r.nodes, r.asks) for r in now.roads]
            found = self.kernel.explore(
                roads, now.left, self._terms(), rounds, heat, cooling, list(seeds)
            )
            for rows, best in found:
                columns = [
                    self._keep(t, tuple(nodes), tuple(Ask(*a) for a in asks), money)
                    for t, nodes, asks, money in rows
                ]
                self._know([columns[k] for k in best])
            return
        for seed in seeds:
            self._search(now, rounds, heat, cooling, SplitMix64(seed))

    def _terms(self) -> Terms:
        c, consent = self.base, self.consent
        return Terms(
            penalty=c.penalty,
            never=[r in self.never for r in range(c.inst.n_requests)],
            near=self.near,
            reload_nodes=c.reload_nodes,
            max_reloads=c.max_reloads,
            hours=self.hours,
            width=self.width,
            grid=self.grid,
            per_ask=consent.per_ask,
            per_hour=consent.per_hour,
            call=consent.call,
            stake=self.stake,
        )

    def _search(
        self, now: _Plan, rounds: int, heat: float, cooling: float, rng: SplitMix64
    ) -> None:
        self._use(now.roads)
        self.empty = [self._road(t, (), ()) for t in range(self.base.n_types)]
        best = now
        for _ in range(rounds):
            new = self._round(now, rng)
            worse = new.value - now.value
            if worse <= 0.0 or rng.uniform() < math.exp(-worse / heat):
                now = new
                self._columns(now.roads)
                if now.value < best.value:
                    best = now
            heat *= cooling
        self._know(self._columns(best.roads))

    def _round(self, now: _Plan, rng: SplitMix64) -> _Plan:
        c = self.c
        self._use(now.roads)
        gone = self._choose(now, rng)
        roads: list[_Road] = []
        for road in now.roads:
            if gone.isdisjoint(c.requests_of(road.nodes)):
                roads.append(road)
                continue
            kept = tidy_reloads(c, [n for n in road.nodes if c.node_req[n] not in gone])
            if kept and remainder_ok(c, road.t, road.nodes, kept):
                asks = tuple(a for a in road.asks if a.order not in gone)
                roads.append(self._road(road.t, kept, asks))
            else:
                gone |= c.requests_of(kept)
        self._use(roads)
        return self._repair(roads, sorted({*gone, *now.left}), rng)

    def _choose(self, now: _Plan, rng: SplitMix64) -> set[int]:
        """Orders to take out: a route, one ask or any order, and some close to them."""
        n = self.base.inst.n_requests
        kind = rng.uniform()
        asked = [a.order for road in now.roads for a in road.asks]
        if kind < 0.45 and now.roads:
            nodes = now.roads[_pick(rng, len(now.roads))].nodes
            orders = list(dict.fromkeys(q for x in nodes if (q := self.base.node_req[x]) >= 0))
            if len(orders) > STRETCH:
                first = _pick(rng, len(orders))
                orders = orders[first : first + STRETCH]
            chosen = orders
        elif kind < 0.6 and asked:
            chosen = [asked[_pick(rng, len(asked))]]  # is this ask still needed?
        else:
            chosen = [_pick(rng, n)]
        gone = set(chosen)
        room = min(n, len(gone) + 1 + _pick(rng, 6))
        while len(gone) < room:
            close = self.near[chosen[_pick(rng, len(chosen))]]
            free = [r for r in close if r not in gone]
            if not free:
                break
            u = rng.uniform()
            chosen.append(free[int(len(free) * (u * u * (u * u)))])
            gone.add(chosen[-1])
        return gone

    def _repair(self, roads: list[_Road], pending: list[int], rng: SplitMix64) -> _Plan:
        """Regret-2 insertion; an order may keep its promise or move it at a price."""
        c = self.c
        noise = 0.0 if rng.uniform() < 0.5 else 0.25
        used = [0] * c.n_types
        for road in roads:
            used[road.t] += 1
        columns = roads + [road for road in self.empty if used[road.t] < c.count[road.t]]
        table = {r: [self._best(r, road) for road in columns] for r in pending}
        while table:
            pick: tuple[float, float, int, int] | None = None
            for r, row in table.items():
                first = second = c.refuse[r]
                at = -1
                for x, p in enumerate(row):
                    if p is None or p.total >= c.penalty[r]:
                        continue
                    total = p.total
                    if noise:
                        total *= 1.0 + noise * (rng.uniform() - 0.5)
                    if at < 0 or total < first:
                        first, second, at = total, first, x
                    elif total < second:
                        second = total
                if at >= 0 and (pick is None or (first - second, first, r) < pick[:3]):
                    pick = first - second, first, r, at
            if pick is None:
                break
            r, x = pick[2], pick[3]
            place = table.pop(r)[x]
            assert place is not None
            old = columns[x]
            asks = old.asks
            if place.ask is not None:
                asks = (*asks, place.ask)
                c.e[place.ask.node], c.l[place.ask.node] = place.ask.window
            new = columns[x] = self._road(old.t, place.nodes, asks)
            for q, row in table.items():
                row[x] = self._best(q, new)
            if not old.nodes:
                used[old.t] += 1
                if used[old.t] < c.count[old.t]:
                    columns.append(old)
                    for q, row in table.items():
                        row.append(self._best(q, old))
        return self._sum([road for road in columns if road.nodes], table)

    def _best(self, r: int, road: _Road) -> _Place | None:
        """The cheapest place for ``r`` in this route, with the promise kept or moved."""
        if r not in road.memo:
            road.memo[r] = self._place(r, road) if road.t in self.c.allowed[r] else None
        return road.memo[r]

    def _place(self, r: int, road: _Road) -> _Place | None:
        c, t = self.c, road.t
        if road.slots is None:
            road.slots = slots_of(c, 0, t, road.nodes, set(road.nodes))
        total = math.inf
        best: tuple[RouteState, int, int, Ask | None] | None = None
        for u in (c.pick[r], c.deliv[r]):
            if u < 0:
                continue
            now = (c.e[u], c.l[u])
            if r not in self.never:
                c.e[u], c.l[u] = min(now[0], self.hours[0]), max(now[1], self.hours[1])
            for slot in road.slots:
                for delta, i, j in insertions(c, slot.state, r):
                    cost = delta + slot.extra
                    if cost >= total:
                        break
                    if not self._hopeful(slot.state, r, u, i, j, now, total - cost):
                        continue
                    if c.has_reload:
                        nodes = apply_insertion(c, slot.state.nodes, r, i, j)
                        if tidy_reloads(c, nodes) != nodes:
                            continue
                    for start, calm, rate, waiting in moments(c, slot.state, r, u, i, j):
                        spot = Spot(cost + waiting, start, t, 0, (), calm, rate)
                        away = spot.outside(now)
                        window, ask, takes = now, None, 0.0
                        if away != 0.0:
                            window = ask_window(
                                start, away > 0.0, self.width, self.grid, self.hours
                            )
                            ask = Ask(r, u, now, window)
                            takes = self._takes(ask.minutes)
                        money = spot.price(*window)
                        if money is not None and money + takes < total:
                            total = money + takes
                            best = slot.state, i, j, ask
            c.e[u], c.l[u] = now
        if best is None:
            return None
        state, i, j, ask = best
        return _Place(total, tuple(apply_insertion(c, state.nodes, r, i, j)), ask)

    def _hopeful(
        self, st: RouteState, r: int, u: int, i: int, j: int, now: Window, room: float
    ) -> bool:
        """Whether the ask this place needs may take less than ``room``.

        The moments known here may be more than the route allows, so the
        change is the least any part of them can ask for.
        """
        if self.c.speed[st.t] is not None:
            return True
        start = placed_range(self.c, st, r, u, i, j)
        if start is None:
            return False
        if start[0] > now[1] + EPS:
            away = min(start[0] - self.grid, self.hours[1] - self.width) - now[1]
        elif start[1] < now[0] - EPS:
            away = now[0] - max(start[1] + self.grid, self.hours[0] + self.width)
        else:
            return True
        return self._takes(max(0.0, away - EPS)) < room

    # -- composing --------------------------------------------------------------

    def _compose(self, *, asking: bool = True) -> _Plan:
        """The best plan made of the routes seen, at the current stake."""
        pool = RoutePool(self.base)
        seen: dict[tuple[int, tuple[int, ...]], _Column] = {}
        for x in self.pool.values():
            key = (x.t, x.orders)
            if (asking or not x.asks) and pool.put(key, x.nodes, x.money + self._taken(x)):
                seen[key] = x
        columns, left, _ = min(
            (p for p in self.known if asking or not any(x.asks for x in p[0])),
            key=lambda p: p[2] + sum(self._taken(x) for x in p[0]),
        )
        start = Solution([Route(x.t, list(x.nodes)) for x in columns], set(left))
        found = solve_set_partitioning(pool, start, time_limit=EFFORT, narrow=True).solution
        if found is not None:
            orders_of = self.base.requests_of
            columns = [
                seen[r.vehicle_type, tuple(sorted(orders_of(r.nodes)))] for r in found.routes
            ]
            left = found.unassigned
            self._know(columns)
        return self._plan(columns, left)

    def _taken(self, x: _Column) -> float:
        """What the asks of a route take from a deal."""
        return _add(0.0, map(self._takes, x.minutes))

    # -- deals ------------------------------------------------------------------

    def _offer(self, part: Sequence[_Group]) -> Offer:
        worth = sum(g.worth for g in part)
        return self.consent.offer(worth, [a.minutes for g in part for a in g.asks])

    def _parts(self, base: _Plan, plan: _Plan) -> list[list[_Group]]:
        """The changes that need asking, joined until each fits the fleet on its own."""
        room = self._room(base)
        groups = _groups(self.base, base, plan)
        quiet = [g for g in groups if not g.asks]
        parts = [[g] for g in groups if g.asks]
        k = 0
        while k < len(parts):
            short = _short(room, parts[k])
            if short is None:
                k += 1
                continue
            helper = max(
                (g for g in quiet if g not in parts[k] and g.needs[short] < 0),
                key=lambda g: (g.worth, -g.old[0]),
                default=None,
            )
            if helper is not None:
                parts[k].append(helper)
                continue
            other = next(
                (x for x, q in enumerate(parts) if x != k and sum(g.needs[short] for g in q) < 0),
                None,
            )
            if other is None:  # only all of it together is known to fit
                return [groups]
            joined = [*parts[k], *(g for g in parts[other] if g not in parts[k])]
            parts = [q for x, q in enumerate(parts) if x not in (k, other)] + [joined]
            k = 0
        for g in quiet:  # what pays once a deal has set a vehicle free
            if g.worth > PAYS and not any(g in part for part in parts):
                part = next((q for q in parts if _short(room, [*q, g]) is None), None)
                if part is not None:
                    part.append(g)
        return parts

    def _room(self, base: _Plan) -> list[int]:
        """Vehicles of every type, then reload stops of every type, that the plan leaves unused."""
        c = self.base
        room = [*c.count, *(len(stops) for stops in c.reload_nodes)]
        for road in base.roads:
            room = [v - w for v, w in zip(room, _needs(c, road), strict=True)]
        return room

    def _found(self, base: _Plan, parts: Sequence[tuple[_Plan, list[_Group]]]) -> Found:
        """The plan that asks nobody and the deals worth calling about, best first."""
        offers = [(self._offer(part).expected, plan, part) for plan, part in parts]
        offers = [offer for offer in offers if offer[0] > 0.0]
        found: list[tuple[float, Deal]] = []
        for k in _together([(gain, part) for gain, _, part in offers], self._room(base)):
            gain, plan, part = offers[k]
            asks = sorted((a for g in part for a in g.asks), key=lambda a: (a.order, a.node))
            new = self._with(base, plan, part)
            rescued = tuple(sorted({*base.left} - new.unassigned))
            deal = Deal(tuple(asks), sum(g.worth for g in part), new, rescued)
            found.append((-gain, deal))
        found.sort(key=lambda f: (f[0], f[1].asks[0].order))
        return Found(
            self._with(base, base, []),
            self.today.money - base.money,
            tuple(deal for _, deal in found),
        )

    def _with(self, base: _Plan, best: _Plan, groups: Sequence[_Group]) -> Solution:
        """The base plan with these groups of changes made."""
        out = {x for g in groups for x in g.old}
        roads = [r for x, r in enumerate(base.roads) if x not in out]
        roads += [best.roads[y] for g in groups for y in g.new]
        orders = {r for g in groups for r in g.orders}
        left = ({*base.left} - orders) | ({*best.left} & orders)
        # The reload stops of a type are alike; hand them out once each.
        spare = [list(reversed(stops)) for stops in self.base.reload_nodes]
        reload_of = self.base.reload_of
        routes = [
            Route(r.t, [spare[r.t].pop() if reload_of[n] >= 0 else n for n in r.nodes])
            for r in roads
        ]
        return Solution(routes, left)


@dataclass(slots=True)
class _Group:
    """Routes of the two plans that share orders: a change that stands on its own."""

    old: list[int]
    new: list[int]
    orders: set[int]
    asks: list[Ask]
    worth: float
    #: Vehicles of every type, then reload stops of every type, used on top of today.
    needs: list[int]


def _groups(c: Compiled, before: _Plan, after: _Plan) -> list[_Group]:
    """Connected groups of routes that differ between the plans."""
    owner = {r: x for x, road in enumerate(after.roads) for r in c.requests_of(road.nodes)}
    members: list[tuple[set[int], set[int], set[int]]] = []
    for x, road in enumerate(before.roads):
        orders = c.requests_of(road.nodes)
        members.append(({x}, {owner[r] for r in orders if r in owner}, orders))
    members += [(set(), {owner[r]} if r in owner else set(), {r}) for r in before.left]
    merged: list[tuple[set[int], set[int], set[int]]] = []
    for old, new, orders in members:
        rest = []
        for group in merged:
            if new.isdisjoint(group[1]):
                rest.append(group)
            else:
                old, new, orders = old | group[0], new | group[1], orders | group[2]
        merged = [*rest, (old, new, orders)]
    groups = []
    for old, new, orders in merged:
        same = [(before.roads[x].t, before.roads[x].nodes) for x in sorted(old)]
        if sorted(same) == sorted((after.roads[y].t, after.roads[y].nodes) for y in new):
            continue
        worth = sum(before.roads[x].money for x in old) - sum(after.roads[y].money for y in new)
        worth += sum(c.penalty[r] for r in orders if r in before.left)
        worth -= sum(c.penalty[r] for r in orders if r in after.left)
        asks = [a for y in sorted(new) for a in after.roads[y].asks]
        needs = [0] * (2 * c.n_types)
        for roads, sign in (
            ([before.roads[x] for x in old], -1),
            ([after.roads[y] for y in new], 1),
        ):
            for road in roads:
                needs = [v + sign * w for v, w in zip(needs, _needs(c, road), strict=True)]
        groups.append(_Group(sorted(old), sorted(new), orders, asks, worth, needs))
    return groups


def _short(room: Sequence[int], part: Sequence[_Group]) -> int | None:
    """What these changes together lack: a vehicle type, or its reload stops."""
    for x, free in enumerate(room):
        if sum(g.needs[x] for g in part) > free and any(g.needs[x] > 0 for g in part):
            return x
    return None


def _together(offers: Sequence[tuple[float, Sequence[_Group]]], room: Sequence[int]) -> list[int]:
    """Positions of the offers with the most gain that can be made in any combination."""
    if len(offers) < 2:
        return list(range(len(offers)))
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    take = [model.new_bool_var("") for _ in offers]
    touching: dict[int, list[int]] = {}
    for k, (_, part) in enumerate(offers):
        for r in sorted({r for g in part for r in g.orders}):
            touching.setdefault(r, []).append(k)
    for ks in touching.values():
        model.add_at_most_one(take[k] for k in ks)
    for x, free in enumerate(room):
        # A vehicle one deal sets free is not lent to another: that one may fail.
        needs = [max(0, sum(g.needs[x] for g in part)) for _, part in offers]
        if sum(needs) > free:
            model.add(sum(n * var for n, var in zip(needs, take, strict=True)) <= free)
    model.maximize(
        sum(round(1000 * gain) * var for (gain, _), var in zip(offers, take, strict=True))
    )
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_deterministic_time = 1.0
    if solver.solve(model) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return []
    return [k for k, var in enumerate(take) if solver.value(var)]


def _needs(c: Compiled, road: _Road) -> list[int]:
    """The vehicle and the reload stops one route uses."""
    out = [0] * (2 * c.n_types)
    out[road.t] = 1
    out[c.n_types + road.t] = sum(1 for n in road.nodes if c.reload_of[n] >= 0)
    return out


def _add(total: float, values: Iterable[float]) -> float:
    """Plain summation in order: ``sum`` rounds differently from the kernel."""
    for value in values:
        total += value
    return total


def _pick(rng: SplitMix64, n: int) -> int:
    return int(rng.uniform() * n)


def _neighbours(c: Compiled, limit: int = 40) -> list[list[int]]:
    """For every order the others, the closest on the road first."""
    stops = [[n for n in (c.pick[r], c.deliv[r]) if n >= 0] for r in range(c.inst.n_requests)]
    time = c.time[0]
    out = []
    for r, mine in enumerate(stops):
        away = sorted(
            (min(time[a][b] for a in mine for b in other), q)
            for q, other in enumerate(stops)
            if q != r
        )
        out.append([q for _, q in away[:limit]])
    return out
