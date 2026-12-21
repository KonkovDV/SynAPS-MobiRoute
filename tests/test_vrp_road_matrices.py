"""Road matrices, breaks and rush hours: a route is not always legal without one of its stops.

On a plane it is. On roads the direct leg can be slower than a detour, the
driver's break may have had its only place at the stop that left, and in
traffic the departure that keeps the shift cap may be neither the earliest
nor the latest one.
"""

from __future__ import annotations

import itertools
import math
import random

import pytest

from mobiroute.vrp import native
from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.exact import quickest_gaps, solve_exact
from mobiroute.vrp.insertion import Compiled, remainder_ok, remove_requests, route_exact
from mobiroute.vrp.model import (
    BreakRule,
    Instance,
    Matrix,
    Node,
    Profile,
    Request,
    SpeedProfile,
    VehicleType,
    euclidean_matrix,
)
from mobiroute.vrp.solution import Route, Solution
from mobiroute.vrp.traffic import first_within, forward
from mobiroute.vrp.verify import verify


def _day(
    time: Matrix,
    nodes: list[Node],
    orders: list[Request],
    van: VehicleType,
    distance: Matrix | None = None,
) -> Instance:
    profiles = {"default": Profile("default", time, distance or time)}
    return Instance("roads", tuple(nodes), tuple(orders), (van,), profiles)


def _level_crossing() -> Instance:
    """Stop 2 closes at 30 and is an hour and a half from the depot, or 20 min through stop 1."""
    time = ((0.0, 10.0, 100.0), (10.0, 0.0, 10.0), (10.0, 10.0, 0.0))
    # The slow road is by far the shortest, so taking stop 1 out looks like a gain.
    distance = ((0.0, 50.0, 1.0), (10.0, 0.0, 50.0), (1.0, 50.0, 0.0))
    nodes = [Node(0, 0.0, 500.0), Node(1, 0.0, 400.0), Node(2, 0.0, 30.0)]
    orders = [Request("b", None, 1, (1.0,)), Request("c", None, 2, (1.0,))]
    return _day(time, nodes, orders, VehicleType("van", (5.0,), count=2), distance)


@pytest.mark.parametrize("backend", ["python", "auto"])
def test_a_stop_that_is_only_reachable_through_another_keeps_its_way(backend: str) -> None:
    inst = _level_crossing()
    c = Compiled(inst)
    assert route_exact(c, 0, [1, 2]) and not route_exact(c, 0, [2])
    assert not remainder_ok(c, 0, [1, 2], [2]) and remainder_ok(c, 0, [1, 2], [1])
    # A route that cannot be driven without the removed stop is taken apart whole.
    rest = remove_requests(c, Solution([Route(0, [1, 2])], set()), {0})
    assert rest.routes == [] and rest.unassigned == {0, 1}
    run = solve(inst, AlnsConfig(iterations=100, seed=1, backend=backend))  # type: ignore[arg-type]
    assert run.verdict.feasible, run.verdict.violations
    assert run.solution.as_lists() == [(0, [1, 2])]


def test_the_exact_model_lets_a_pair_ride_through_a_quicker_stop() -> None:
    # From pickup 1 to delivery 2 it is 100 min straight, 25 with a stop at 3.
    # Bounding the ride by the straight leg made this day infeasible.
    time = (
        (0.0, 10.0, 100.0, 100.0),
        (100.0, 0.0, 100.0, 10.0),
        (10.0, 100.0, 0.0, 100.0),
        (100.0, 100.0, 10.0, 0.0),
    )
    nodes = [
        Node(0, 0.0, 500.0),
        Node(1, 0.0, 100.0),
        Node(2, 0.0, 60.0),
        Node(3, 0.0, 200.0, 5.0),
    ]
    orders = [Request("pair", 1, 2, (1.0,)), Request("on the way", None, 3, (1.0,))]
    inst = _day(time, nodes, orders, VehicleType("van", (5.0,)))
    assert quickest_gaps(inst, 0) == {(1, 2): 25.0}
    run = solve_exact(inst, time_limit=10.0, workers=1)
    assert run.status == "OPTIMAL"
    assert run.solution.as_lists() == [(0, [1, 3, 2])]


def test_gaps_on_a_plane_are_the_direct_legs_untouched() -> None:
    rng = random.Random(4)
    points = [(rng.uniform(0, 90), rng.uniform(0, 90)) for _ in range(7)]
    road = euclidean_matrix(points)
    nodes = [Node(k, 0.0, 900.0, float(k), *p) for k, p in enumerate(points)]
    orders = [Request(f"p{k}", k, k + 1, (1.0,)) for k in (1, 3, 5)]
    inst = _day(road, nodes, orders, VehicleType("van", (9.0,)))
    assert quickest_gaps(inst, 0) == {(a, a + 1): a + road[a][a + 1] for a in (1, 3, 5)}


def test_a_break_may_lose_its_only_place_with_a_stop() -> None:
    # At most 100 min of driving on either side of the break. The legs are
    # 60, 35, 35 and 60: with the middle stop the break goes there, 95 + 95.
    # Without it the 70-minute leg cannot be cut, and one side drives 130.
    h = math.sqrt(60.0**2 - 35.0**2)
    points = [(0.0, 0.0), (35.0, h), (0.0, h), (-35.0, h)]
    nodes = [Node(k, 0.0, 1000.0, 0.0, *p) for k, p in enumerate(points)]
    orders = [Request(f"o{k}", None, k, (1.0,)) for k in (1, 2, 3)]
    van = VehicleType("van", (5.0,), breaks=BreakRule(100.0, 45.0))
    inst = _day(euclidean_matrix(points), nodes, orders, van)
    c = Compiled(inst)
    assert route_exact(c, 0, [1, 2, 3])
    assert verify(inst, Solution([Route(0, [1, 2, 3])], set())).feasible
    assert not route_exact(c, 0, [1, 3])
    assert not remainder_ok(c, 0, [1, 2, 3], [1, 3])
    assert remainder_ok(c, 0, [1, 2, 3], [1, 2])


def _rush_hour_day() -> tuple[Instance, SpeedProfile]:
    """Half speed until 60 and again from 200; the stop is half an hour away."""
    speed = SpeedProfile((0.0, 60.0, 200.0), (0.5, 1.0, 0.5))
    time = ((0.0, 30.0), (30.0, 0.0))
    van = VehicleType("van", (5.0,), shift_end=320.0, max_duration=70.0)
    nodes = (Node(0, 0.0, 1000.0), Node(1, 0.0, 1000.0, 0.0))
    orders = (Request("o", None, 1, (1.0,)),)
    profiles = {"default": Profile("default", time, time, speed)}
    return Instance("rush", nodes, orders, (van,), profiles), speed


def test_only_a_departure_between_the_rush_hours_keeps_the_shift_cap() -> None:
    # There and back takes 60 min on a free road. Leaving at once or as late
    # as the shift allows takes 90 or more, so both ends of the day fail.
    inst, speed = _rush_hour_day()
    c = Compiled(inst)
    seq = [0, 1, 0]
    ends = [forward(speed, seq, x, c.e, c.s, c.time[0])[-1] - x for x in (0.0, 200.0)]
    assert min(ends) > 70.0
    leave = first_within(speed, seq, 0.0, 200.0, 70.0, c.e, c.s, c.time[0])
    assert leave is not None and 0.0 < leave < 200.0
    assert forward(speed, seq, leave, c.e, c.s, c.time[0])[-1] - leave == pytest.approx(70.0)
    earlier = forward(speed, seq, leave - 0.5, c.e, c.s, c.time[0])[-1] - (leave - 0.5)
    assert earlier > 70.0
    assert route_exact(c, 0, [1])
    kernel = native.build_kernel(c)
    assert kernel is None or kernel.exact_feasible_route(0, [1])
    run = solve(inst, AlnsConfig(iterations=20, seed=1))
    assert run.verdict.feasible and not run.solution.unassigned


def test_the_first_departure_within_the_cap_matches_a_fine_grid() -> None:
    found = 0
    for seed in range(150):
        rng = random.Random(seed)
        starts = (0.0, *sorted(rng.uniform(20.0, 300.0) for _ in range(rng.randint(1, 3))))
        speed = SpeedProfile(starts, tuple(rng.uniform(0.4, 1.3) for _ in starts))
        n = rng.randint(2, 4)
        points = [(rng.uniform(0, 60), rng.uniform(0, 60)) for _ in range(n + 1)]
        time = euclidean_matrix(points)
        e = [0.0, *(rng.choice([0.0, rng.uniform(0, 250)]) for _ in range(n))]
        s = [0.0, *(rng.choice([0.0, 10.0]) for _ in range(n))]
        seq = [0, *range(1, n + 1), 0]
        grid = [0.25 * k for k in range(1201)]
        length = [forward(speed, seq, x, e, s, time)[-1] - x for x in grid]
        cap = rng.uniform(min(length), max(length))
        hit = first_within(speed, seq, 0.0, 300.0, cap, e, s, time)
        first = next(x for x, minutes in zip(grid, length, strict=True) if minutes <= cap)
        assert hit is not None and hit <= first + 1e-6, seed
        assert forward(speed, seq, hit, e, s, time)[-1] - hit <= cap + 1e-6, seed
        # Nothing before it on the grid is within the cap.
        assert all(m > cap - 1e-6 for x, m in zip(grid, length, strict=True) if x < hit - 1e-6), (
            seed
        )
        found += hit > 0.0
    assert found > 40


def test_removals_leave_legal_routes_on_any_matrix() -> None:
    broken = 0
    for seed in range(120):
        rng = random.Random(seed)
        n = 5
        time = tuple(
            tuple(0.0 if a == b else rng.uniform(5.0, 60.0) for b in range(n + 1))
            for a in range(n + 1)
        )
        nodes = [Node(0, 0.0, 400.0)]
        nodes += [Node(k, 0.0, rng.uniform(80.0, 260.0), 5.0) for k in range(1, n + 1)]
        orders = [Request(f"o{k}", None, k, (1.0,)) for k in range(1, n + 1)]
        inst = _day(time, nodes, orders, VehicleType("van", (9.0,), count=3))
        c = Compiled(inst)
        for order in itertools.islice(itertools.permutations(range(1, n + 1)), 0, 120, 7):
            if not route_exact(c, 0, list(order)):
                continue
            gone = set(rng.sample(range(n), 2))
            rest = remove_requests(c, Solution([Route(0, list(order))], set()), gone)
            for route in rest.routes:
                assert route_exact(c, 0, route.nodes), (seed, order, gone)
            broken += not rest.routes
    assert broken >= 5
