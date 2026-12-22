"""Tiny operating days and their best plan, found by trying every plan.

The oracle shares no code with the search or with the exact model: it tries
every order of the stops, every place for a return to the depot and every way
to share the orders between the vehicles. Loads and prices are written out
here once more. Only the timing of one fixed route comes from
``route_timing``, the test the verifier itself relies on.
"""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Iterator
from functools import cache

from mobiroute.vrp.model import (
    BreakRule,
    Instance,
    Node,
    Profile,
    Request,
    SpeedProfile,
    VehicleType,
    add_reload_stops,
    euclidean_matrix,
    scaled_matrix,
)
from mobiroute.vrp.schedule import route_timing

#: One rule group per class of days; every class mixes pairs, deliveries and
#: collections, two load dimensions, skills, prices and shift caps.
RULES = (
    "plain",
    "rests",
    "trips",
    "traffic",
    "duty",
    "optional",
    "vehicles-first",
    "vehicle-price",
    "asymmetric",
)

MUST_SERVE = 1e9
Plan = tuple[tuple[int, tuple[int, ...]], ...]


def tiny_day(rule: str, seed: int) -> Instance:
    """Two to four orders, at most four vehicles of two types."""
    rng = random.Random(f"{rule}{seed}")
    horizon = 300.0
    n = rng.randint(2, 4)
    points = [(50.0, 50.0), (20.0, 80.0)]
    nodes = [
        Node(0, 0.0, horizon, float(rng.choice([0, 0, 10])), *points[0]),
        Node(1, 0.0, horizon, 0.0, *points[1]),
    ]

    def stop(earliest: float, width: float) -> int:
        points.append((rng.uniform(0, 100), rng.uniform(0, 100)))
        lo = min(max(0.0, earliest), horizon - width)
        service = float(rng.choice([0, 5, 10]))
        nodes.append(Node(len(nodes), lo, lo + width, service, *points[-1]))
        return len(nodes) - 1

    refusable = {"optional": 1.0, "vehicle-price": 0.5}.get(rule, 0.2)
    requests = []
    for r in range(n):
        width = rng.choice([40.0, 90.0, 200.0])
        lo = rng.uniform(0, horizon - width)
        demand = (float(rng.randint(1, 5)), float(rng.randint(1, 5)))
        skills = frozenset({"cold"}) if rng.random() < 0.25 else frozenset[str]()
        price = float(rng.choice([20, 60, 150, 400])) if rng.random() < refusable else None
        kind = rng.uniform(0.6, 1.0) if rule == "trips" else rng.random()
        pickup = delivery = ride = None
        if kind < (0.45 if n <= 3 else 0.3):
            if rule != "traffic" and rng.random() < 0.4:
                ride = rng.uniform(30, 110)
            pickup, delivery = stop(lo, width), stop(lo + rng.uniform(0, 60), width)
        elif kind < 0.8:
            delivery = stop(lo, width)
        else:
            pickup = stop(lo, width)
        requests.append(Request(f"r{r}", pickup, delivery, demand, skills, ride, price))

    road = euclidean_matrix(points)
    if rule == "asymmetric":  # one-way streets; no triangle inequality either
        road = tuple(
            tuple(v * rng.uniform(0.7, 1.4) if a != b else 0.0 for b, v in enumerate(row))
            for a, row in enumerate(road)
        )
    speed = None
    if rule == "traffic":
        starts = {0.0, *(round(rng.uniform(10, 280), 1) for _ in range(rng.randint(1, 3)))}
        speed = SpeedProfile(
            tuple(sorted(starts)), tuple(round(rng.uniform(0.4, 1.2), 2) for _ in starts)
        )
    profiles = {
        "car": Profile("car", road, road, speed),
        "truck": Profile("truck", scaled_matrix(road, 1.3), road, speed),
    }
    types = []
    for t in range(rng.randint(1, 2)):
        rests = None
        if rule == "rests":
            split = (15.0, 30.0) if rng.random() < 0.5 else None
            rests = BreakRule(float(rng.randint(60, 150)), 45.0, split)
        types.append(
            VehicleType(
                f"t{t}",
                (float(rng.randint(5, 10)), float(rng.randint(5, 10))),
                count=rng.randint(1, 2),
                end_depot=rng.choice([0, 0, 1]),
                shift_end=horizon,
                fixed_cost=float(rng.choice([0, 40, 120])),
                cost_per_distance=rng.choice([1.0, 1.5]),
                cost_per_time=rng.choice([0.5, 1.0] if rule == "duty" else [0.0, 0.5, 1.0]),
                max_duration=rng.uniform(130, 280) if rng.random() < 0.5 else None,
                skills=frozenset({"cold"}) if rng.random() < 0.6 else frozenset(),
                profile=rng.choice(["car", "truck"]),
                breaks=rests,
            )
        )
    per_vehicle = {"vehicles-first": 1000.0, "vehicle-price": float(rng.choice([10, 30, 60, 120]))}
    inst = Instance(
        f"{rule}-{seed}",
        tuple(nodes),
        tuple(requests),
        tuple(types),
        profiles,
        ("kg", "m3"),
        vehicle_penalty=per_vehicle.get(rule, 0.0),
        time_cost="duty" if rule == "duty" else "operating",
    )
    if rule == "trips":
        inst = add_reload_stops(inst, "t0", rng.randint(2, 3), rng.choice([5.0, 15.0]))
    return inst


def best_plan(inst: Instance) -> tuple[float, Plan]:
    """The least search objective of any legal plan, and one plan that has it."""
    n = inst.n_requests
    cheapest: dict[tuple[int, int], tuple[float, tuple[int, ...]]] = {}
    for t, vt in enumerate(inst.vehicle_types):
        for mask in range(1, 1 << n):
            orders = [inst.requests[r] for r in range(n) if mask >> r & 1]
            if all(q.skills <= vt.skills for q in orders):
                for seq in _sequences(vt, orders):
                    price = _price(inst, t, seq, orders)
                    if price < cheapest.get((t, mask), (math.inf, ()))[0]:
                        cheapest[t, mask] = (price, seq)

    @cache
    def share(mask: int, left: tuple[int, ...]) -> tuple[float, Plan]:
        if not mask:
            return 0.0, ()
        first = mask & -mask
        price = inst.requests[first.bit_length() - 1].penalty
        cost, plan = share(mask ^ first, left)
        best = ((MUST_SERVE if price is None else price) + cost, plan)
        sub = mask
        while sub:
            for t, units in enumerate(left):
                if sub & first and units and (t, sub) in cheapest:
                    money, seq = cheapest[t, sub]
                    fewer = tuple(x - (k == t) for k, x in enumerate(left))
                    cost, plan = share(mask ^ sub, fewer)
                    if money + inst.vehicle_penalty + cost < best[0]:
                        best = (money + inst.vehicle_penalty + cost, ((t, seq), *plan))
            sub = (sub - 1) & mask
        return best

    return share((1 << n) - 1, tuple(vt.count for vt in inst.vehicle_types))


def cheapest_place(inst: Instance, plan: Plan, r: int) -> float:
    """The least money order ``r`` adds to a plan without it, over every place there is.

    A place is a gap in a route, a trip more on a vehicle that has one left,
    or a vehicle that stayed at the depot. Infinity if none is legal.
    """
    order = inst.requests[r]
    types = inst.vehicle_types
    in_use = {n for _, seq in plan for n in seq}
    bases = [(t, seq, seq) for t, seq in plan]
    for t, seq in plan:
        stops = [k for k, n in enumerate(seq) if n in types[t].reload_nodes]
        spare = [n for n in types[t].reload_nodes if n not in in_use]
        if spare and len(stops) < types[t].max_trips - 1:
            for k in (0, *stops, len(seq)):
                bases.append((t, seq, (*seq[:k], spare[0], *seq[k:])))
    for t, vt in enumerate(types):
        if sum(1 for u, _ in plan if u == t) < vt.count:
            bases.append((t, (), ()))
    best = math.inf
    for t, old, base in bases:
        if not order.skills <= types[t].skills:
            continue
        paid = _price(inst, t, old, _orders(inst, old)) if old else -inst.vehicle_penalty
        for seq in _with_order(base, order):
            trips = [n in types[t].reload_nodes for n in seq]
            if trips[0] or trips[-1] or any(a and b for a, b in itertools.pairwise(trips)):
                continue  # a trip without a stop
            best = min(best, _price(inst, t, seq, _orders(inst, seq)) - paid)
    return best


def _with_order(base: tuple[int, ...], order: Request) -> Iterator[tuple[int, ...]]:
    """Every sequence that serves ``order`` between the stops of ``base``."""
    first = order.nodes[0]
    for i in range(len(base) + 1):
        if order.pickup is None or order.delivery is None:
            yield (*base[:i], first, *base[i:])
            continue
        for j in range(i, len(base) + 1):
            yield (*base[:i], order.pickup, *base[i:j], order.delivery, *base[j:])


def _orders(inst: Instance, seq: tuple[int, ...]) -> list[Request]:
    return [q for q in inst.requests if any(n in seq for n in q.nodes)]


def _sequences(vt: VehicleType, orders: list[Request]) -> list[tuple[int, ...]]:
    """Every order of the stops with pickups first, whole or cut by returns to the depot."""
    pairs = [q.nodes for q in orders if q.is_pair]
    whole = [
        seq
        for seq in itertools.permutations([n for q in orders for n in q.nodes])
        if all(seq.index(p) < seq.index(d) for p, d in pairs)
    ]
    cut = []
    for seq in whole:
        for k in range(1, vt.max_trips):
            for places in itertools.combinations(range(1, len(seq)), k):
                stops = list(seq)
                for x in reversed(range(k)):
                    stops.insert(places[x], vt.reload_nodes[x])
                cut.append(tuple(stops))
    return whole + cut


def _price(inst: Instance, t: int, seq: tuple[int, ...], orders: list[Request]) -> float:
    """What the route costs, or infinity if it breaks a rule."""
    vt = inst.vehicle_types[t]
    if not _loads_fit(vt, seq, orders):
        return math.inf
    timing = route_timing(inst, t, list(seq))
    if not timing.feasible:
        return math.inf
    profile = inst.profiles[vt.profile]
    legs = list(itertools.pairwise((vt.start_depot, *seq, vt.end_depot)))
    minutes = math.fsum(profile.time[a][b] for a, b in legs)
    minutes += math.fsum(inst.nodes[x].service for x in seq)
    if inst.time_cost == "duty":
        minutes = timing.min_duration
    km = math.fsum(profile.distance[a][b] for a, b in legs)
    return vt.fixed_cost + vt.cost_per_distance * km + vt.cost_per_time * minutes


def _loads_fit(vt: VehicleType, seq: tuple[int, ...], orders: list[Request]) -> bool:
    """Loads of every trip: depot deliveries leave with it, collections go home with it."""
    trips: list[list[int]] = [[]]
    for x in seq:
        if x in vt.reload_nodes:
            trips.append([])
        else:
            trips[-1].append(x)
    for d, room in enumerate(vt.capacity):
        pairs_on_board = 0.0
        for trip in trips:
            load = pairs_on_board
            load += sum(q.demand[d] for q in orders if q.pickup is None and q.delivery in trip)
            if load > room:
                return False
            for x in trip:
                for q in orders:
                    if x not in q.nodes:
                        continue
                    change = q.demand[d] if x == q.pickup else -q.demand[d]
                    load += change
                    if q.is_pair:
                        pairs_on_board += change
                if load > room:
                    return False
    return True
