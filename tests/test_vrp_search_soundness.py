"""Search and exact solvers that disagreed with the verifier or with themselves.

Each test pins a defect found in review: local search timing routes without
the loading at the start depot, local search ranking moves by arc cost when
the shift is paid from departure to return, ALNS taking a polished plan as
its best although it was worse, the exact model and OR-Tools crashing on a
depot that never closes and refusing a day because an idle unit could not
keep its shift cap, seeds the Rust kernel cannot take, OR-Tools rounding
demand down, the exact model taking a delivery before its pickup, the
dual prices of a plan with a must-serve order left out not adding up, and
the regret repair giving the only room to an optional order.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from mobiroute.cli import main
from mobiroute.vrp.alns import Alns, AlnsConfig, solve
from mobiroute.vrp.exact import solve_exact
from mobiroute.vrp.generators import random_instance
from mobiroute.vrp.insertion import Compiled, regret_repair
from mobiroute.vrp.local_search import LocalSearch, applies
from mobiroute.vrp.model import (
    Instance,
    Node,
    Profile,
    Request,
    VehicleType,
    euclidean_matrix,
    single_profile,
)
from mobiroute.vrp.native import native_repair
from mobiroute.vrp.ortools_baseline import solve_ortools
from mobiroute.vrp.prices import shadow_prices
from mobiroute.vrp.setpart import RoutePool
from mobiroute.vrp.solution import Route, Solution
from mobiroute.vrp.verify import verify


def test_local_search_counts_the_loading_at_the_start_depot() -> None:
    # 30 minutes of loading: each order alone arrives by 50.6, inside its
    # window [0, 55]; together the second stop arrives at 60 in either order.
    # Without the loading the merged route looked on time (30.6) and local
    # search joined the two routes into a plan the verifier rejects.
    pts = [(0.0, 0.0), (20.0, 0.0), (20.0, 5.0)]
    nodes = (
        Node(0, 0.0, 1000.0, 30.0, *pts[0]),
        Node(1, 0.0, 55.0, 5.0, *pts[1]),
        Node(2, 0.0, 55.0, 5.0, *pts[2]),
    )
    reqs = (Request("a", None, 1, (1.0,)), Request("b", None, 2, (1.0,)))
    inst = Instance(
        "loading",
        nodes,
        reqs,
        (VehicleType("van", (10.0,), count=2),),
        single_profile(euclidean_matrix(pts)),
    )
    plan = Solution([Route(0, [1]), Route(0, [2])], set())
    assert verify(inst, plan).feasible
    out = LocalSearch(Compiled(inst)).improve(plan)
    assert verify(inst, out).feasible and out.as_lists() == [(0, [1]), (0, [2])]
    res = solve(inst, AlnsConfig(iterations=30, seed=0))
    assert res.verdict.feasible and res.verdict.complete


def _duty_day(seed: int) -> Instance:
    """Ten timed depot deliveries; the shift is paid from departure to return."""
    rng = random.Random(seed)
    pts = [(50.0, 50.0)] + [(rng.uniform(0, 100), rng.uniform(0, 100)) for _ in range(10)]
    nodes = [Node(0, 0.0, 2000.0, 0.0)]
    for k in range(1, 11):
        lo = rng.uniform(0, 600)
        nodes.append(Node(k, lo, lo + rng.uniform(10, 60), 5.0))
    reqs = tuple(Request(f"r{k}", None, k, (1.0,)) for k in range(1, 11))
    van = VehicleType("v", (100.0,), count=10, cost_per_distance=1.0, cost_per_time=5.0)
    profile = single_profile(euclidean_matrix(pts))
    return Instance(f"duty-{seed}", tuple(nodes), reqs, (van,), profile, time_cost="duty")


def test_local_search_stays_off_when_the_whole_shift_is_paid() -> None:
    # Arc cost misses the waiting a move adds; on seed 1 a descent by arc cost
    # raised the duty cost from 6699 to 7459.
    inst = _duty_day(1)
    c = Compiled(inst)
    assert not applies(c)
    plan = solve(inst, AlnsConfig(iterations=20, seed=1, local_search=False)).solution
    assert LocalSearch(c).improve(plan) is plan


def test_alns_never_returns_a_plan_worse_than_one_it_recorded() -> None:
    # Seed 1 with duty pricing: ALNS recorded 7459.20 and returned 7743.56,
    # because the polished plan became the best without a comparison.
    res = solve(_duty_day(1), AlnsConfig(iterations=50, seed=1))
    assert res.objective <= min(point.objective for point in res.trace) + 1e-9


class _PolishGivesBack(Alns):
    """A polishing step that drops a served order: worse by its must-serve price."""

    def __init__(self, inst: Instance, config: AlnsConfig) -> None:
        super().__init__(inst, config)
        self.polished = 0

    def _polish(self, sol: Solution) -> Solution:
        self.polished += 1
        if self.polished == 1:  # the start plan of solve()
            return super()._polish(sol)
        route = next(r for r in sol.routes if r.nodes)
        dropped = self.c.node_req[route.nodes[0]]
        rest = [n for n in route.nodes if self.c.node_req[n] != dropped]
        routes = [Route(r.vehicle_type, rest if r is route else list(r.nodes)) for r in sol.routes]
        return Solution(routes, set(sol.unassigned) | {dropped})


def test_a_polishing_step_cannot_make_the_best_plan_worse() -> None:
    inst = random_instance(3, n_requests=8, ride_share=0.0)
    search = _PolishGivesBack(inst, AlnsConfig(iterations=60, seed=1))
    res = search.solve()
    assert search.polished > 1  # the guard was reached
    assert not res.solution.unassigned and res.verdict.feasible
    assert res.objective <= min(point.objective for point in res.trace) + 1e-9


def test_exact_and_ortools_take_a_depot_that_never_closes() -> None:
    # Node.latest and shift_end default to inf; both solvers raised
    # OverflowError. The return (110) also lies past the last finite window
    # (100), so the horizon must hold it, not only the windows.
    pts = [(0.0, 0.0), (50.0, 0.0)]
    nodes = (Node(0, 0.0), Node(1, 0.0, 100.0, 10.0))
    inst = Instance(
        "open-depot",
        nodes,
        (Request("r0", None, 1, (1.0,)),),
        (VehicleType("v", (5.0,), count=1),),
        single_profile(euclidean_matrix(pts)),
    )
    exact = solve_exact(inst, time_limit=5.0, workers=1)
    assert exact.status == "OPTIMAL" and exact.verdict.feasible and exact.verdict.complete
    assert exact.verdict.cost.total == pytest.approx(100.0)
    baseline = solve_ortools(inst, time_limit=1.0)
    assert baseline.verdict.feasible and baseline.verdict.complete


def test_an_idle_unit_need_not_keep_its_shift_cap() -> None:
    # The second type's end yard opens 400 minutes after its start depot
    # closes and its cap is 300: it can never be used. The cap was posted for
    # the idle unit too, so the exact model said INFEASIBLE and OR-Tools
    # served nothing, although the first van serves the order.
    pts = [(0.0, 0.0), (10.0, 0.0), (0.0, 0.0)]
    nodes = (Node(0, 0.0, 100.0), Node(1, 0.0, 1000.0, 1.0), Node(2, 500.0, 1000.0))
    types = (
        VehicleType("van", (5.0,), count=1, start_depot=0, end_depot=0),
        VehicleType("late-yard", (5.0,), count=1, start_depot=0, end_depot=2, max_duration=300.0),
    )
    inst = Instance(
        "idle-unit",
        nodes,
        (Request("o", None, 1, (1.0,)),),
        types,
        single_profile(euclidean_matrix(pts)),
    )
    exact = solve_exact(inst, time_limit=5.0, workers=1)
    assert exact.status == "OPTIMAL" and exact.verdict.feasible and exact.verdict.complete
    assert exact.solution.as_lists() == [(0, [1])]
    baseline = solve_ortools(inst, time_limit=1.0)
    assert baseline.verdict.feasible and baseline.verdict.complete


@pytest.mark.parametrize("seed", [-1, 2**64, 1.5, True])
def test_seeds_the_kernel_cannot_take_are_refused(seed: object) -> None:
    # The Python reference masked -1 to 2**64 - 1 and ran; the Rust kernel
    # raised OverflowError on the same configuration.
    with pytest.raises(ValueError, match="ALNS_SEED_INVALID"):
        AlnsConfig(seed=seed)  # type: ignore[arg-type]
    # The whole unsigned range stays open.
    assert AlnsConfig(seed=2**64 - 1).seed == 2**64 - 1


def test_cli_refuses_a_negative_seed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["vrp-solve", "--generate", "plant", "--orders", "10", "--iterations", "1"]
    with pytest.raises(SystemExit) as stop:
        main([*argv, "--seed", "-1", "--out-dir", str(tmp_path / "out")])
    assert stop.value.code == 2
    assert "--seed" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_ortools_rounds_demand_up() -> None:
    # 1.004 rounded to the nearest hundredth is 1.00, so two such orders
    # "fitted" a van of 2.0 that cannot carry 2.008. Capacity is rounded
    # down; demand must go up for the solver's loads to hold in real numbers.
    pts = [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0)]
    nodes = tuple(Node(k, 0.0, 1000.0) for k in range(3))
    reqs = (Request("a", None, 1, (1.004,)), Request("b", None, 2, (1.004,)))
    inst = Instance(
        "demand",
        nodes,
        reqs,
        (VehicleType("van", (2.0,), count=1),),
        single_profile(euclidean_matrix(pts)),
    )
    run = solve_ortools(inst, time_limit=1.0)
    assert run.verdict.feasible and len(run.verdict.served) == 1


def test_exact_keeps_a_pickup_before_its_delivery_with_no_time_between() -> None:
    # Pickup 1 and delivery 2 are no minutes apart and need no service, so
    # time alone did not order them. Another order on board kept the load
    # non-negative, and CP-SAT called 0-2-1-3-0 (cost 7) OPTIMAL; the verifier
    # rejected it as DELIVERY_BEFORE_PICKUP. The best valid plan costs 25.
    time = ((0.0,) * 4,) * 4
    dist = (
        (0.0, 10.0, 1.0, 5.0),
        (10.0, 0.0, 0.0, 1.0),
        (10.0, 0.0, 0.0, 10.0),
        (5.0, 10.0, 10.0, 0.0),
    )
    nodes = tuple(Node(k, 0.0, 100.0) for k in range(4))
    reqs = (Request("pair", 1, 2, (1.0,)), Request("drop", None, 3, (1.0,)))
    inst = Instance(
        "precedence",
        nodes,
        reqs,
        (VehicleType("van", (2.0,), count=1),),
        {"default": Profile("default", time, dist)},
    )
    run = solve_exact(inst, time_limit=5.0, workers=1)
    assert run.status == "OPTIMAL" and run.verdict.feasible and run.verdict.complete
    assert run.verdict.cost.total == pytest.approx(25.0)


def test_prices_add_up_when_a_must_serve_order_is_left_out() -> None:
    # One van for two must-serve orders: the plan serves a (60) and leaves b
    # out at 1e9, and so does the LP over {a}, {b}. The optimal face was cut
    # at TIGHT * |dual value|, about 100 money units, so prices minus rents
    # fell 100 short of the LP value while the report called the plan tight.
    pts = [(0.0, 0.0), (30.0, 0.0), (-40.0, 0.0)]
    nodes = tuple(Node(k, 0.0, 1000.0, 0.0, x, y) for k, (x, y) in enumerate(pts))
    reqs = (Request("a", None, 1, (1.0,)), Request("b", None, 2, (1.0,)))
    inst = Instance(
        "face",
        nodes,
        reqs,
        (VehicleType("van", (1.0,), count=1),),
        single_profile(euclidean_matrix(pts)),
    )
    pool = RoutePool(Compiled(inst))
    pool.add_route(0, [2])
    prices = shadow_prices(pool, Solution([Route(0, [1])], {1}))
    assert prices.status == "OPTIMAL" and prices.lp_value is not None
    total = sum(o.price for o in prices.orders if o.price is not None)
    assert total - prices.rents == pytest.approx(prices.lp_value, abs=1e-3)


def test_a_plan_that_misses_the_lp_value_is_not_called_tight() -> None:
    # The plan runs a on the dear van (120) where the cheap one costs 60, and
    # no van can carry b (1e9 in both values). The tolerance of "tight" was
    # TIGHT * |plan value|, about 100 money units, so the 60 gap passed and the
    # report said the prices add up to a cost they miss by half.
    pts = [(0.0, 0.0), (30.0, 0.0), (-40.0, 0.0)]
    nodes = tuple(Node(k, 0.0, 1000.0, 0.0, x, y) for k, (x, y) in enumerate(pts))
    reqs = (Request("a", None, 1, (1.0,)), Request("b", None, 2, (5.0,)))
    types = (
        VehicleType("dear", (1.0,), count=1, cost_per_distance=2.0),
        VehicleType("cheap", (1.0,), count=1),
    )
    inst = Instance("tight", nodes, reqs, types, single_profile(euclidean_matrix(pts)))
    prices = shadow_prices(RoutePool(Compiled(inst)), Solution([Route(0, [1])], {1}))
    assert prices.status == "OPTIMAL" and prices.gap == pytest.approx(60.0)
    assert not prices.tight


def test_regret_repair_gives_the_only_room_to_a_must_serve_order() -> None:
    """One van carrying one order at a time, two must-serve orders and an optional one.

    Every order has a single option, so the old regret ranked them by cost
    alone: the optional order, the nearest, took the van and both must-serve
    orders stayed out (2e9 + 50). Leaving the optional order out costs only
    its penalty, so it now ranks last: one must-serve order goes out instead
    (1e9 + 560), on the Python reference and on the Rust kernel alike.
    """
    pts = [(0.0, 0.0), (30.0, 0.0), (-40.0, 0.0), (0.0, 25.0)]
    nodes = tuple(Node(k, 0.0, 1000.0, 0.0, x, y) for k, (x, y) in enumerate(pts))
    reqs = (
        Request("a", None, 1, (1.0,)),
        Request("b", None, 2, (1.0,)),
        Request("c", None, 3, (1.0,), penalty=500.0),
    )
    inst = Instance(
        "one-room",
        nodes,
        reqs,
        (VehicleType("van", (1.0,), count=1),),
        single_profile(euclidean_matrix(pts)),
    )
    c = Compiled(inst)
    empty = Solution([], {0, 1, 2})
    kernel = native_repair(c)
    for regret in (2, 3):
        plan = regret_repair(c, empty, regret=regret)
        assert plan.as_lists() == [(0, [1])] and plan.unassigned == {1, 2}
        if kernel is not None:
            assert kernel(empty, regret, 0.0, 0, None).as_lists() == plan.as_lists()
    res = solve(inst, AlnsConfig(iterations=50, seed=1))
    assert res.solution.unassigned == {1, 2}
    assert res.verdict.cost.total == pytest.approx(60.0)
    assert res.objective == pytest.approx(1e9 + 560.0)
