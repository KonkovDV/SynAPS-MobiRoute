"""The order of stops on one route: the exact tree and the moves that watch the waiting."""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Iterator
from dataclasses import replace

import pytest

from mobiroute.vrp.alns import Alns, AlnsConfig, solve
from mobiroute.vrp.fleet import peak_load, route_money
from mobiroute.vrp.generators import random_instance
from mobiroute.vrp.insertion import Compiled, regret_repair, route_exact
from mobiroute.vrp.model import Instance, SpeedProfile
from mobiroute.vrp.reorder import Reorder
from mobiroute.vrp.reseat import Reseater
from mobiroute.vrp.solution import Solution
from mobiroute.vrp.traffic import with_traffic


def _legal(c: Compiled, t: int, nodes: list[int]) -> bool:
    fits = zip(peak_load(c, nodes), c.cap[t], strict=True)
    return all(q <= cap + 1e-9 for q, cap in fits) and route_exact(c, t, nodes)


def _orders(c: Compiled, stops: list[int]) -> Iterator[list[int]]:
    """Every order of the stops with pickups before their deliveries."""
    pairs = [(c.pick[r], c.deliv[r]) for r in c.requests_of(stops)]
    for order in itertools.permutations(stops):
        where = {n: k for k, n in enumerate(order)}
        if all(p < 0 or d < 0 or where[p] < where[d] for p, d in pairs):
            yield list(order)


@pytest.mark.parametrize("time_cost", ["operating", "duty"])
def test_the_tree_finds_the_cheapest_order_of_a_short_route(time_cost: str) -> None:
    found = none = 0
    for seed in range(120):
        rng = random.Random(seed)
        inst = random_instance(seed, n_requests=6, n_types=2, ride_share=0.4)
        inst = replace(inst, time_cost=time_cost)
        c = Compiled(inst)
        t = rng.randrange(c.n_types)
        picked = [r for r in rng.sample(range(6), rng.randint(2, 3)) if t in c.allowed[r]]
        stops = [n for r in picked for n in (c.pick[r], c.deliv[r]) if n >= 0]
        if not stops:
            continue
        money = min(
            (route_money(c, t, s) for s in _orders(c, stops) if _legal(c, t, s)), default=math.inf
        )
        tree = Reseater(c)
        best = tree.best_order(t, stops)
        if best is None:
            assert money == math.inf, seed
            none += 1
            continue
        assert best[0] == pytest.approx(money), seed
        assert _legal(c, t, best[1]) and route_money(c, t, best[1]) == best[0]
        # A price to beat cuts the tree, never the answer.
        assert tree.best_order(t, stops, money + 0.01) == best
        assert tree.best_order(t, stops, money) is None
        found += 1
    assert found > 25 and none > 5


def _duty_day(seed: int, speed: bool) -> Instance:
    inst = random_instance(seed, n_requests=7, n_types=2, ride_share=0.0, max_duration=False)
    if speed:  # the second period is faster than a free road
        inst = with_traffic(inst, SpeedProfile((0.0, 120.0, 300.0), (0.7, 1.3, 0.9)))
    return replace(inst, time_cost="duty")


@pytest.mark.parametrize("speed", [False, True])
def test_no_order_can_move_within_its_route_and_save_waiting(speed: bool) -> None:
    gained = 0
    for seed in range(40):
        inst = _duty_day(seed, speed)
        c = Compiled(inst)
        moves = Reorder(c, lambda t, nodes, c=c: route_exact(c, t, nodes))  # type: ignore[misc]
        plan = regret_repair(c, Solution([], set(range(inst.n_requests))), regret=1)
        for route in plan.routes:
            t, before = route.vehicle_type, route_money(c, route.vehicle_type, route.nodes)
            nodes = moves.settle(t, route.nodes)
            after = route_money(c, t, nodes)
            assert sorted(nodes) == sorted(route.nodes) and _legal(c, t, nodes), seed
            assert after <= before + 1e-9, seed
            gained += after < before - 1e-6
            for r in c.requests_of(nodes):
                rest = [n for n in nodes if c.node_req[n] != r]
                for order in _orders(c, nodes) if len(nodes) <= 6 else ():
                    if [n for n in order if c.node_req[n] != r] == rest and _legal(c, t, order):
                        assert route_money(c, t, order) >= after - 1e-5, (seed, r, order)
    assert gained >= 5


def test_moves_within_a_route_are_only_for_days_that_pay_for_waiting() -> None:
    inst = random_instance(3, n_requests=8)
    engine = Alns(inst)
    assert not engine.reorder.enabled
    plan = solve(inst, AlnsConfig(iterations=20, seed=1)).solution
    assert engine.reorder.improve(plan) is plan
