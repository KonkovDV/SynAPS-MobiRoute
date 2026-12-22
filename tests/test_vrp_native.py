"""The Rust repair kernel reproduces the Python reference bit for bit."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from mobiroute.vrp import native
from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.bundles import BundleSearch, Terms
from mobiroute.vrp.consent import Consent
from mobiroute.vrp.generators import cargo_day, dc_day, random_instance
from mobiroute.vrp.insertion import (
    Compiled,
    RouteState,
    apply_insertion,
    best_insertion,
    exact_feasible,
    regret_repair,
)
from mobiroute.vrp.model import Instance
from mobiroute.vrp.promise import Ask
from mobiroute.vrp.solution import Solution
from tests.vrp_oracle import RULES, tiny_day

pytestmark = pytest.mark.skipif(not native.available(), reason="mobiroute_native not built")


def _random_partial(c: Compiled, rng: random.Random) -> Solution:
    sol = regret_repair(c, Solution([], set(range(c.inst.n_requests))), regret=2)
    drop = {r for r in range(c.inst.n_requests) if rng.random() < 0.4}
    from mobiroute.vrp.insertion import remove_requests

    return remove_requests(c, sol, drop)


def test_best_insertion_and_exact_check_match() -> None:
    compared = 0
    for seed in range(80):
        inst = random_instance(seed, n_requests=8, n_types=3, ride_share=0.5)
        c = Compiled(inst)
        kernel = native.build_kernel(c)
        rng = random.Random(seed)
        sol = _random_partial(c, rng)
        for route in sol.routes:
            state = RouteState(c, route.vehicle_type, route.nodes)
            assert kernel.exact_feasible_route(route.vehicle_type, route.nodes) == exact_feasible(
                c, route.vehicle_type, route.nodes
            )
            for r in sorted(sol.unassigned):
                py = best_insertion(c, state, r)
                rs = kernel.best_insertion(route.vehicle_type, route.nodes, r)
                assert py == rs, (seed, r, py, rs)
                compared += 1
                if py is not None:
                    trial = apply_insertion(c, route.nodes, r, py[1], py[2])
                    assert kernel.exact_feasible_route(route.vehicle_type, trial)
    assert compared > 200


@pytest.mark.parametrize("noise", [0.0, 0.05])
@pytest.mark.parametrize("regret", [1, 2, 3])
def test_regret_repair_matches(regret: int, noise: float) -> None:
    for seed in range(30):
        inst = random_instance(seed, n_requests=10, n_types=3)
        c = Compiled(inst)
        fast = native.native_repair(c)
        assert fast is not None
        rng = random.Random(seed)
        partial = _random_partial(c, rng)
        cap = None if seed % 3 else max(1, partial.vehicles_used())
        py = regret_repair(c, partial, regret=regret, noise=noise, seed=seed, max_vehicles=cap)
        rs = fast(partial, regret, noise, seed, cap)
        assert py.as_lists() == rs.as_lists(), seed
        assert py.unassigned == rs.unassigned, seed


def test_alns_trajectory_is_identical_on_both_backends() -> None:
    inst = cargo_day(3, n_orders=30)
    py = solve(inst, AlnsConfig(backend="python", iterations=60, seed=5, segment=20))
    rs = solve(inst, AlnsConfig(backend="native", iterations=60, seed=5, segment=20))
    assert rs.backend == "native" and py.backend == "python"
    assert py.solution.as_lists() == rs.solution.as_lists()
    assert py.objective == rs.objective
    assert [p.objective for p in py.trace] == [p.objective for p in rs.trace]


def test_kernel_rejects_malformed_input() -> None:
    inst = random_instance(1, n_requests=4)
    kernel = native.build_kernel(Compiled(inst))
    with pytest.raises(ValueError, match="VRP_KERNEL"):
        kernel.best_insertion(99, [], 0)
    with pytest.raises(ValueError, match="VRP_KERNEL"):
        kernel.repair([(0, [0])], [], 2, 0.0, 1)
    with pytest.raises(ValueError, match="VRP_KERNEL"):
        kernel.repair([], [999], 2, 0.0, 1)


def test_guided_ejection_step_matches() -> None:
    from mobiroute.vrp.alns import Alns

    checked = 0
    for seed in range(25):
        inst = random_instance(seed, n_requests=10, n_types=2, ride_share=0.4)
        py = Alns(inst, AlnsConfig(backend="python", seed=seed))
        rs = Alns(inst, AlnsConfig(backend="native", seed=seed))
        rng = random.Random(seed)
        partial = _random_partial(py.c, rng)
        penalty = [rng.randint(1, 4) for _ in range(inst.n_requests)]
        for v in sorted(partial.unassigned):
            a = py._eject_insert(partial, v, penalty)
            b = rs._eject_insert(partial, v, penalty)
            assert (a is None) == (b is None), (seed, v)
            if a is not None and b is not None:
                assert a.as_lists() == b.as_lists() and a.unassigned == b.unassigned, (seed, v)
                checked += 1
    assert checked > 20


def _ruled(seed: int) -> Instance:
    from dataclasses import replace

    from mobiroute.vrp.model import BreakRule, add_reload_stops

    base = random_instance(seed, n_requests=10, n_types=2, ride_share=0.3)
    rng = random.Random(seed)
    types = tuple(
        replace(vt, breaks=BreakRule(rng.uniform(60.0, 220.0), rng.uniform(10.0, 50.0)))
        for vt in base.vehicle_types
    )
    return add_reload_stops(replace(base, vehicle_types=types), types[0].id, 3, 10.0)


def test_rests_and_reloads_match_on_both_backends() -> None:
    from mobiroute.vrp.insertion import route_exact

    compared = 0
    for seed in range(40):
        inst = _ruled(seed)
        c = Compiled(inst)
        kernel = native.build_kernel(c)
        rng = random.Random(seed)
        sol = _random_partial(c, rng)
        stops = list(inst.vehicle_types[0].reload_nodes)
        for route in sol.routes:
            nodes = list(route.nodes)
            if route.vehicle_type == 0 and stops and len(nodes) > 1:
                nodes.insert(rng.randint(1, len(nodes) - 1), stops.pop())
            t = route.vehicle_type
            assert kernel.exact_feasible_route(t, nodes) == route_exact(c, t, nodes), seed
            state = RouteState(c, t, nodes)
            for r in sorted(sol.unassigned):
                py = best_insertion(c, state, r)
                rs = kernel.best_insertion(t, nodes, r)
                assert py == rs, (seed, r, py, rs)
                compared += 1
    assert compared > 150


def test_alns_trajectory_with_rests_and_trips_is_identical() -> None:
    inst = _ruled(7)
    py = solve(inst, AlnsConfig(backend="python", iterations=80, seed=2, segment=20))
    rs = solve(inst, AlnsConfig(backend="native", iterations=80, seed=2, segment=20))
    assert py.solution.as_lists() == rs.solution.as_lists()
    assert [p.objective for p in py.trace] == [p.objective for p in rs.trace]
    assert py.verdict.feasible


def _split(seed: int) -> Instance:
    """Rests that may be split 15 + 30, on a random rich instance with reloads."""
    from dataclasses import replace

    from mobiroute.vrp.model import BreakRule, add_reload_stops

    base = random_instance(seed, n_requests=10, n_types=2, ride_share=0.3)
    rng = random.Random(seed)
    types = tuple(
        replace(vt, breaks=BreakRule(rng.uniform(60.0, 200.0), 45.0, (15.0, 30.0)))
        for vt in base.vehicle_types
    )
    return add_reload_stops(replace(base, vehicle_types=types), types[0].id, 3, 10.0)


def _rush(seed: int) -> Instance:
    """Time-dependent travel (two rush hours) on a random instance without ride
    limits or rests, the combination the model admits, with a multi-trip type."""
    from mobiroute.vrp.model import SpeedProfile, add_reload_stops
    from mobiroute.vrp.traffic import with_traffic

    base = random_instance(seed, n_requests=10, n_types=2, ride_share=0.0)
    speed = SpeedProfile((0.0, 40.0, 110.0, 190.0), (1.0, 0.5, 1.0, 0.7))
    inst = with_traffic(base, speed)
    return add_reload_stops(inst, inst.vehicle_types[0].id, 2, 8.0)


@pytest.mark.parametrize("build", [_split, _rush], ids=["split-break", "traffic"])
def test_split_breaks_and_traffic_match_on_both_backends(build: object) -> None:
    from collections.abc import Callable

    from mobiroute.vrp.insertion import route_exact

    make: Callable[[int], Instance] = build  # type: ignore[assignment]
    compared = 0
    for seed in range(40):
        inst = make(seed)
        c = Compiled(inst)
        kernel = native.build_kernel(c)
        assert kernel is not None
        rng = random.Random(seed)
        sol = _random_partial(c, rng)
        for route in sol.routes:
            t, nodes = route.vehicle_type, list(route.nodes)
            assert kernel.exact_feasible_route(t, nodes) == route_exact(c, t, nodes), seed
            # Shuffled orders exercise the infeasible side of the exact check.
            shuffled = nodes[:]
            rng.shuffle(shuffled)
            pairs_ok = all(
                shuffled.index(c.pick[r]) < shuffled.index(c.deliv[r])
                for r in c.requests_of(shuffled)
                if c.pick[r] >= 0 and c.deliv[r] >= 0
            )
            if pairs_ok:
                assert kernel.exact_feasible_route(t, shuffled) == route_exact(c, t, shuffled)
            state = RouteState(c, t, nodes)
            for r in sorted(sol.unassigned):
                py = best_insertion(c, state, r)
                rs = kernel.best_insertion(t, nodes, r)
                assert py == rs, (seed, r, py, rs)
                compared += 1
    assert compared > 150


@pytest.mark.parametrize("build", [_split, _rush], ids=["split-break", "traffic"])
def test_alns_trajectory_with_split_breaks_and_traffic_is_identical(build: object) -> None:
    from collections.abc import Callable

    make: Callable[[int], Instance] = build  # type: ignore[assignment]
    inst = make(11)
    py = solve(inst, AlnsConfig(backend="python", iterations=80, seed=2, segment=20))
    rs = solve(inst, AlnsConfig(backend="native", iterations=80, seed=2, segment=20))
    assert rs.backend == "native" and py.backend == "python"
    assert py.solution.as_lists() == rs.solution.as_lists()
    assert [p.objective for p in py.trace] == [p.objective for p in rs.trace]
    assert py.verdict.feasible


def test_cargo_day_with_rush_hours_runs_on_the_kernel() -> None:
    from mobiroute.vrp.traffic import with_traffic

    inst = with_traffic(cargo_day(3, n_orders=30))
    py = solve(inst, AlnsConfig(backend="python", iterations=40, seed=5, segment=20))
    rs = solve(inst, AlnsConfig(backend="native", iterations=40, seed=5, segment=20))
    assert rs.backend == "native"
    assert py.solution.as_lists() == rs.solution.as_lists()
    assert py.objective == rs.objective and rs.verdict.feasible


def test_kernel_rejects_a_malformed_speed_profile() -> None:
    inst = random_instance(2, n_requests=4)
    c = Compiled(inst)
    module = native._module()
    assert module is not None
    kernel = native.build_kernel(c)
    assert kernel is not None
    args = list(native.kernel_args(c))
    args[-1] = [([0.0, 0.0], [1.0, 1.0])] + [None] * (c.n_types - 1)  # starts not increasing
    with pytest.raises(ValueError, match="VRP_KERNEL_SHAPE:speed"):
        module.VrpKernel(*args)


@pytest.mark.parametrize("rule", RULES)
def test_alns_runs_are_identical_under_every_rule(rule: str) -> None:
    for seed in range(12):
        inst = tiny_day(rule, seed)
        py = solve(inst, AlnsConfig(backend="python", iterations=40, seed=seed))
        rs = solve(inst, AlnsConfig(backend="auto", iterations=40, seed=seed))
        assert py.solution.as_lists() == rs.solution.as_lists(), inst.name
        assert py.objective == rs.objective, inst.name


def test_a_day_of_second_trips_is_the_same_on_both_backends() -> None:
    inst = dc_day(2, n_stores=16, trips=3, rests=False)
    py = solve(inst, AlnsConfig(backend="python", iterations=30, seed=3))
    rs = solve(inst, AlnsConfig(backend="native", iterations=30, seed=3))
    assert py.solution.as_lists() == rs.solution.as_lists()
    assert [p.objective for p in py.trace] == [p.objective for p in rs.trace]


@pytest.mark.parametrize("rule", [r for r in RULES if r not in ("traffic", "duty")])
def test_the_search_for_deals_is_identical_on_both_backends(rule: str) -> None:
    asked = 0
    for seed in range(12):
        inst = tiny_day(rule, seed)
        c = Compiled(inst)
        plan = regret_repair(c, Solution([], set(range(inst.n_requests))), noise=0.5, seed=seed)
        never = frozenset({seed % inst.n_requests} if seed % 3 == 0 else ())
        consent = Consent(per_ask=1.0, per_hour=5.0 * (seed % 2), call=0.1)
        fast, slow = (
            BundleSearch(c, plan, consent=consent, never=never, seed=seed) for _ in range(2)
        )
        assert fast.kernel is not None
        slow.kernel = None
        assert fast.run(30) == slow.run(30)
        # The same routes, found in the same order, at the same price.
        assert list(fast.pool.items()) == list(slow.pool.items())
        asked += sum(1 for column in fast.pool.values() if column.asks)
    assert asked or rule == "optional"  # there an order is left out before anybody is asked


@pytest.mark.parametrize(
    "inst",
    [
        cargo_day(2, n_orders=30),
        dc_day(1, n_stores=25, trips=2),
        random_instance(4, n_requests=20, n_types=3, ride_share=0.5),
    ],
    ids=["breaks", "trips", "rides"],
)
def test_the_search_for_deals_is_identical_on_a_whole_day(inst: Instance) -> None:
    c = Compiled(inst)
    plan = solve(inst, AlnsConfig(iterations=60, seed=1)).solution
    fast, slow = (BundleSearch(c, plan, seed=5) for _ in range(2))
    slow.kernel = None
    assert fast.run(90) == slow.run(90)
    assert list(fast.pool.items()) == list(slow.pool.items())


def test_kernel_rejects_a_malformed_exploration() -> None:
    inst = cargo_day(1, n_orders=8)
    c = Compiled(inst)
    kernel = native.build_kernel(c)
    search = BundleSearch(c, Solution([], set(range(8))))
    terms = search._terms()

    def explore(
        roads: list[tuple[int, list[int], list[Ask]]], left: list[int], terms: Terms
    ) -> object:
        return kernel.explore(roads, left, terms, 5, 1.0, 0.9, [1])

    first = c.deliv[0]
    bad = Ask(8, first, (0.0, 1.0), (2.0, 3.0))
    for roads, left, wrong, code in (
        ([(0, [first], [bad])], [], terms, "VRP_KERNEL_SHAPE:asks"),
        ([(0, [c.n], [])], [], terms, "VRP_KERNEL"),
        ([], [8], terms, "VRP_KERNEL_REQUEST_OUT_OF_RANGE"),
        ([], [0], replace(terms, penalty=[]), "VRP_KERNEL_SHAPE:orders"),
        ([], [0], replace(terms, near=[[9]] * 8), "VRP_KERNEL_REQUEST_OUT_OF_RANGE"),
        ([], [0], replace(terms, max_reloads=[]), "VRP_KERNEL_SHAPE:reloads"),
        ([], [0], replace(terms, grid=0.0), "VRP_KERNEL_SHAPE:hours"),
    ):
        with pytest.raises(ValueError, match=code):
            explore(roads, left, wrong)  # type: ignore[arg-type]
    assert explore([], list(range(8)), terms)
