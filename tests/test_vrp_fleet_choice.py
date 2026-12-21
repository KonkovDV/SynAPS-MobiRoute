"""Which vehicle drives a route, which orders are refused, and how many vehicles there are.

The three are one decision: the cheap vehicle belongs to the route that still
pays once its poor orders are refused, not to the one it saves most on.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import replace

import pytest

from mobiroute.vrp.alns import Alns, AlnsConfig, search_objective, solve
from mobiroute.vrp.fleet import min_cost_assignment, peak_load
from mobiroute.vrp.generators import cargo_day, random_instance
from mobiroute.vrp.insertion import regret_repair
from mobiroute.vrp.model import (
    Instance,
    Node,
    Request,
    VehicleType,
    euclidean_matrix,
    single_profile,
)
from mobiroute.vrp.solution import MUST_SERVE_PENALTY, Route, Solution, evaluate


def _day(
    points: list[tuple[float, float]],
    orders: list[tuple[float, float | None]],
    types: tuple[VehicleType, ...],
    vehicle_penalty: float = 0.0,
) -> Instance:
    """One delivery of ``(size, price)`` at every point after the depot at the origin."""
    xy = [(0.0, 0.0), *points]
    nodes = tuple(Node(k, 0.0, 1000.0, 0.0, *p) for k, p in enumerate(xy))
    reqs = tuple(
        Request(f"o{k}", None, k + 1, (size,), penalty=price)
        for k, (size, price) in enumerate(orders)
    )
    return Instance(
        "fleet", nodes, reqs, types, single_profile(euclidean_matrix(xy)), ("t",), vehicle_penalty
    )


def test_the_cheap_vehicle_goes_to_the_route_that_pays() -> None:
    # On the hired truck either order loses money. The far one would save
    # more on the van (190 against 150), but is not worth serving at all.
    types = (
        VehicleType("van", (1.0,), count=1),
        VehicleType("truck", (1.0,), count=2, fixed_cost=100.0, cost_per_distance=2.0),
    )
    inst = _day([(25.0, 0.0), (0.0, 45.0)], [(1.0, 60.0), (1.0, 10.0)], types)
    best = Alns(inst).assigner.improve(Solution([Route(1, [1]), Route(0, [2])], set()), refuse=True)
    assert best.as_lists() == [(0, [1])] and best.unassigned == {1}
    # Types first and refusals after would leave both orders out, for 70.
    assert search_objective(inst, best) == pytest.approx(60.0)


def _least_by_trying_all(engine: Alns, routes: list[Route]) -> float:
    """Every type for every route and every set of its optional orders to refuse."""
    inst, c = engine.inst, engine.c
    options: list[dict[int, float]] = []
    for route in routes:
        on = sorted(c.requests_of(route.nodes))
        free = [r for r in on if inst.requests[r].penalty is not None]
        row: dict[int, float] = {}
        for size in range(len(free) + 1):
            for gone in itertools.combinations(free, size):
                nodes = [n for n in route.nodes if c.node_req[n] not in gone]
                price = math.fsum(inst.requests[r].penalty or 0.0 for r in gone)
                if not nodes:
                    row[c.n_types] = price
                    continue
                for t in range(c.n_types):
                    if _legal(engine, t, nodes, set(on) - set(gone)):
                        money = evaluate(inst, Solution([Route(t, nodes)], set())).total + price
                        row[t] = min(row.get(t, math.inf), money)
        options.append(row)
    units = [*c.count, len(routes)]
    return min(
        math.fsum(row[k] for row, k in zip(options, choice, strict=True))
        for choice in itertools.product(*(sorted(row) for row in options))
        if all(choice.count(k) <= units[k] for k in range(len(units)))
    )


def _legal(engine: Alns, t: int, nodes: list[int], orders: set[int]) -> bool:
    c = engine.c
    return (
        all(t in c.allowed[r] for r in orders)
        and all(q <= cap + 1e-9 for q, cap in zip(peak_load(c, nodes), c.cap[t], strict=True))
        and engine._route_ok(t, nodes)
    )


def test_types_and_refusals_are_the_optimum_of_one_problem() -> None:
    compared = refused = 0
    for seed in range(60):
        rng = random.Random(seed)
        inst = random_instance(seed, n_requests=9, n_types=3, penalty=60.0)
        prices = [rng.choice([None, 20.0, 60.0, 150.0]) for _ in inst.requests]
        inst = replace(
            inst,
            requests=tuple(
                replace(q, penalty=p) for q, p in zip(inst.requests, prices, strict=True)
            ),
        )
        engine = Alns(inst)
        plan = regret_repair(engine.c, Solution([], set(range(inst.n_requests))), regret=2)
        if any(len(engine.c.requests_of(r.nodes)) > 5 for r in plan.routes) or not plan.routes:
            continue
        left = math.fsum(engine.c.penalty[r] for r in plan.unassigned)
        best = engine.assigner.improve(plan, refuse=True)
        want = _least_by_trying_all(engine, plan.routes) + left
        assert search_objective(inst, best) == pytest.approx(want), seed
        compared += 1
        refused += len(best.unassigned) > len(plan.unassigned)
    assert compared > 30 and refused > 10


def test_a_merge_may_take_the_vehicle_another_route_does_not_need() -> None:
    # The only truck carries a small order a van could take; the two orders
    # that together need the truck ride on two vans.
    types = (
        VehicleType("van", (5.0,), count=3, fixed_cost=50.0),
        VehicleType("truck", (9.0,), count=1, fixed_cost=60.0),
    )
    inst = _day(
        [(10.0, 0.0), (0.0, 30.0), (0.0, 31.0)], [(3.0, None), (4.0, None), (4.0, None)], types
    )
    engine = Alns(inst)
    assert engine.merger is not None
    start = Solution([Route(1, [1]), Route(0, [2]), Route(0, [3])], set())
    best = engine.merger.improve(start)
    assert sorted((t, sorted(nodes)) for t, nodes in best.as_lists()) == [(0, [1]), (1, [2, 3])]


@pytest.mark.parametrize(("price", "vehicles"), [(30.0, 2), (90.0, 1)])
def test_a_vehicle_is_saved_only_when_its_price_is_worth_the_road(
    price: float, vehicles: int
) -> None:
    # One route over both stops is legal and costs 60 more than two: the
    # stops lie on opposite sides and the first one closes early.
    inst = _day([(40.0, 0.0), (-40.0, 0.0)], [(1.0, None), (1.0, None)], (_van(),), price)
    detour = replace(
        inst,
        profiles=single_profile(
            ((0.0, 40.0, 40.0), (40.0, 0.0, 140.0), (40.0, 140.0, 0.0)),
        ),
    )
    run = solve(detour, AlnsConfig(iterations=200, seed=1))
    assert run.verdict.cost.vehicles == vehicles
    assert run.objective == pytest.approx(min(160.0 + 2 * price, 220.0 + price))


def _van() -> VehicleType:
    return VehicleType("van", (5.0,), count=2)


def test_an_order_left_out_at_its_price_does_not_keep_a_vehicle_on_the_road() -> None:
    # The far order costs more than its price, so every plan leaves it out;
    # the two near ones still have to be brought onto one vehicle.
    inst = _day(
        [(10.0, 0.0), (0.0, 10.0), (400.0, 0.0)],
        [(1.0, None), (1.0, None), (1.0, 50.0)],
        (_van(),),
        1000.0,
    )
    engine = Alns(inst, AlnsConfig(seed=1))
    apart = Solution([Route(0, [1]), Route(0, [2])], {2})
    best, _steps = engine._reduce_fleet(apart, iterations=50, limit=None)
    assert best.vehicles_used() == 1 and best.unassigned == {2}


def test_the_assignment_is_the_same_whoever_solves_it() -> None:
    from mobiroute.vrp.native import native_assignment

    kernel = native_assignment()
    if kernel is None:
        pytest.skip("mobiroute_native not built")
    rng = random.Random(1)
    none = 0
    for _ in range(400):
        rows, cols = rng.randint(0, 9), rng.randint(1, 5)
        # Whole prices from a short list: most problems have several optima.
        options = [
            {k: float(rng.randint(0, 3)) for k in range(cols) if rng.random() < 0.8}
            for _ in range(rows)
        ]
        units = [rng.randint(0, 3) for _ in range(cols)]
        want = min_cost_assignment(options, units)
        assert kernel(options, units) == want, (options, units)
        none += want is None
    assert 50 < none < 350


def test_the_plan_of_a_mixed_fleet_does_not_depend_on_the_backend() -> None:
    inst = cargo_day(4, n_orders=25)
    inst = replace(
        inst,
        requests=tuple(
            replace(q, penalty=None if k % 3 else 700.0) for k, q in enumerate(inst.requests)
        ),
    )
    plans = [solve(inst, AlnsConfig(iterations=60, seed=2, backend=b)) for b in ("python", "auto")]
    assert plans[0].solution.as_lists() == plans[1].solution.as_lists()
    assert plans[0].objective == plans[1].objective < MUST_SERVE_PENALTY
