"""Sets of promises that pay together: verified plans, honest worth, nobody asked in vain."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.bundles import BundleSearch
from mobiroute.vrp.consent import Consent
from mobiroute.vrp.generators import cargo_day, shuttle_day
from mobiroute.vrp.insertion import Compiled, regret_repair
from mobiroute.vrp.model import (
    Instance,
    Node,
    Request,
    VehicleType,
    euclidean_matrix,
    single_profile,
)
from mobiroute.vrp.promise import Ask, Promises, agreed
from mobiroute.vrp.solution import Route, Solution, objective
from mobiroute.vrp.verify import verify
from tests.vrp_oracle import RULES, best_plan, tiny_day


def some_plan(inst: Instance, seed: int) -> Solution:
    c = Compiled(inst)
    return regret_repair(c, Solution([], set(range(inst.n_requests))), noise=0.5, seed=seed)


@pytest.mark.parametrize("rule", RULES)
def test_every_deal_holds_and_is_worth_what_it_says(rule: str) -> None:
    rng = random.Random(rule)
    deals = 0
    for seed in range(30):
        inst = tiny_day(rule, seed)
        plan = some_plan(inst, seed)
        never = frozenset(r for r in range(inst.n_requests) if rng.random() < 0.15)
        consent = Consent(per_ask=1.0, per_hour=rng.choice([0.0, 5.0]), call=0.1)
        search = BundleSearch(Compiled(inst), plan, consent=consent, never=never, seed=seed)
        found = search.run(24)

        # The plan that asks nobody keeps every promise and is never dearer.
        assert verify(inst, found.plan).feasible
        now = objective(inst, found.plan)
        assert objective(inst, plan) - now == pytest.approx(found.free, abs=1e-4)
        assert found.free >= -1e-6
        assert now >= best_plan(inst)[0] - 1e-4

        for deal in found.deals:
            deals += 1
            day = agreed(inst, deal.asks)
            assert verify(day, deal.plan).feasible
            worth = now - objective(day, deal.plan)
            assert deal.worth == pytest.approx(worth, abs=1e-4)
            assert set(deal.rescued) == found.plan.unassigned - deal.plan.unassigned
            assert consent.offer(deal.worth, [a.minutes for a in deal.asks]).expected > 0.0
            orders = [a.order for a in deal.asks]
            assert orders == sorted(set(orders)) and never.isdisjoint(orders)
            for a in deal.asks:
                stop = inst.nodes[a.node]
                assert a.now == (stop.earliest, stop.latest)
                first, last = search.hours
                assert first <= a.window[0] < a.window[1] <= last
                assert a.window[1] - a.window[0] == pytest.approx(min(60.0, last - first))
                assert a.window[1] > a.now[1] if a.later else a.window[0] < a.now[0]
            # No plan does better once the same stops are free all day.
            free = [replace(a, window=search.hours) for a in deal.asks]
            assert now - best_plan(agreed(inst, free))[0] >= deal.worth - 1e-4
    assert deals


def two_towns() -> Instance:
    """Two towns an hour from the depot on either side, five of six customers promised 9 to 10.

    Two vans serve them. One van is enough if both customers of the second
    town with such a promise take the afternoon.
    """
    points = [(0.0, 0.0), *((x, float(y)) for x in (-60.0, 60.0) for y in range(3))]
    nodes = [
        Node(k, 0.0 if k == 0 else 60.0, 120.0 if 0 < k < 6 else 720.0, 5.0 if k else 0.0, x, y)
        for k, (x, y) in enumerate(points)
    ]
    return Instance(
        "two-towns",
        tuple(nodes),
        tuple(Request(f"r{k}", None, k + 1, (1.0,)) for k in range(6)),
        (VehicleType("van", (6.0,), count=2, fixed_cost=1000.0),),
        single_profile(euclidean_matrix(points)),
        ("pallets",),
    )


def test_a_vehicle_that_no_single_customer_can_save() -> None:
    inst = two_towns()
    c = Compiled(inst)
    plan = some_plan(inst, 0)
    promises = Promises(c, plan)
    promises.improve()
    assert len(promises.plan.routes) == 2
    alone = max((deal.worth for deal in promises.deals()), default=0.0)
    assert alone < 900.0

    found = BundleSearch(c, promises.plan, consent=Consent(20.0, 20.0, 5.0)).run(300)
    deal = found.deals[0]
    assert len(deal.asks) == 2
    assert len(deal.plan.routes) == 1
    assert deal.worth > 900.0


def test_all_deals_of_a_day_can_be_made_together() -> None:
    def routes(plan: Solution) -> set[tuple[int, tuple[int, ...]]]:
        return {(r.vehicle_type, tuple(r.nodes)) for r in plan.used_routes()}

    most = 0
    for inst in (cargo_day(1, n_orders=60), shuttle_day(1, n_orders=60), shuttle_day(2)):
        plan = solve(inst, AlnsConfig(iterations=150, seed=1)).solution
        found = BundleSearch(Compiled(inst), plan).run(300)
        most = max(most, len(found.deals))
        base = now = routes(found.plan)
        left = set(found.plan.unassigned)
        for deal in found.deals:
            then = routes(deal.plan)
            assert base - then <= now  # what one deal changes no other deal touches
            now = now - (base - then) | (then - base)
            left -= set(deal.rescued)
        day = agreed(inst, [ask for deal in found.deals for ask in deal.asks])
        together = Solution([Route(t, list(nodes)) for t, nodes in sorted(now)], left)
        assert verify(day, together).feasible
        saved = objective(inst, found.plan) - objective(day, together)
        assert saved == pytest.approx(sum(deal.worth for deal in found.deals), abs=1e-3)
    assert most > 1


def test_the_same_question_gets_the_same_answer() -> None:
    inst = tiny_day("plain", 5)
    plan = some_plan(inst, 5)
    consent = Consent(5.0, 5.0, 0.5)
    first, again = (
        BundleSearch(Compiled(inst), plan, consent=consent, seed=3).run(60) for _ in "ab"
    )
    assert first == again


def test_a_search_leaves_the_day_alone() -> None:
    inst = tiny_day("duty", 8)
    c = Compiled(inst)
    before = (list(c.e), list(c.l))
    BundleSearch(c, some_plan(inst, 8), consent=Consent(1.0, 1.0, 0.0)).run(60)
    assert (c.e, c.l) == before


def test_an_empty_day_has_no_deals() -> None:
    inst = tiny_day("plain", 1)
    found = BundleSearch(Compiled(inst), Solution([], set(range(inst.n_requests)))).run(10)
    assert found.deals == () and found.free == 0.0


def test_agreeing_changes_only_the_windows_asked_for() -> None:
    inst = tiny_day("plain", 2)
    ask = Ask(0, 2, (0.0, 0.0), (15.0, 75.0))
    day = agreed(inst, [ask])
    assert (day.nodes[2].earliest, day.nodes[2].latest) == (15.0, 75.0)
    assert day.nodes[:2] + day.nodes[3:] == inst.nodes[:2] + inst.nodes[3:]
    assert agreed(inst, []) == inst
