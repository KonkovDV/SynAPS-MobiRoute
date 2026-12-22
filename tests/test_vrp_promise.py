"""The price of a promised time against every insertion there is, and the asks that follow."""

from __future__ import annotations

import copy
import math
import random
from dataclasses import replace

import pytest

from mobiroute.vrp import traffic
from mobiroute.vrp.generators import random_instance
from mobiroute.vrp.insertion import (
    Compiled,
    RouteState,
    apply_insertion,
    insertions,
    placed_range,
    regret_repair,
    rest_options,
    route_exact,
    start_range,
    tidy_reloads,
)
from mobiroute.vrp.model import (
    BreakRule,
    Instance,
    Node,
    Profile,
    Request,
    SpeedProfile,
    VehicleType,
)
from mobiroute.vrp.promise import Ask, Deal, Promises, agreed, ask_window, refuse_unpriced
from mobiroute.vrp.solution import Route, Solution, objective
from mobiroute.vrp.verify import verify
from tests.vrp_oracle import RULES, Plan, cheapest_place, tiny_day


def some_plan(inst: Instance, seed: int) -> Solution:
    """A legal plan, usually not a good one."""
    c = Compiled(inst)
    return regret_repair(c, Solution([], set(range(inst.n_requests))), noise=0.5, seed=seed)


def without(p: Promises, r: int) -> Plan | None:
    """The plan with one order taken out, or ``None`` if its route needs the order."""
    c = p.c
    mine = c.inst.requests[r].nodes
    rows = []
    for route in p.plan.routes:
        kept = tidy_reloads(c, [n for n in route.nodes if n not in mine])
        if kept and not route_exact(c, route.vehicle_type, kept):
            return None
        if kept:
            rows.append((route.vehicle_type, tuple(kept)))
    return tuple(rows)


def moved(inst: Instance, node: int, lo: float, hi: float) -> Instance:
    return agreed(inst, [Ask(0, node, (0.0, 0.0), (lo, hi))])


@pytest.mark.parametrize("rule", RULES)
def test_a_curve_prices_every_window_as_the_cheapest_place(rule: str) -> None:
    rng = random.Random(rule)
    priced = 0
    for seed in range(25):
        inst = tiny_day(rule, seed)
        p = Promises(Compiled(inst), some_plan(inst, seed))
        for r, order in enumerate(inst.requests):
            rest = without(p, r)
            for u in order.nodes:
                curve = p.curve(r, u)
                if rest is None:
                    assert not curve.spots
                    continue
                for _ in range(3):
                    lo, hi = sorted((rng.uniform(*p.hours), rng.uniform(*p.hours)))
                    truth = cheapest_place(moved(inst, u, lo, hi), rest, r)
                    found = curve.price(lo, hi)
                    assert (math.inf if found is None else found[0]) == pytest.approx(
                        truth, abs=1e-5
                    )
                    priced += truth < math.inf
    assert priced > 60


@pytest.mark.parametrize("rule", RULES)
def test_improving_makes_every_free_move_of_one_order(rule: str) -> None:
    better = 0
    for seed in range(25):
        inst = tiny_day(rule, seed)
        plan = some_plan(inst, seed)
        p = Promises(Compiled(inst), plan)
        saved = p.improve()
        assert verify(inst, p.plan).feasible
        assert objective(inst, plan) - objective(inst, p.plan) == pytest.approx(saved, abs=1e-4)
        better += saved > 1e-6
        for r in range(inst.n_requests):
            rest = without(p, r)
            if rest is not None:
                now = objective(inst, p.plan) - _money(inst, rest, {*p.left, r})
                assert cheapest_place(inst, rest, r) >= now - 1e-5
    assert better


@pytest.mark.parametrize("rule", RULES)
def test_an_ask_is_worth_what_the_day_gets_cheaper_by(rule: str) -> None:
    deals: list[Deal] = []
    for seed in range(40):
        inst = tiny_day(rule, seed)
        p = Promises(Compiled(inst), some_plan(inst, seed))
        p.improve()
        for deal in p.deals():
            (ask,) = deal.asks
            day = agreed(inst, deal.asks)
            assert verify(day, deal.plan).feasible
            worth = objective(inst, p.plan) - objective(day, deal.plan)
            assert deal.worth == pytest.approx(worth, abs=1e-4)
            assert deal.worth >= 1.0
            assert set(deal.rescued) == p.left - deal.plan.unassigned
            # An hour within the day, before or after today's window.
            if ask.later:
                assert ask.window[1] > ask.now[1]
                assert ask.minutes == max(0.0, ask.window[0] - ask.now[1])
            else:
                assert ask.window[0] < ask.now[0]
                assert ask.minutes == max(0.0, ask.now[0] - ask.window[1])
            first, last = p.hours
            assert first <= ask.window[0] < ask.window[1] <= last
            assert ask.window[1] - ask.window[0] == pytest.approx(min(60.0, last - first))
            deals.append(deal)
    assert deals


def _money(inst: Instance, plan: Plan, left: set[int]) -> float:
    return objective(inst, Solution([Route(t, list(seq)) for t, seq in plan], left))


def _random_routes(inst: Instance, rng: random.Random) -> list[list[int]]:
    """Sequences of some orders, pickups before deliveries, legal or not."""
    out = []
    for _ in range(5):
        nodes: list[int] = []
        for order in inst.requests:
            if rng.random() < 0.6:
                at = 0
                for n in order.nodes:
                    at = rng.randint(at, len(nodes))
                    nodes.insert(at, n)
                    at += 1
        if nodes:
            out.append(nodes)
    return out


@pytest.mark.parametrize("rules", ["windows", "rests", "traffic"])
def test_the_moments_of_a_stop_are_those_the_route_test_allows(rules: str) -> None:
    rng = random.Random(rules)
    moments = 0
    for seed in range(60):
        ride = 0.0 if rules == "traffic" else 0.5
        inst = random_instance(seed, n_requests=4, n_types=1, ride_share=ride)
        vt = replace(inst.vehicle_types[0], breaks=None, max_duration=rng.uniform(150, 900))
        if rules == "rests":
            split = (15.0, 30.0) if rng.random() < 0.5 else None
            vt = replace(vt, breaks=BreakRule(rng.choice([60.0, 90.0, 120.0]), 45.0, split))
        inst = replace(inst, vehicle_types=(vt,))
        if rules == "traffic":
            speed = SpeedProfile((0.0, 200.0, 500.0), (1.0, rng.uniform(0.3, 0.8), 1.5))
            inst = replace(
                inst, profiles={k: replace(v, speed=speed) for k, v in inst.profiles.items()}
            )
        c = Compiled(inst)
        for nodes in _random_routes(inst, rng):
            k = rng.randrange(len(nodes))
            u = nodes[k]
            free = copy.copy(c)
            free.e, free.l = list(c.e), list(c.l)
            free.e[u], free.l[u] = 0.0, 2000.0
            if rules == "traffic":
                ranges = traffic.start_ranges(free, 0, nodes, k)
            else:
                tried = (start_range(free, 0, nodes, k, x) for x in rest_options(free, 0, nodes))
                ranges = [x for x in tried if x is not None]
            ends = [x + d for lo, hi in ranges for x in (lo, hi) for d in (-1e-3, 1e-3)]
            for x in [*(rng.uniform(0, 2000) for _ in range(20)), *ends]:
                if 0.0 <= x <= 2000.0:
                    free.e[u] = free.l[u] = x
                    legal = route_exact(free, 0, nodes)
                    assert legal == any(lo <= x <= hi for lo, hi in ranges)
                    moments += legal
    assert moments > 100


def test_a_rush_hour_splits_the_day_in_two() -> None:
    # Forty minutes there and back, eighty at noon: within a shift of 140
    # minutes the stop is served before the rush or after it.
    road = ((0.0, 40.0), (40.0, 0.0))
    speed = SpeedProfile((0.0, 420.0, 540.0), (1.0, 0.5, 1.0))
    inst = Instance(
        "rush",
        (Node(0, 0.0, 720.0), Node(1, 0.0, 720.0, 10.0)),
        (Request("a", None, 1, (1.0,)),),
        (VehicleType("v", (5.0,), max_duration=140.0),),
        {"default": Profile("default", road, road, speed)},
    )
    c = Compiled(inst)
    before, after = traffic.start_ranges(c, 0, [1], 0)
    assert (*before, *after) == pytest.approx((40.0, 440.0, 510.0, 670.0))
    curve = Promises(c, Solution([], {0})).curve(0)
    assert curve.price(450.0, 500.0) is None
    assert curve.price(430.0, 440.0) is not None
    assert curve.price(505.0, 510.0) is not None


def test_the_closed_form_gives_the_range_of_the_shortest_paths() -> None:
    rng = random.Random(4)
    pairs = none = 0
    for seed in range(120):
        inst = random_instance(seed, n_requests=7, n_types=1, ride_share=0.0)
        c = Compiled(replace(inst, vehicle_types=(replace(inst.vehicle_types[0], breaks=None),)))
        c.max_dur = [rng.choice([math.inf, rng.uniform(150, 700)])]
        nodes: list[int] = []
        for r in range(inst.n_requests):
            st = RouteState(c, 0, nodes)
            for u in inst.requests[r].nodes:
                free = copy.copy(c)
                free.e, free.l = list(c.e), list(c.l)
                free.e[u], free.l[u] = rng.choice([(0.0, 1440.0), (c.e[u] - 60.0, c.l[u] + 60.0)])
                for _, i, j in insertions(free, st, r):
                    longer = apply_insertion(free, nodes, r, i, j)
                    found = placed_range(free, st, r, u, i, j)
                    truth = start_range(free, 0, longer, longer.index(u))
                    if found is None or truth is None:
                        assert found is truth
                        none += 1
                    else:
                        assert found == pytest.approx(truth, abs=1e-6)
                        pairs += len(inst.requests[r].nodes) == 2
            legal = [
                longer
                for _, i, j in insertions(c, st, r)
                if route_exact(c, 0, longer := apply_insertion(c, nodes, r, i, j))
            ]
            nodes = rng.choice(legal) if legal else nodes
    assert pairs > 100 and none > 20


@pytest.mark.parametrize(
    ("start", "later", "window"),
    [
        ((607.0, 900.0), True, (610.0, 670.0)),  # as early as possible
        ((607.0, 633.0), True, (610.0, 670.0)),  # an hour even if the place allows less
        ((607.0, 609.0), True, (605.0, 665.0)),  # between two marks: from the one before
        ((1075.0, 1078.0), True, (1020.0, 1080.0)),  # closing time: an hour before it
        ((300.0, 533.0), False, (470.0, 530.0)),  # as late as possible
        ((531.0, 533.0), False, (475.0, 535.0)),
        ((422.0, 436.0), False, (420.0, 480.0)),  # opening time: an hour after it
    ],
)
def test_a_window_to_ask_for_is_the_closest_hour(
    start: tuple[float, float], later: bool, window: tuple[float, float]
) -> None:
    assert ask_window(start, later, 60.0, 5.0, (420.0, 1080.0)) == window


def test_the_nearest_moment_explains_a_refusal() -> None:
    inst = tiny_day("plain", 3)
    p = Promises(Compiled(inst), some_plan(inst, 3))
    curve = p.curve(0)
    first = min(spot.start[0] for spot in curve.spots)
    found = curve.nearest((first - 40.0, first - 30.0))
    assert found is not None
    assert found[0] == pytest.approx(30.0)
    assert curve.price(first - 40.0, first - 30.0) is None
    assert curve.price(first - 40.0, first) is not None


def test_paid_waiting_in_traffic_is_refused() -> None:
    inst = replace(tiny_day("traffic", 1), time_cost="duty")
    with pytest.raises(ValueError, match="PROMISE_DUTY_IN_TRAFFIC_UNSUPPORTED"):
        refuse_unpriced(Compiled(inst))
