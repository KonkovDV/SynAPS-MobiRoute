"""The live state of a vehicle: what it carries, when it can leave, what a change costs.

Each test replays a small day on which the dispatcher used to give an answer
the independent verifier refuses, or keep a re-optimised plan that cost the
day more than the snapshot said it saved.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from mobiroute.vrp import realtime
from mobiroute.vrp.alns import SolveResult, search_objective
from mobiroute.vrp.generators import plant_day
from mobiroute.vrp.insertion import Compiled, RouteState, best_insertion
from mobiroute.vrp.model import (
    Instance,
    Node,
    Request,
    VehicleType,
    euclidean_matrix,
    single_profile,
)
from mobiroute.vrp.native import build_kernel
from mobiroute.vrp.realtime import Dispatcher, simulate
from mobiroute.vrp.solution import Route, Solution, evaluate
from mobiroute.vrp.verify import verify


def _day(
    name: str,
    points: list[tuple[float, float]],
    nodes: tuple[Node, ...],
    requests: tuple[Request, ...],
    types: tuple[VehicleType, ...],
) -> Instance:
    return Instance(name, nodes, requests, types, single_profile(euclidean_matrix(points)))


def _open_nodes(points: list[tuple[float, float]], service: float = 1.0) -> tuple[Node, ...]:
    """A depot at ``points[0]`` and a stop open all day at every other point."""
    depot = Node(0, 0.0, 1000.0, 0.0, *points[0])
    stops = [Node(k, 0.0, 1000.0, service, *xy) for k, xy in enumerate(points) if k]
    return (depot, *stops)


# -- what a vehicle carries where it is ----------------------------------------


def test_a_collection_on_board_keeps_its_room() -> None:
    # Capacity 2. Collection a (2 units) is picked up at 10 and rides to the
    # end depot, so b (2 units), called at 100, does not fit on the same van.
    pts = [(0.0, 0.0), (10.0, 0.0), (12.0, 0.0)]
    reqs = (
        Request("a", 1, None, (2.0,), release=0.0),
        Request("b", 2, None, (2.0,), release=100.0),
    )
    van = VehicleType("van", (2.0,), count=2)
    report = simulate(_day("collect", pts, _open_nodes(pts), reqs, (van,)), "insertion")
    assert report.verified, report.violations
    a, b = report.decisions
    assert a.accepted and b.accepted and a.vehicle != b.vehicle


def test_a_depot_delivery_needs_a_vehicle_still_at_the_depot() -> None:
    # Capacity 4. a and b (2 units each) are called at 0, while the van loads,
    # and share it. c is called at 100: the van has left with a and b, and
    # c's goods wait at the depot, so c needs another vehicle.
    pts = [(0.0, 0.0), (10.0, 0.0), (11.0, 0.0), (12.0, 0.0)]
    reqs = (
        Request("a", None, 1, (2.0,), release=0.0),
        Request("b", None, 2, (2.0,), release=0.0),
        Request("c", None, 3, (2.0,), release=100.0),
    )
    two = _day("depot", pts, _open_nodes(pts), reqs, (VehicleType("van", (4.0,), count=2),))
    report = simulate(two, "insertion")
    assert report.verified, report.violations
    a, b, c = report.decisions
    assert a.accepted and b.accepted and c.accepted
    assert a.vehicle == b.vehicle != c.vehicle

    one = _day("depot-one", pts, _open_nodes(pts), reqs, (VehicleType("van", (4.0,), count=1),))
    report = simulate(one, "insertion")
    assert report.verified, report.violations
    assert [d.accepted for d in report.decisions] == [True, True, False]
    assert "wait at the depot" in report.decisions[2].reason


def test_a_vehicle_still_loading_carries_new_goods_over_its_first_leg() -> None:
    # Capacity 3. a (2 units) is the van's first stop; b (2 units) is called
    # at the same minute. The van could still load b, but a and b together do
    # not fit on the leg from the depot to a, so b takes the second van.
    pts = [(0.0, 0.0), (10.0, 0.0), (20.0, 0.0)]
    reqs = (
        Request("a", None, 1, (2.0,), release=0.0),
        Request("b", None, 2, (2.0,), release=0.0),
    )
    van = VehicleType("van", (3.0,), count=2)
    report = simulate(_day("first-leg", pts, _open_nodes(pts), reqs, (van,)), "insertion")
    assert report.verified, report.violations
    a, b = report.decisions
    assert a.accepted and b.accepted and a.vehicle != b.vehicle


def test_the_snapshot_keeps_goods_on_board_with_their_vehicle() -> None:
    # At 15 van 0 is picking up collection a (2 of its 3 units, 10 min of
    # service from 10; a closes at 15, so it comes first). Depot delivery b,
    # loaded before the van left, is its next stop.
    pts = [(0.0, 0.0), (10.0, 0.0), (30.0, 0.0)]
    nodes = (
        Node(0, 0.0, 1000.0, 0.0, *pts[0]),
        Node(1, 0.0, 15.0, 10.0, *pts[1]),
        Node(2, 0.0, 1000.0, 1.0, *pts[2]),
    )
    reqs = (
        Request("a", 1, None, (2.0,), release=0.0),
        Request("b", None, 2, (1.0,), release=0.0),
    )
    inst = _day("snapshot", pts, nodes, reqs, (VehicleType("van", (3.0,), count=2),))
    d = Dispatcher(inst, policy="insertion+alns")
    assert d._insert(0, 0.0).accepted  # a: the van's first stop
    assert d._insert(1, 0.0).accepted  # b: loaded while the van is still at the depot
    assert d.units[0].plan == [1, 2]
    snap, plan, owners = d.snapshot(15.0)
    assert verify(snap, plan).feasible
    (kind, unit) = owners[0]
    assert (kind, unit) == (0, 0)
    # The collection rides to the end depot: one unit of room is left.
    assert snap.vehicle_types[0].capacity == pytest.approx((1.0,))
    # The depot delivery is on board, so it stays with its van.
    (on_board,) = (q for q in snap.requests if q.id == "b")
    assert on_board.pickup is None and "lock0" in on_board.skills


# -- a vehicle that has not driven off yet ---------------------------------------


def _loading_day(
    points: list[tuple[float, float]], requests: tuple[Request, ...], van: VehicleType
) -> Instance:
    """Loading at the depot takes 30 minutes; every stop is open all day."""
    nodes = (Node(0, 0.0, 1000.0, 30.0, *points[0]), *_open_nodes(points)[1:])
    return _day("loading", points, nodes, requests, (van,))


def test_the_first_stop_stays_open_while_the_vehicle_loads() -> None:
    # b is called at 10 and lies on the way to a. The van drives off at 30,
    # so b can still be its first stop: 40 km in all, not 60.
    pts = [(0.0, 0.0), (20.0, 0.0), (10.0, 0.0)]
    nodes = (
        Node(0, 0.0, 1000.0, 30.0, *pts[0]),
        Node(1, 0.0, 1000.0, 1.0, *pts[1]),
        Node(2, 0.0, 45.0, 1.0, *pts[2]),
    )
    reqs = (
        Request("a", None, 1, (1.0,), release=0.0),
        Request("b", None, 2, (1.0,), release=10.0),
    )
    d = Dispatcher(_day("on-the-way", pts, nodes, reqs, (VehicleType("van", (5.0,), count=1),)))
    report = d.run()
    assert report.verified, report.violations
    assert [x.accepted for x in report.decisions] == [True, True]
    assert d.units[0].plan == [2, 1]
    # Loading began at 0 for a and is not begun again for b.
    assert d.units[0].left == 0.0
    assert d.units[0].starts == [40.0, 51.0]


def test_a_vehicle_spared_before_it_leaves_is_idle_again() -> None:
    # Vans take 6. a (3) and c (2) share one, b (4) has another, and d (3)
    # fits with neither, so insertion opens a third van. All of them are
    # still loading: a with d and b with c need two vans only.
    pts = [(0.0, 0.0), (10.0, 0.0), (-10.0, 0.0), (11.0, 0.0), (0.0, 10.0)]
    sizes = (3.0, 4.0, 2.0, 3.0)
    reqs = tuple(
        Request(name, None, k + 1, (q,), release=float(k))
        for k, (name, q) in enumerate(zip("abcd", sizes, strict=True))
    )
    van = VehicleType("van", (6.0,), count=3, fixed_cost=100.0)
    d = Dispatcher(_loading_day(pts, reqs, van), policy="insertion+alns")
    for r in range(4):
        assert d._insert(r, float(r)).accepted
    assert sum(1 for u in d.units if u.plan) == 3
    d._reoptimize(4.0)
    (idle,) = (u for u in d.units if not u.plan)
    assert not idle.used and idle.left is None and idle.starts == [] and idle.rests == []
    report = d._report([])
    assert report.verified, report.violations
    assert report.kpi["vehicles_used"] == 2


# -- when a vehicle at the depot can leave ---------------------------------------


@pytest.mark.parametrize(
    ("latest", "cap", "promised"),
    [(50.0, None, 40.0), (20.0, None, None), (1000.0, 60.0, None)],
)
def test_a_vehicle_at_the_depot_loads_before_it_drives(
    latest: float, cap: float | None, promised: float | None
) -> None:
    # Depot service (loading) 30 min, then 10 min to the pickup: the pickup
    # starts at 40 at the earliest, as the verifier times it. A pickup due by
    # 20 is out of reach; a shift cap of 60 min is shorter than the 72 min
    # from the start of loading to the return (30 + 10 + 1 + 10 + 1 + 20).
    pts = [(0.0, 0.0), (10.0, 0.0), (20.0, 0.0)]
    nodes = (
        Node(0, 0.0, 1000.0, 30.0, *pts[0]),
        Node(1, 0.0, latest, 1.0, *pts[1]),
        Node(2, 0.0, 1000.0, 1.0, *pts[2]),
    )
    van = VehicleType("van", (5.0,), count=1, max_duration=cap)
    inst = _day("loading", pts, nodes, (Request("a", 1, 2, (1.0,)),), (van,))
    report = simulate(inst, "insertion")
    assert report.verified, report.violations
    (decision,) = report.decisions
    assert decision.pickup_start == (None if promised is None else pytest.approx(promised))
    if latest == 20.0:
        assert "20.0 min after its window closes" in decision.reason


# -- vehicles whose shift is over -------------------------------------------------


def _shift_over_day() -> Instance:
    """Two early units off duty at 120 and one late unit; b is called at 200."""
    pts = [(0.0, 0.0), (10.0, 0.0), (20.0, 0.0), (0.0, 10.0), (0.0, 20.0)]
    reqs = (
        Request("a", 1, 2, (1.0,), release=0.0),
        Request("b", 3, 4, (1.0,), release=200.0),
    )
    types = (
        VehicleType("early", (5.0,), count=2, shift_start=0.0, shift_end=120.0),
        VehicleType("late", (5.0,), count=1, shift_start=0.0, shift_end=1000.0),
    )
    return _day("shift-over", pts, _open_nodes(pts), reqs, types)


def test_a_unit_whose_shift_is_over_stays_out_of_reoptimisation() -> None:
    inst = _shift_over_day()
    report = simulate(inst, "insertion+alns", reoptimize_every=30.0)
    assert report.verified, report.violations
    assert [d.accepted for d in report.decisions] == [True, True]
    d = Dispatcher(inst, policy="insertion+alns")
    assert d._insert(0, 0.0).accepted
    snap, _plan, _owners = d.snapshot(200.0)
    assert "early-idle" not in {vt.id for vt in snap.vehicle_types}


def test_ortools_resolve_survives_a_shift_that_is_over() -> None:
    pytest.importorskip("ortools")
    report = simulate(_shift_over_day(), "ortools-resolve", ortools_time_limit=0.2)
    assert report.verified, report.violations
    assert [d.accepted for d in report.decisions] == [True, True]


# -- what a re-optimised plan really costs --------------------------------------


def _two_vans_in_service() -> Dispatcher:
    """Van A is idle at x=10 near the depot, van B loads at x=40 until 90.

    B still has the open order X (20 -> 21). The snapshot prices only what is
    left of each route and an empty one at nothing, so handing X to A looks
    10 cheaper (32 against 42). The day pays B's drive home from x=40 as well,
    and the change costs it 20 more (122 against 102).
    """
    pts = [(0.0, 0.0), (5.0, 0.0), (10.0, 0.0), (30.0, 0.0), (40.0, 0.0), (20.0, 0.0), (21.0, 0.0)]
    nodes = (
        Node(0, 0.0, 1000.0, 0.0, *pts[0]),
        Node(1, 0.0, 1000.0, 0.0, *pts[1]),
        Node(2, 0.0, 1000.0, 0.0, *pts[2]),
        Node(3, 0.0, 1000.0, 0.0, *pts[3]),
        Node(4, 0.0, 1000.0, 50.0, *pts[4]),
        Node(5, 0.0, 1000.0, 0.0, *pts[5]),
        Node(6, 0.0, 1000.0, 0.0, *pts[6]),
    )
    reqs = (
        Request("A1", 1, 2, (1.0,)),
        Request("B1", 3, 4, (1.0,)),
        Request("X", 5, 6, (1.0,)),
    )
    van = VehicleType("van", (5.0,), count=2)
    d = Dispatcher(_day("two-vans", pts, nodes, reqs, (van,)), policy="insertion+alns")
    a, b = d.units
    a.plan, a.starts, a.used, a.left = [1, 2], [5.0, 10.0], True, 0.0
    b.plan, b.starts, b.used, b.left = [3, 4, 5, 6], [30.0, 40.0, 110.0, 111.0], True, 0.0
    return d


def test_reoptimisation_keeps_a_plan_only_if_the_verified_day_is_cheaper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d = _two_vans_in_service()
    tau = 60.0
    before = d._live_cost()
    assert before == pytest.approx(102.0)
    snap, current, _owners = d.snapshot(tau)
    hand_over = Solution([Route(0, [5, 6])], set())  # X to van A, van B empty
    assert search_objective(snap, current) == pytest.approx(42.0)
    assert search_objective(snap, hand_over) == pytest.approx(32.0)

    def propose(inst: Instance, *_args: object, **_kwargs: object) -> SolveResult:
        # The search is not on trial here: it hands over X, the snapshot optimum.
        return SolveResult(
            inst.name,
            hand_over,
            verify(inst, hand_over),
            search_objective(inst, hand_over),
            0,
            0.0,
            "",
            0,
        )

    monkeypatch.setattr(realtime, "alns_solve", propose)
    plans = [list(u.plan) for u in d.units]
    d._reoptimize(tau)
    assert [list(u.plan) for u in d.units] == plans
    assert d._live_cost() == pytest.approx(before)
    assert d.reopt_gain == 0.0
    real = evaluate(d.inst, Solution([Route(0, [1, 2, 5, 6]), Route(0, [3, 4])], set())).total
    assert real == pytest.approx(122.0)


def test_reoptimisation_gain_is_the_verified_drop_of_the_day() -> None:
    probe: list[tuple[float, float, float]] = []

    class Probe(Dispatcher):
        def _reoptimize(self, tau: float) -> None:
            cost, gain = self._live_cost(), self.reopt_gain
            super()._reoptimize(tau)
            after = self._live_cost()
            assert cost is not None and after is not None
            probe.append((cost, after, self.reopt_gain - gain))

    d = Probe(plant_day(1, n_moves=60), policy="insertion+alns", alns_iterations=200)
    report = d.run()
    assert report.verified, report.violations
    assert probe and all(after <= cost + 1e-6 for cost, after, _ in probe)
    assert all(gain == pytest.approx(cost - after, abs=1e-6) for cost, after, gain in probe)
    assert report.kpi["reoptimize_gain"] == pytest.approx(sum(g for _, _, g in probe), abs=0.01)


def test_the_snapshot_prices_time_as_the_day_does() -> None:
    duty = replace(plant_day(1, n_moves=20), vehicle_penalty=250.0, time_cost="duty")
    d = Dispatcher(duty, policy="insertion+alns")
    first = min(range(duty.n_requests), key=lambda r: duty.requests[r].release)
    tau = duty.requests[first].release
    assert d._insert(first, tau).accepted
    snap, _plan, owners = d.snapshot(tau + 1.0)
    assert snap.time_cost == "duty"
    for (kind, ref), vt in zip(owners, snap.vehicle_types, strict=True):
        # A vehicle in service is used already; an idle one pays its opening
        # and the price per vehicle when the search sends it out.
        opening = 0.0 if kind == 0 else duty.vehicle_types[ref].fixed_cost + 250.0
        assert vt.fixed_cost == pytest.approx(opening)
    assert snap.vehicle_penalty == 0.0


# -- the first order on an empty vehicle ------------------------------------------


def test_the_first_order_on_an_empty_vehicle_pays_the_whole_route() -> None:
    # A van that starts at depot A (x=0) and ends at depot B (x=100). An unused
    # van costs nothing, so its first order pays all of A -> customer -> B.
    pts = [(0.0, 0.0), (100.0, 0.0), (10.0, 0.0)]
    nodes = tuple(Node(k, 0.0, 1000.0, 0.0, *xy) for k, xy in enumerate(pts))
    a_to_b = VehicleType("a-to-b", (5.0,), start_depot=0, end_depot=1, fixed_cost=10.0)
    inst = _day("two-depots", pts, nodes, (Request("o", None, 2, (1.0,)),), (a_to_b,))
    c = Compiled(inst)
    real = evaluate(inst, Solution([Route(0, [2])], set())).total
    assert real == pytest.approx(110.0)
    python = best_insertion(c, RouteState(c, 0, []), 0)
    assert python is not None and python[0] == pytest.approx(real)
    kernel = build_kernel(c)
    if kernel is not None:
        assert kernel.best_insertion(0, [], 0) == python

    # Live: the order goes to the van that comes home, not the one whose
    # drive across town to depot B used to count as a saving.
    pts2 = [(0.0, 0.0), (100.0, 0.0), (10.0, 0.0), (11.0, 0.0)]
    home = VehicleType("home", (5.0,), start_depot=0, end_depot=0)
    away = VehicleType("a-to-b", (5.0,), start_depot=0, end_depot=1)
    live = _day(
        "two-depots-live",
        pts2,
        tuple(Node(k, 0.0, 1000.0, 0.0, *xy) for k, xy in enumerate(pts2)),
        (Request("o", 2, 3, (1.0,)),),
        (home, away),
    )
    report = simulate(live, "insertion")
    assert report.verified, report.violations
    assert [t for t, _, _ in report.plans] == [0]
    assert report.kpi["cost"] == pytest.approx(22.0)
