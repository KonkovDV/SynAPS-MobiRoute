"""Request insertion with constant-time feasibility tests, and regret-k repair.

Route state (Savelsbergh 1992; Campbell & Savelsbergh 2004)
------------------------------------------------------------
For a route ``seq = [start depot, v1 .. vm, end depot]`` the state keeps

* ``begin[k]`` - earliest service start (vehicle leaves as early as allowed),
* ``late[k]`` - latest service start that keeps the rest of the route on time,
* per-dimension loads after every stop.

Putting node ``u`` between positions ``i`` and ``i+1`` is on time iff
``b_u = max(begin[i] + s_i + t(i, u), e_u) <= l_u`` and the arrival at
``i+1`` is ``<= late[i+1]``. A pickup-and-delivery pair scans the delivery
position forward from the pickup and propagates the push only through the
stops in between, so a route of ``m`` stops costs ``O(m^2)`` tests of ``O(1)``.

Shift length
------------
With windows and travel only, the earliest arrival at the end depot when
leaving at ``t`` is ``max(t + G0, A)`` with ``G0`` the pure driving and
service time and ``A = max_k(e_k + G_k)``; the latest departure is
``min_k(l_k - H_k)``. The shortest feasible duration is
``max(G0, A - latest departure)``. Prefix and suffix extrema of
``e_k + G_k`` and ``l_k - H_k`` make it ``O(1)`` per candidate.

Ride limits
-----------
A ride limit couples two stops, so it is not decided by local slack. Routes
that carry one are checked lazily: candidates that pass the fast tests are
sorted by cost and the cheapest ones are timed exactly with Bellman-Ford
(:mod:`mobiroute.vrp.schedule`).

Driver rests
------------
A rest of ``b`` minutes taken between the services at positions ``k`` and
``k+1`` changes one constraint: ``B[k+1] >= B[k] + s_k + t(k, k+1) + b``.
For a fixed place of the rest the schedule is still a system of difference
constraints, so a route is feasible iff some place admitted by the driving
rule (neither side drives more than ``D``) gives a graph without a negative
cycle. Rests only add time, so the fast tests above are necessary
conditions; routes of a type with a rest rule are checked lazily, after a
constant-time filter on the daily driving limit ``2 D``.

Reloads
-------
A multi-trip route visits reload stops. Loads are kept per trip: deliveries
from the depot ride from the start of their trip, collections until its end,
pairs from pickup to delivery whatever reloads lie between.

This module is the reference implementation. ``mobiroute_native`` mirrors it
operation for operation, and the parity tests hold both to identical output.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Sequence

from mobiroute.vrp import traffic
from mobiroute.vrp.model import Instance
from mobiroute.vrp.schedule import TIME_EPS
from mobiroute.vrp.solution import MUST_SERVE_PENALTY, Route, Solution

EPS = 1e-9
#: Cheapest candidates timed exactly per route when a ride limit is involved.
LAZY_CHECKS = 32
#: Stand-in cost of a missing option in regret sums.
MISSING = 1e15
NEG_INF = -math.inf


class SplitMix64:
    """Tiny portable PRNG (Steele, Lea & Flood 2014), identical in Rust."""

    __slots__ = ("state",)
    _MASK = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        self.state = seed & self._MASK

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & self._MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & self._MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & self._MASK
        return z ^ (z >> 31)

    def uniform(self) -> float:
        """Uniform in ``[0, 1)`` with 53 random bits."""
        return (self.next_u64() >> 11) * (1.0 / 9007199254740992.0)


class Compiled:
    """Flat per-node, per-request and per-type lists for the hot loops."""

    def __init__(self, inst: Instance) -> None:
        self.inst = inst
        self.n = inst.n_nodes
        self.dims = len(inst.dimensions)
        self.e = [nd.earliest for nd in inst.nodes]
        self.l = [nd.latest for nd in inst.nodes]
        self.s = [nd.service for nd in inst.nodes]
        types = inst.vehicle_types
        self.n_types = len(types)
        cost_cache: dict[tuple[str, float, float], tuple[tuple[float, ...], ...]] = {}
        self.time: list[tuple[tuple[float, ...], ...]] = []
        self.cost: list[tuple[tuple[float, ...], ...]] = []
        for vt in types:
            profile = inst.profiles[vt.profile]
            self.time.append(profile.time)
            key = (vt.profile, vt.cost_per_distance, vt.cost_per_time)
            if key not in cost_cache:
                cd, ct = vt.cost_per_distance, vt.cost_per_time
                if ct == 0.0 and cd == 1.0:
                    cost_cache[key] = profile.distance
                else:
                    cost_cache[key] = tuple(
                        tuple(cd * dv + ct * tv for dv, tv in zip(drow, trow, strict=True))
                        for drow, trow in zip(profile.distance, profile.time, strict=True)
                    )
            self.cost.append(cost_cache[key])
        self.svc_rate = [vt.cost_per_time for vt in types]
        #: Waiting priced at the time rate per route, for ``time_cost == "duty"``.
        self.duty_extra: dict[tuple[int, tuple[int, ...]], float] = {}
        self.open_cost = [vt.fixed_cost + inst.vehicle_penalty for vt in types]
        self.cap = [vt.capacity for vt in types]
        self.count = [vt.count for vt in types]
        self.start = [vt.start_depot for vt in types]
        self.end = [vt.end_depot for vt in types]
        self.t_min = [max(inst.nodes[vt.start_depot].earliest, vt.shift_start) for vt in types]
        self.start_lim = [min(inst.nodes[vt.start_depot].latest, vt.shift_end) for vt in types]
        self.end_lim = [min(inst.nodes[vt.end_depot].latest, vt.shift_end) for vt in types]
        self.max_dur = [math.inf if vt.max_duration is None else vt.max_duration for vt in types]
        reqs = inst.requests
        self.pick = [-1 if r.pickup is None else r.pickup for r in reqs]
        self.deliv = [-1 if r.delivery is None else r.delivery for r in reqs]
        self.demand = [r.demand for r in reqs]
        self.max_ride = [math.inf if r.max_ride is None else r.max_ride for r in reqs]
        self.penalty = [MUST_SERVE_PENALTY if r.penalty is None else r.penalty for r in reqs]
        #: Cost of leaving an order out, as the regret repair sees it: an
        #: optional order's penalty, MISSING for a must-serve one.
        self.refuse = [p if p < MUST_SERVE_PENALTY else MISSING for p in self.penalty]
        self.has_ride = any(r.max_ride is not None for r in reqs)
        usable = [self.t_min[t] <= self.start_lim[t] + EPS for t in range(self.n_types)]
        self.allowed = [
            [
                t
                for t, vt in enumerate(types)
                if usable[t]
                and r.skills <= vt.skills
                and all(q <= c + EPS for q, c in zip(r.demand, vt.capacity, strict=True))
            ]
            for r in reqs
        ]
        self.node_req = [inst.request_of(k) for k in range(self.n)]
        self.max_cost = max(max(max(row) for row in m) for m in self.cost)
        #: Vehicle type reloading at each node, ``-1`` for every other node.
        self.reload_of = [inst.reload_type_of(k) for k in range(self.n)]
        self.has_reload = any(vt.reload_nodes for vt in types)
        self.max_reloads = [vt.max_trips - 1 for vt in types]
        self.reload_nodes = [vt.reload_nodes for vt in types]
        #: Rest rule per type: most driving between rests (inf: no rule), rest length.
        self.brk_drive = [math.inf if vt.breaks is None else vt.breaks.max_driving for vt in types]
        self.brk_len = [0.0 if vt.breaks is None else vt.breaks.duration for vt in types]
        #: Driving already counted, and whether the one final break is behind
        #: the driver (Lemma 1c on a live snapshot). Zero on an ordinary route.
        self.prior_drive = [0.0 if vt.breaks is None else vt.prior_driving for vt in types]
        self.break_taken = [vt.breaks is not None and vt.break_taken for vt in types]
        #: Parts of a split break per type (``None``: the break is not split).
        self.brk_split = [None if vt.breaks is None else vt.breaks.split for vt in types]
        self.has_split = any(sp is not None for sp in self.brk_split)
        #: Speed by time of day per type (``None``: static travel times).
        self.speed = [inst.profiles[vt.profile].speed for vt in types]
        self.has_traffic = any(sp is not None for sp in self.speed)

    def requests_of(self, nodes: Iterable[int]) -> set[int]:
        """Requests served at ``nodes`` (reload stops belong to none)."""
        req = self.node_req
        return {req[n] for n in nodes if req[n] >= 0}


def single_trip_loads(c: Compiled, nodes: Sequence[int]) -> list[list[float]]:
    """Loads after positions ``0..m`` of a route without reloads.

    Orders whose delivery is on the route but whose pickup is not (depot
    deliveries, or orders already on board in dispatch) ride from the start.
    """
    dims = c.dims
    initial = [0.0] * dims
    present = set(nodes)
    for node in nodes:
        r = c.node_req[node]
        if node == c.deliv[r] and c.pick[r] not in present:
            q = c.demand[r]
            for d in range(dims):
                initial[d] += q[d]
    load: list[list[float]] = [list(initial)]
    cur = initial
    for node in nodes:
        r = c.node_req[node]
        q = c.demand[r]
        sign = 1.0 if node == c.pick[r] else -1.0
        cur = [cur[d] + sign * q[d] for d in range(dims)]
        load.append(cur)
    return load


def trip_loads(c: Compiled, nodes: Sequence[int]) -> tuple[list[list[float]], list[int]]:
    """Loads after positions ``0..m`` and the start position of each one's trip.

    A reload stop unloads what the trip collected and loads the deliveries
    of the next trip; pairs stay on board across it.
    """
    dims = c.dims
    present = set(nodes)
    trip_of: list[int] = []
    trip = 0
    for node in nodes:
        if c.reload_of[node] >= 0:
            trip += 1
        trip_of.append(trip)
    start = [[0.0] * dims for _ in range(trip + 1)]
    for idx, node in enumerate(nodes):
        r = c.node_req[node]
        if r >= 0 and node == c.deliv[r] and c.pick[r] not in present:
            q = c.demand[r]
            row = start[trip_of[idx]]
            for d in range(dims):
                row[d] += q[d]
    cur = list(start[0])
    collected = [0.0] * dims
    load: list[list[float]] = [list(cur)]
    trip_start = [0]
    for idx, node in enumerate(nodes):
        if c.reload_of[node] >= 0:
            nxt = start[trip_of[idx]]
            cur = [cur[d] - collected[d] + nxt[d] for d in range(dims)]
            collected = [0.0] * dims
            trip_start.append(idx + 1)
        else:
            r = c.node_req[node]
            q = c.demand[r]
            if node == c.pick[r]:
                cur = [cur[d] + q[d] for d in range(dims)]
                if c.deliv[r] < 0:
                    collected = [collected[d] + q[d] for d in range(dims)]
            else:
                cur = [cur[d] - q[d] for d in range(dims)]
            trip_start.append(trip_start[-1])
        load.append(cur)
    return load, trip_start


def route_loads(c: Compiled, nodes: Sequence[int]) -> list[list[float]]:
    if c.has_reload and any(c.reload_of[n] >= 0 for n in nodes):
        return trip_loads(c, nodes)[0]
    return single_trip_loads(c, nodes)


class RouteState:
    """Cached schedule and load data of one route (see module docstring)."""

    __slots__ = (
        "a_max",
        "a_pre",
        "a_suf",
        "begin",
        "drive",
        "dynamic",
        "fits_cache",
        "fresh",
        "g_total",
        "h",
        "has_ride",
        "late",
        "lm_pre",
        "lm_suf",
        "load",
        "nodes",
        "seq",
        "t",
        "trip_start",
    )

    def __init__(
        self,
        c: Compiled,
        t: int,
        nodes: Sequence[int],
        *,
        origin: int | None = None,
        ready: float | None = None,
        fresh: bool = True,
        end_by: float | None = None,
        collected: Sequence[float] | None = None,
    ) -> None:
        """State of ``nodes`` driven by a vehicle of type ``t``.

        By default the vehicle leaves its start depot as early as its shift
        allows. Dispatch passes ``origin``/``ready`` instead: the vehicle is
        at (or bound for) node ``origin`` and free from time ``ready``, and
        ``nodes`` is the part of its plan that may still change. Orders
        whose delivery is in ``nodes`` but whose pickup is not are on board
        from the start. ``fresh`` says whether using the vehicle still costs
        its fixed cost (an idle vehicle already in service does not).
        ``end_by`` is a return deadline; once a vehicle has left the depot its
        shift cap is exactly such a deadline (departure plus the cap).
        ``collected`` is the load of the collections made up to ``origin``,
        that stop included: it stays on board to the end of the trip, so it
        takes room at every position up to there.
        """
        self.t = t
        self.nodes = list(nodes)
        self.dynamic = origin is not None
        self.fresh = fresh
        seq = [c.start[t] if origin is None else origin, *nodes, c.end[t]]
        self.seq = seq
        m2 = len(seq)
        time = c.time[t]
        e, lat, s = c.e, c.l, c.s
        begin = [0.0] * m2
        begin[0] = c.t_min[t] if ready is None else ready
        lim = [lat[node] for node in seq]
        lim[0] = c.start_lim[t] if origin is None else math.inf
        lim[-1] = c.end_lim[t] if end_by is None else min(c.end_lim[t], end_by)
        speed = c.speed[t]
        if speed is not None:
            begin = traffic.forward(speed, seq, begin[0], e, s, time)
            late = traffic.backward(speed, seq, lim, s, time)
        else:
            for k in range(1, m2):
                a, b = seq[k - 1], seq[k]
                arr = begin[k - 1] + s[a] + time[a][b]
                eb = e[b]
                begin[k] = arr if arr > eb else eb
            late = [0.0] * m2
            late[-1] = lim[-1]
            for k in range(m2 - 2, -1, -1):
                a, b = seq[k], seq[k + 1]
                back = late[k + 1] - s[a] - time[a][b]
                late[k] = lim[k] if lim[k] < back else back
        self.begin = begin
        self.late = late
        drive = 0.0
        for k in range(1, m2):
            drive += time[seq[k - 1]][seq[k]]
        self.drive = drive
        self.trip_start: list[int] | None = None
        if c.has_reload and any(c.reload_of[node] >= 0 for node in nodes):
            self.load, self.trip_start = trip_loads(c, self.nodes)
        else:
            self.load = single_trip_loads(c, self.nodes)  # positions 0..m
        if collected is not None:
            first_trip = self.trip_start
            self.load = [
                [q + extra for q, extra in zip(row, collected, strict=True)]
                if first_trip is None or first_trip[k] == 0
                else row
                for k, row in enumerate(self.load)
            ]
        self.fits_cache: dict[int, list[bool]] = {}
        # Shift-length data (module docstring): H, G0, extrema of l - H and e + G.
        h = [0.0] * m2
        for k in range(1, m2):
            a, b = seq[k - 1], seq[k]
            h[k] = h[k - 1] + s[a] + time[a][b]
        self.h = h
        g_total = h[-1]
        self.g_total = g_total
        lm_pre = [0.0] * m2
        lm_suf = [0.0] * m2
        cur_min = math.inf
        for k in range(m2):
            v = lim[k] - h[k]
            cur_min = v if v < cur_min else cur_min
            lm_pre[k] = cur_min
        cur_min = math.inf
        for k in range(m2 - 1, -1, -1):
            v = lim[k] - h[k]
            cur_min = v if v < cur_min else cur_min
            lm_suf[k] = cur_min
        a_pre = [NEG_INF] * m2
        a_suf = [NEG_INF] * (m2 + 1)
        cur_max = NEG_INF
        for k in range(1, m2):
            v = e[seq[k]] + (g_total - h[k])
            cur_max = v if v > cur_max else cur_max
            a_pre[k] = cur_max
        cur_max = NEG_INF
        for k in range(m2 - 1, 0, -1):
            v = e[seq[k]] + (g_total - h[k])
            cur_max = v if v > cur_max else cur_max
            a_suf[k] = cur_max
        self.lm_pre = lm_pre
        self.lm_suf = lm_suf
        self.a_pre = a_pre
        self.a_suf = a_suf
        self.a_max = a_pre[-1]
        self.has_ride = c.has_ride and any(
            c.node_req[n] >= 0 and c.max_ride[c.node_req[n]] < math.inf for n in nodes
        )

    @property
    def feasible(self) -> bool:
        return all(b <= lt + EPS for b, lt in zip(self.begin, self.late, strict=True))

    def single_positions(self, fits: list[bool], *, prefix: bool) -> list[int]:
        """Positions after which a single-node order fits on board, trip by trip.

        A delivery from the depot rides from the start of its trip to its
        stop, so every load from the trip start to the position must have
        room; a collection rides from its stop to the end of its trip.
        """
        trip_start = self.trip_start
        assert trip_start is not None
        m = len(self.seq) - 2
        ok = [False] * (m + 1)
        if prefix:
            for i in range(m + 1):
                ok[i] = fits[i] and (trip_start[i] == i or ok[i - 1])
        else:
            for i in range(m, -1, -1):
                ends_here = i == m or trip_start[i + 1] == i + 1
                ok[i] = fits[i] and (ends_here or ok[i + 1])
        return [i for i in range(m + 1) if ok[i]]

    def fits(self, c: Compiled, r: int) -> list[bool]:
        """Whether request ``r`` fits on board after each position 0..m."""
        cached = self.fits_cache.get(r)
        if cached is not None:
            return cached
        q = c.demand[r]
        cap = c.cap[self.t]
        if c.dims == 1:
            room = cap[0] - q[0] + EPS
            out = [row[0] <= room for row in self.load]
        else:
            out = [all(row[d] + q[d] <= cap[d] + EPS for d in range(c.dims)) for row in self.load]
        self.fits_cache[r] = out
        return out


def _min_duration_ok(
    c: Compiled,
    st: RouteState,
    i: int,
    j: int,
    p: int,
    d: int,
    mid_min: float,
    mid_amax: float,
) -> bool:
    """Shortest feasible duration after inserting ``p`` (and ``d``) is within the cap.

    ``j < 0`` means a single node ``p`` after position ``i``. For a pair,
    ``j == i`` puts ``d`` right after ``p``; ``j > i`` puts it after position
    ``j``, with ``mid_min``/``mid_amax`` the extrema over positions ``i+1..j``.
    """
    t = st.t
    seq = st.seq
    time = c.time[t]
    s, e, lat = c.s, c.e, c.l
    h = st.h
    a = seq[i]
    b = seq[i + 1]
    hp = h[i] + s[a] + time[a][p]
    if j < 0:
        delta = (s[a] + time[a][p] + s[p] + time[p][b]) - (s[a] + time[a][b])
        g0 = st.g_total + delta
        dep = min(st.lm_pre[i], st.lm_suf[i + 1] - delta, lat[p] - hp)
        amax = max(st.a_pre[i] + delta, st.a_suf[i + 1], e[p] + (g0 - hp))
    elif j == i:
        hd = hp + s[p] + time[p][d]
        delta = (s[a] + time[a][p] + s[p] + time[p][d] + s[d] + time[d][b]) - (s[a] + time[a][b])
        g0 = st.g_total + delta
        dep = min(st.lm_pre[i], st.lm_suf[i + 1] - delta, lat[p] - hp, lat[d] - hd)
        amax = max(st.a_pre[i] + delta, st.a_suf[i + 1], e[p] + (g0 - hp), e[d] + (g0 - hd))
    else:
        cj = seq[j]
        nx = seq[j + 1]
        d1 = (s[a] + time[a][p] + s[p] + time[p][b]) - (s[a] + time[a][b])
        d2 = (s[cj] + time[cj][d] + s[d] + time[d][nx]) - (s[cj] + time[cj][nx])
        delta = d1 + d2
        hd = h[j] + d1 + s[cj] + time[cj][d]
        g0 = st.g_total + delta
        dep = min(st.lm_pre[i], mid_min - d1, st.lm_suf[j + 1] - delta, lat[p] - hp, lat[d] - hd)
        amax = max(
            st.a_pre[i] + delta,
            mid_amax + d2,
            st.a_suf[j + 1],
            e[p] + (g0 - hp),
            e[d] + (g0 - hd),
        )
    duration = g0 if g0 > amax - dep else amax - dep
    return duration <= c.max_dur[t] + EPS


#: Where a route takes its driver's break: ``(gap, minutes, gap of the first
#: part, its minutes)``, gaps counted from the start depot, ``-1`` for none.
Rest = tuple[int, float, int, float]
NO_REST: Rest = (-1, 0.0, -1, 0.0)
Arcs = tuple[list[int], list[int], list[float]]


def _route_graph(c: Compiled, t: int, nodes: Sequence[int], rests: Rest) -> Arcs:
    """Tails, heads and weights of the constraints on a fixed sequence.

    Same constraint graph as :func:`mobiroute.vrp.schedule.route_arcs`, kept
    in three flat lists instead of labelled objects. ``rests`` lengthens the
    travel constraints of the gaps that hold the driver's break.
    """
    rest_arc, rest, first_arc, first = rests
    seq = [c.start[t], *nodes, c.end[t]]
    m = len(seq)
    z = m
    time = c.time[t]
    e, lat, s = c.e, c.l, c.s
    tails: list[int] = []
    heads: list[int] = []
    weights: list[float] = []
    last = m - 1
    for k in range(m):
        node = seq[k]
        if k == 0:
            lo, hi = c.t_min[t], c.start_lim[t]
        elif k == last:
            lo, hi = e[node], c.end_lim[t]
        else:
            lo, hi = e[node], lat[node]
        if hi < math.inf:
            tails.append(z)
            heads.append(k)
            weights.append(hi)
        tails.append(k)
        heads.append(z)
        weights.append(-lo)
    for k in range(m - 1):
        a, b = seq[k], seq[k + 1]
        tails.append(k + 1)
        heads.append(k)
        if k == rest_arc:
            weights.append(-(s[a] + time[a][b] + rest))
        elif k == first_arc:
            weights.append(-(s[a] + time[a][b] + first))
        else:
            weights.append(-(s[a] + time[a][b]))
    where = {node: k for k, node in enumerate(seq) if 0 < k < last}
    for k in range(1, last):
        node = seq[k]
        r = c.node_req[node]
        if r >= 0 and c.pick[r] == node and c.max_ride[r] < math.inf:
            kd = where.get(c.deliv[r])
            if kd is not None:
                tails.append(k)
                heads.append(kd)
                weights.append(c.max_ride[r] + s[node])
    if c.max_dur[t] < math.inf:
        tails.append(0)
        heads.append(last)
        weights.append(c.max_dur[t])
    return tails, heads, weights


def exact_feasible(c: Compiled, t: int, nodes: Sequence[int], rests: Rest = NO_REST) -> bool:
    """Exact timing test of a fixed sequence, ride and shift limits included.

    Bellman-Ford from the zero clock over arcs relaxed head to tail, so
    travel arcs in route order settle the earliest schedule in one pass and
    the loop usually stops after two or three. A negative cycle means no
    schedule exists.
    """
    z = len(nodes) + 2
    return _distances_to(z, z + 1, _route_graph(c, t, nodes, rests)) is not None


def _distances_to(root: int, n_vertices: int, arcs: Arcs) -> list[float] | None:
    """Shortest paths to ``root``, or ``None`` if the constraints clash.

    To the zero clock they are minus the earliest service starts.
    """
    tails, heads, weights = arcs
    dist = [math.inf] * n_vertices
    dist[root] = 0.0
    n_arcs = len(tails)
    for _ in range(n_vertices - 1):
        changed = False
        for x in range(n_arcs):
            cand = dist[heads[x]] + weights[x]
            if cand < dist[tails[x]] - 1e-12:
                dist[tails[x]] = cand
                changed = True
        if not changed:
            return dist
    if all(dist[heads[x]] + weights[x] >= dist[tails[x]] - TIME_EPS for x in range(n_arcs)):
        return dist
    return None


def start_range(
    c: Compiled, t: int, nodes: Sequence[int], k: int, rests: Rest = NO_REST
) -> tuple[float, float] | None:
    """Earliest and latest service start at ``nodes[k]`` over all schedules of the route.

    The schedules of a fixed sequence are the solutions of a system of
    difference constraints, a convex set, so every moment between the two is
    the start of some schedule as well. ``None`` if there is no schedule.
    """
    z = len(nodes) + 2
    tails, heads, weights = arcs = _route_graph(c, t, nodes, rests)
    early = _distances_to(z, z + 1, arcs)
    if early is None:
        return None
    late = _distances_to(z, z + 1, (heads[::-1], tails[::-1], weights[::-1]))
    assert late is not None
    return -early[k + 1], late[k + 1]


def placed_range(
    c: Compiled, st: RouteState, r: int, u: int, i: int, j: int
) -> tuple[float, float] | None:
    """:func:`start_range` of stop ``u`` once ``r`` is inserted at ``(i, j)``, from the route state.

    For routes without a break, a ride limit or traffic. The day of a
    schedule that serves ``u`` at the moment ``x`` lasts ``max(G, A - L,
    A + H_u - x, x + R_u - L)`` minutes: ``G`` is the driving and service
    time, ``A`` the earliest return and ``L`` the latest departure that the
    windows of the other stops allow, ``H_u`` and ``R_u`` the time before and
    after the start at ``u``. The shift cap therefore cuts ``x`` on both
    sides, and everything but the push through the stops between ``i`` and
    ``j`` comes from the extrema the state keeps.
    """
    t = st.t
    time, s, e, lat, h = c.time[t], c.s, c.e, c.l, st.h
    seq, cap = st.seq, c.max_dur[t]
    a, b = seq[i], seq[i + 1]
    p, d = c.pick[r], c.deliv[r]
    if p < 0 or d < 0:
        to_u = h[i] + s[a] + time[a][u]
        after = s[u] + time[u][b] + (st.g_total - h[i + 1])
        arr = st.begin[i] + s[a] + time[a][u]
        first = arr if arr > e[u] else e[u]
        back = st.late[i + 1] - time[u][b] - s[u]
        last = back if back < lat[u] else lat[u]
        delta = to_u + after - st.g_total
        home = max(st.a_pre[i] + delta, st.a_suf[i + 1])
        out = min(st.lm_pre[i], st.lm_suf[i + 1] - delta)
    else:
        to_p = h[i] + s[a] + time[a][p]
        arr = st.begin[i] + s[a] + time[a][p]
        first = arr if arr > e[p] else e[p]
        last_p = lat[p]
        at, prev = to_p, p  # the pure time to the last stop passed
        now = first
        mid_home, mid_out = NEG_INF, math.inf
        for k in range(i + 1, j + 1):
            node = seq[k]
            at += s[prev] + time[prev][node]
            now = max(now + s[prev] + time[prev][node], e[node])
            last_p = min(last_p, lat[node] - (at - to_p))
            mid_home = max(mid_home, e[node] - at)
            mid_out = min(mid_out, lat[node] - at)
            prev = node
        nx = seq[j + 1]
        to_d = at + s[prev] + time[prev][d]
        now = max(now + s[prev] + time[prev][d], e[d])
        last = min(lat[d], st.late[j + 1] - time[d][nx] - s[d])
        whole = to_d + s[d] + time[d][nx] + (st.g_total - h[j + 1])
        delta = whole - st.g_total
        other, to_other = (p, to_p) if u == d else (d, to_d)
        home = max(
            st.a_pre[i] + delta, mid_home + whole, st.a_suf[j + 1], e[other] + whole - to_other
        )
        out = min(st.lm_pre[i], mid_out, st.lm_suf[j + 1] - delta, lat[other] - to_other)
        if u == d:
            first, to_u = now, to_d
        else:
            last, to_u = min(last_p, last - (to_d - to_p)), to_p
        after = whole - to_u
    if cap < math.inf:
        if to_u + after > cap + EPS or home - out > cap + EPS:
            return None
        first, last = max(first, home + to_u - cap), min(last, cap + out - after)
    return (first, last) if first <= last + EPS else None


def shortest_days(
    c: Compiled, t: int, nodes: Sequence[int], k: int, rests: Rest = NO_REST
) -> tuple[float, float, float]:
    """``(minutes, from, to)``: the shortest day of a route that has a schedule.

    It is reached when the service at ``nodes[k]`` starts between ``from``
    and ``to``; starting earlier or later makes the day longer by as many
    minutes. With ``D(x, y)`` the least time from the start of ``y`` to the
    start of ``x``, a service at the moment ``x`` needs a day of
    ``max(D(end, start), D(end, k) + x - latest departure,
    earliest return - x + D(k, start))`` minutes.
    """
    z = len(nodes) + 2
    u, end = k + 1, z - 1
    arcs = _route_graph(c, t, nodes, rests)
    to_clock, to_start, to_u = (_distances_to(root, z + 1, arcs) for root in (z, 0, u))
    assert to_clock is not None and to_start is not None and to_u is not None
    day = -to_start[end]
    return day, -to_clock[end] - to_start[u] - day, day + to_start[z] + to_u[end]


def _splice(nodes: list[int], i: int, j: int, p: int, d: int) -> list[int]:
    """Nodes after inserting ``p`` after position ``i`` and ``d`` after ``j``.

    Positions count the start depot as 0, so position ``i`` is ``nodes[i-1]``.
    ``d < 0`` inserts the single node ``p``.
    """
    if d < 0:
        return [*nodes[:i], p, *nodes[i:]]
    if j == i:
        return [*nodes[:i], p, d, *nodes[i:]]
    return [*nodes[:i], p, *nodes[i:j], d, *nodes[j:]]


Candidate = tuple[float, int, int]


def _flat_cost(c: Compiled, st: RouteState, r: int) -> float:
    """What request ``r`` adds to this route wherever it goes."""
    t = st.t
    p, d = c.pick[r], c.deliv[r]
    extra = c.svc_rate[t] * ((c.s[p] if p >= 0 else 0.0) + (c.s[d] if d >= 0 else 0.0))
    if len(st.seq) == 2 and st.fresh:
        # An unused vehicle costs nothing (evaluate skips an empty route), so
        # the first order pays the whole route: the start -> end leg that
        # every candidate subtracts is added back. A vehicle already in
        # service (not fresh) drives that leg home anyway, so it stays off.
        extra += c.open_cost[t]
        extra += c.cost[t][st.seq[0]][st.seq[1]]
    return extra


def insertions(
    c: Compiled, st: RouteState, r: int, *, drive_room: float | None = None
) -> list[Candidate]:
    """Every ``(delta cost, i, j)`` that loads, windows and the driving limit allow, cheapest first.

    Rules of the route as a whole are left to :func:`route_exact`: ride
    limits, the shift cap and the place of the driver's break.
    ``drive_room`` replaces the driving minutes left on the route.
    """
    t = st.t
    if t not in c.allowed[r]:
        return []
    p, d = c.pick[r], c.deliv[r]
    fits = st.fits(c, r)
    extra = _flat_cost(c, st, r)
    if c.speed[t] is not None:
        positions = [] if p >= 0 and d >= 0 else list(_single_positions(st, fits, prefix=d >= 0))
        found = traffic.candidates(c, st, r, fits, extra, positions)
    elif p >= 0 and d >= 0:
        found = _pair_candidates(c, st, p, d, fits, extra, False, True)
    else:
        found = _single_candidates(c, st, max(p, d), fits, extra, False, True, prefix=d >= 0)
    if c.brk_drive[t] < math.inf:
        cap = c.brk_drive[t] if c.break_taken[t] else 2.0 * c.brk_drive[t]
        room = cap - c.prior_drive[t] - st.drive + EPS if drive_room is None else drive_room + EPS
        found = [cand for cand in found if drive_delta(c, st, r, cand[1], cand[2]) <= room]
    found.sort()
    return found


def best_insertion(
    c: Compiled,
    st: RouteState,
    r: int,
    *,
    exact: Callable[[list[int]], bool] | None = None,
    drive_room: float | None = None,
) -> Candidate | None:
    """Cheapest feasible ``(delta cost, i, j)`` of request ``r`` in this route.

    The live dispatcher passes ``exact`` and ``drive_room`` for a type with a
    rest rule: the part of the route already driven fixes how much driving
    is left before and after the break, which :func:`route_exact` (a route
    from the depot) cannot know. ``exact(nodes)`` then decides the cheapest
    candidates instead, and ``drive_room`` bounds the added driving.
    """
    t = st.t
    if t not in c.allowed[r]:
        return None
    p, d = c.pick[r], c.deliv[r]
    rests = c.brk_drive[t] < math.inf
    timed = c.speed[t] is not None
    if not ((c.has_ride and (st.has_ride or c.max_ride[r] < math.inf)) or rests or timed):
        check_dur = not st.dynamic and c.max_dur[t] < math.inf
        fits = st.fits(c, r)
        extra = _flat_cost(c, st, r)
        if p >= 0 and d >= 0:
            found = _pair_candidates(c, st, p, d, fits, extra, check_dur, False)
        else:
            u = max(p, d)
            found = _single_candidates(c, st, u, fits, extra, check_dur, False, prefix=d >= 0)
        return found[0] if found else None
    check = exact if exact is not None else (lambda nodes: route_exact(c, t, nodes))
    for cand in insertions(c, st, r, drive_room=drive_room)[:LAZY_CHECKS]:
        _, i, j = cand
        if d >= 0 and p >= 0:
            nodes = _splice(st.nodes, i, j, p, d)
        else:
            nodes = _splice(st.nodes, i, -1, p if p >= 0 else d, -1)
        if check(nodes):
            return cand
    return None


def drive_delta(c: Compiled, st: RouteState, r: int, i: int, j: int) -> float:
    """Extra driving time of inserting request ``r`` at positions ``i``/``j``."""
    p, d = c.pick[r], c.deliv[r]
    time = c.time[st.t]
    seq = st.seq
    a, b = seq[i], seq[i + 1]
    if p < 0 or d < 0:
        u = p if p >= 0 else d
        return time[a][u] + time[u][b] - time[a][b]
    if j == i:
        return time[a][p] + time[p][d] + time[d][b] - time[a][b]
    cj, nx = seq[j], seq[j + 1]
    return (time[a][p] + time[p][b] - time[a][b]) + (time[cj][d] + time[d][nx] - time[cj][nx])


def route_exact(c: Compiled, t: int, nodes: Sequence[int]) -> bool:
    """Exact feasibility of a fixed sequence, the rest rule included.

    Without a rule (or with at most ``D`` minutes of driving) this is
    :func:`exact_feasible`. Otherwise the route needs one rest: in the gap
    after position ``k`` the driver may rest before or after driving leg
    ``k``, so the gap is admissible iff the driving done before the rest,
    ``P_k`` or ``P_{k+1}``, lies in ``[total - D, D]``. Each admissible gap
    is timed with its travel constraint lengthened by the rest.
    """
    if c.speed[t] is not None:
        return traffic.route_ok(c, t, nodes)
    return any(exact_feasible(c, t, nodes, rests) for rests in rest_options(c, t, nodes))


def rest_options(c: Compiled, t: int, nodes: Sequence[int]) -> Iterator[Rest]:
    """Every place the driver may take the break; none if the driving limit is out of reach."""
    limit = c.brk_drive[t]
    if limit == math.inf:
        yield NO_REST
        return
    time = c.time[t]
    seq = [c.start[t], *nodes, c.end[t]]
    legs = [time[seq[k]][seq[k + 1]] for k in range(len(seq) - 1)]
    total = c.prior_drive[t]
    for leg in legs:
        total += leg
    if total <= limit + EPS:
        yield NO_REST
        return
    if c.break_taken[t] or total > 2.0 * limit + EPS:
        return
    low = total - limit - EPS
    high = limit + EPS
    done = c.prior_drive[t]
    admissible: list[int] = []
    for k, leg in enumerate(legs):
        after = done + leg
        if low <= done <= high or low <= after <= high:
            admissible.append(k)
            yield k, c.brk_len[t], -1, 0.0
        done = after
    split = c.brk_split[t]
    if split is not None:
        for k in admissible:
            for first in range(k):
                yield k, split[1], first, split[0]


def _single_positions(st: RouteState, fits: list[bool], *, prefix: bool) -> Iterable[int]:
    """Positions after which a single-node order fits on board."""
    m = len(st.seq) - 2
    if st.trip_start is not None:
        return st.single_positions(fits, prefix=prefix)
    if prefix:
        last = 0
        while last <= m and fits[last]:
            last += 1
        return range(last)
    first = m + 1
    while first > 0 and fits[first - 1]:
        first -= 1
    return range(first, m + 1)


def _single_candidates(
    c: Compiled,
    st: RouteState,
    u: int,
    fits: list[bool],
    extra: float,
    check_dur: bool,
    lazy: bool,
    *,
    prefix: bool,
) -> list[Candidate]:
    t = st.t
    seq, begin, late = st.seq, st.begin, st.late
    time, cost = c.time[t], c.cost[t]
    s = c.s
    eu, lu, su = c.e[u], c.l[u], c.s[u]
    tu, cu = time[u], cost[u]
    best: Candidate | None = None
    out: list[Candidate] = []
    # A delivery loaded at the depot rides every leg before its stop; a
    # collection rides every leg after it. ``first`` is the first position
    # from which every later load still has room for a collection.
    for i in _single_positions(st, fits, prefix=prefix):
        a, b = seq[i], seq[i + 1]
        arr = begin[i] + s[a] + time[a][u]
        bu = arr if arr > eu else eu
        if bu > lu + EPS or bu + su + tu[b] > late[i + 1] + EPS:
            continue
        if check_dur and not _min_duration_ok(c, st, i, -1, u, -1, 0.0, 0.0):
            continue
        cand = ((cost[a][u] + cu[b] - cost[a][b]) + extra, i, i)
        if lazy:
            out.append(cand)
        elif best is None or cand < best:
            best = cand
    if lazy:
        return out
    return [] if best is None else [best]


def _pair_candidates(
    c: Compiled,
    st: RouteState,
    p: int,
    d: int,
    fits: list[bool],
    extra: float,
    check_dur: bool,
    lazy: bool,
) -> list[Candidate]:
    t = st.t
    seq, begin, late = st.seq, st.begin, st.late
    time, cost = c.time[t], c.cost[t]
    e, lat, s = c.e, c.l, c.s
    ep, lp, sp = e[p], lat[p], s[p]
    ed, ld, sd = e[d], lat[d], s[d]
    tp, td, cp, cd = time[p], time[d], cost[p], cost[d]
    tpd, cpd = tp[d], cp[d]
    m = len(seq) - 2
    best: Candidate | None = None
    out: list[Candidate] = []
    for i in range(m + 1):
        if not fits[i]:
            continue
        a, b = seq[i], seq[i + 1]
        arr = begin[i] + s[a] + time[a][p]
        bp = arr if arr > ep else ep
        if bp > lp + EPS:
            continue
        # Delivery right after the pickup.
        arr_d = bp + sp + tpd
        bd = arr_d if arr_d > ed else ed
        if (
            bd <= ld + EPS
            and bd + sd + td[b] <= late[i + 1] + EPS
            and (not check_dur or _min_duration_ok(c, st, i, i, p, d, 0.0, 0.0))
        ):
            cand = ((cost[a][p] + cpd + cd[b] - cost[a][b]) + extra, i, i)
            if lazy:
                out.append(cand)
            elif best is None or cand < best:
                best = cand
        # Delivery after a later stop: push the pickup's delay through i+1..j.
        detour_p = cost[a][p] + cp[b] - cost[a][b]
        tcur = bp + sp + tp[b]
        mid_min = math.inf
        mid_amax = NEG_INF
        for j in range(i + 1, m + 1):
            cj = seq[j]
            ej = e[cj]
            bj = tcur if tcur > ej else ej
            if bj > lat[cj] + EPS or not fits[j]:
                break  # stop j rides with the order for every later delivery spot
            if check_dur:
                v = lat[cj] - st.h[j]
                mid_min = v if v < mid_min else mid_min
                w = ej + (st.g_total - st.h[j])
                mid_amax = w if w > mid_amax else mid_amax
            nx = seq[j + 1]
            arr_d = bj + s[cj] + time[cj][d]
            bd = arr_d if arr_d > ed else ed
            if (
                bd <= ld + EPS
                and bd + sd + td[nx] <= late[j + 1] + EPS
                and (not check_dur or _min_duration_ok(c, st, i, j, p, d, mid_min, mid_amax))
            ):
                cand = (detour_p + (cost[cj][d] + cd[nx] - cost[cj][nx]) + extra, i, j)
                if lazy:
                    out.append(cand)
                elif best is None or cand < best:
                    best = cand
            tcur = bj + s[cj] + time[cj][nx]
    if lazy:
        return out
    return [] if best is None else [best]


def apply_insertion(c: Compiled, nodes: list[int], r: int, i: int, j: int) -> list[int]:
    p, d = c.pick[r], c.deliv[r]
    if p >= 0 and d >= 0:
        return _splice(nodes, i, j, p, d)
    return _splice(nodes, i, -1, p if p >= 0 else d, -1)


def _longer_leg(c: Compiled, t: int, nodes: Sequence[int], kept: Sequence[int]) -> bool:
    """Whether a leg of ``kept`` takes longer than the way ``nodes`` made over the same gap.

    ``kept`` is ``nodes`` without some stops. The way counts the service of
    the stops left out, except under traffic, where a minute of service
    covers less road than a minute of free flow.
    """
    time = c.time[t]
    timed = c.speed[t] is not None
    end = c.end[t]
    last = at = c.start[t]  # the last stop that stays, and the last one passed
    way = 0.0
    pos = 0
    for node in (*nodes, end):
        way += time[at][node]
        if node == (kept[pos] if pos < len(kept) else end):
            if at != last and time[last][node] > way + EPS:
                return True
            last, way = node, 0.0
            pos += 1
        elif not timed:
            way += c.s[node]
        at = node
    return False


def remainder_ok(
    c: Compiled,
    t: int,
    nodes: Sequence[int],
    kept: list[int],
    route_ok: Callable[[int, list[int]], bool] | None = None,
) -> bool:
    """Whether a legal route stays legal without some of its stops.

    Under the triangle inequality the old schedule still fits: no new leg is
    longer than the way it replaces. The exact check is needed in two cases:
    on a road matrix where a leg is longer than the way through the stops
    left out, and for a type with a rest rule, whose break may have had its
    only legal place at one of them.
    """
    if c.brk_drive[t] == math.inf and not _longer_leg(c, t, nodes, kept):
        return True
    return route_exact(c, t, kept) if route_ok is None else route_ok(t, kept)


def remove_requests(
    c: Compiled,
    solution: Solution,
    requests: Iterable[int],
    route_ok: Callable[[int, list[int]], bool] | None = None,
) -> Solution:
    """Take requests out of their routes; emptied routes disappear.

    A route that is no longer legal without them (:func:`remainder_ok`) is
    taken apart whole: insertion measures a new stop against the route's own
    slack, so it must start from a route that can be driven.
    """
    drop = set(requests)
    nodes_out = {n for r in drop for n in (c.pick[r], c.deliv[r]) if n >= 0}
    left = set(solution.unassigned) | drop
    routes = []
    for route in solution.routes:
        t = route.vehicle_type
        kept = [n for n in route.nodes if n not in nodes_out]
        if c.has_reload:
            kept = tidy_reloads(c, kept)
        if not kept:
            continue
        if len(kept) == len(route.nodes) or remainder_ok(c, t, route.nodes, kept, route_ok):
            routes.append(Route(t, kept))
        else:
            left |= c.requests_of(kept)
    return Solution(routes, left)


def tidy_reloads(c: Compiled, nodes: Sequence[int]) -> list[int]:
    """Drop reload stops that end an empty trip: first, last or repeated ones."""
    out: list[int] = []
    for node in nodes:
        if c.reload_of[node] >= 0 and (not out or c.reload_of[out[-1]] >= 0):
            continue
        out.append(node)
    while out and c.reload_of[out[-1]] >= 0:
        out.pop()
    return out


class _Slot:
    __slots__ = ("empty", "offered", "state")

    def __init__(self, state: RouteState, empty: bool) -> None:
        self.state = state
        self.empty = empty
        self.offered = True


def regret_repair(
    c: Compiled,
    solution: Solution,
    *,
    regret: int = 2,
    noise: float = 0.0,
    seed: int = 0,
    max_vehicles: int | None = None,
) -> Solution:
    """Insert every unassigned request by regret-k (Potvin & Rousseau 1993).

    ``regret == 1`` is greedy cheapest insertion. Each step inserts the order
    whose best and k-th best options differ most, so orders with few good
    options go first. Leaving an optional order out is an option at its
    penalty, so when routes run short a must-serve order is placed before an
    optional one that would take its room. An empty vehicle of every type
    with spare units is an option too, priced with its fixed cost;
    ``max_vehicles`` caps the number of routes in total. ``noise > 0``
    perturbs every evaluated cost by ``noise * max_arc_cost * U(-1, 1)``
    (Ropke & Pisinger 2006). Orders with no feasible option stay unassigned.

    Evaluation order is part of the contract: requests in increasing index,
    slots in creation order, one random draw per evaluation. The native
    kernel follows the same order, so both produce identical plans.
    """
    rng = SplitMix64(seed) if noise > 0 else None
    amp = noise * c.max_cost
    slots: list[_Slot] = []
    used = [0] * c.n_types
    for route in solution.routes:
        if route.nodes:
            slots.append(_Slot(RouteState(c, route.vehicle_type, route.nodes), False))
            used[route.vehicle_type] += 1
    limit = sum(c.count) if max_vehicles is None else max_vehicles
    if sum(used) < limit:
        for t in range(c.n_types):
            if used[t] < c.count[t]:
                slots.append(_Slot(RouteState(c, t, []), True))
    pending = sorted(solution.unassigned)
    unserved: set[int] = set()

    def evaluate(r: int, slot: _Slot) -> float:
        if not slot.offered:
            return MISSING
        found = best_insertion(c, slot.state, r)
        if rng is not None:
            jitter = amp * (2.0 * rng.uniform() - 1.0)
            if found is None:
                return MISSING
            value = found[0] + jitter
            return value if value > 0.0 else 0.0
        return MISSING if found is None else found[0]

    table: dict[int, list[float]] = {r: [evaluate(r, slot) for slot in slots] for r in pending}
    k = max(1, regret)
    while pending:
        pick_r = -1
        pick_key: tuple[float, float, int] | None = None
        for r in pending:
            row = sorted(table[r])
            c1 = row[0] if row else MISSING
            if c1 >= MISSING:
                continue
            if k == 1:
                key = (0.0, c1, r)
            else:
                # Leaving the order out is one more option. An optional order
                # costs its penalty there, so when routes run short a
                # must-serve order goes before an optional one that would take
                # its place; a must-serve order keeps MISSING, as before.
                rest = sorted([*row[1:], c.refuse[r]])
                rg = 0.0
                for h in range(1, k):
                    ch = rest[h - 1] if h - 1 < len(rest) else MISSING
                    rg += ch - c1
                key = (-rg, c1, r)
            if pick_key is None or key < pick_key:
                pick_key = key
                pick_r = r
        if pick_r < 0:
            unserved.update(pending)
            break
        values = table[pick_r]
        best_slot = 0
        for x in range(1, len(slots)):
            if values[x] < values[best_slot]:
                best_slot = x
        slot = slots[best_slot]
        found = best_insertion(c, slot.state, pick_r)
        assert found is not None
        _, i, j = found
        t = slot.state.t
        slot.state = RouteState(c, t, apply_insertion(c, slot.state.nodes, pick_r, i, j))
        pending.remove(pick_r)
        del table[pick_r]
        refresh = [best_slot]
        if slot.empty:
            slot.empty = False
            used[t] += 1
            if sum(used) >= limit:
                for other in slots:
                    if other.empty:
                        other.offered = False
                for row in table.values():
                    for x, other in enumerate(slots):
                        if other.empty:
                            row[x] = MISSING
            elif used[t] < c.count[t]:
                slots.append(_Slot(RouteState(c, t, []), True))
                refresh.append(len(slots) - 1)
        for r in pending:
            row = table[r]
            for x in refresh:
                value = evaluate(r, slots[x])
                if x < len(row):
                    row[x] = value
                else:
                    row.append(value)
    routes = [Route(s.state.t, list(s.state.nodes)) for s in slots if s.state.nodes]
    return Solution(routes, unserved)
