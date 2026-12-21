"""Second trips of a vehicle: opened where they pay, dropped where they do not."""

from __future__ import annotations

import random

import pytest

from mobiroute.vrp.alns import Alns, AlnsConfig, solve
from mobiroute.vrp.generators import dc_day
from mobiroute.vrp.model import (
    Instance,
    Node,
    Request,
    VehicleType,
    add_reload_stops,
    euclidean_matrix,
    single_profile,
)
from mobiroute.vrp.solution import Route, Solution
from mobiroute.vrp.verify import verify


def _shuttle(
    sizes: list[float],
    *,
    trips: int = 2,
    price: float | None = None,
    vans: int = 1,
    day: float = 1000.0,
) -> Instance:
    """Vans with room for 5 and one order every 10 km along a road; loading takes 10 min."""
    points = [(0.0, 0.0), *((10.0 * (k + 1), 0.0) for k in range(len(sizes)))]
    nodes = [Node(k, 0.0, day, 0.0, x, y) for k, (x, y) in enumerate(points)]
    orders = [
        Request(f"o{k}", None, k + 1, (q,), penalty=price if k else None)
        for k, q in enumerate(sizes)
    ]
    van = VehicleType("van", (5.0,), count=vans)
    base = Instance(
        "shuttle",
        tuple(nodes),
        tuple(orders),
        (van,),
        single_profile(euclidean_matrix(points)),
    )
    return add_reload_stops(base, "van", trips, 10.0)


@pytest.mark.parametrize("backend", ["python", "auto"])
def test_the_only_van_comes_back_for_the_second_order(backend: str) -> None:
    inst = _shuttle([4.0, 4.0])
    run = solve(inst, AlnsConfig(iterations=30, seed=1, backend=backend))  # type: ignore[arg-type]
    assert run.verdict.feasible, run.verdict.violations
    assert not run.solution.unassigned
    assert run.objective == pytest.approx(20.0 + 40.0)


@pytest.mark.parametrize(("price", "served"), [(39.0, False), (41.0, True)])
def test_a_second_trip_is_opened_only_if_the_order_is_worth_it(price: float, served: bool) -> None:
    # The second order lies 20 km away: a trip of its own costs 40.
    run = solve(_shuttle([4.0, 4.0], price=price), AlnsConfig(iterations=30, seed=1))
    assert run.verdict.feasible
    assert (not run.solution.unassigned) == served
    assert run.objective == pytest.approx(20.0 + min(price, 40.0))


def test_empty_trips_are_offered_at_the_ends_and_between_trips() -> None:
    inst = _shuttle([2.0, 2.0, 2.0, 2.0], trips=6)
    reloads = inst.vehicle_types[0].reload_nodes
    trips = Alns(inst).trips
    plan = Solution([Route(0, [1, 2, reloads[0], 3, 4])], set())
    offered = trips.offer(plan, random.Random(1))
    (route,) = offered.routes
    assert "".join("-" if n in reloads else "o" for n in route.nodes) == "-oo--oo-"
    assert len(set(route.nodes)) == len(route.nodes)
    # Nothing was put on them, so they all go again.
    (tidied,) = trips.tidy(offered).routes
    assert "".join("-" if n in reloads else "o" for n in tidied.nodes) == "oo-oo"


def test_no_empty_trip_is_offered_where_the_day_has_no_room_for_it() -> None:
    # 20 min on the road and back at 25: loading again takes 10.
    inst = _shuttle([4.0], day=25.0, trips=2)
    plan = Solution([Route(0, [1])], set())
    assert Alns(inst).trips.offer(plan, random.Random(1)).as_lists() == plan.as_lists()


def test_two_trips_that_fit_into_one_become_one() -> None:
    inst = _shuttle([2.0, 2.0])
    (stop,) = inst.vehicle_types[0].reload_nodes[:1]
    trips = Alns(inst).trips
    assert trips.shorten(Solution([Route(0, [1, stop, 2])], set())).as_lists() == [(0, [1, 2])]
    full = _shuttle([4.0, 2.0])
    kept = Solution([Route(0, [1, stop, 2])], set())
    assert Alns(full).trips.shorten(kept).as_lists() == kept.as_lists()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_reload_stop_is_used_once_however_the_routes_are_joined(seed: int) -> None:
    # Joined routes used to be remembered with the reload stop they were
    # tried with, which another route could have taken since.
    inst = dc_day(seed, n_stores=40, trips=3, rests=False)
    for start in (1, 2):
        run = solve(inst, AlnsConfig(iterations=250, seed=start, merge_every=5))
        assert run.verdict.feasible, run.verdict.violations
        stops = {n for vt in inst.vehicle_types for n in vt.reload_nodes}
        used = [n for r in run.solution.routes for n in r.nodes if n in stops]
        assert used and len(used) == len(set(used))


def test_the_trips_of_a_day_are_checked_by_the_verifier() -> None:
    inst = _shuttle([4.0, 4.0, 4.0], trips=3)
    a, b = inst.vehicle_types[0].reload_nodes[:2]
    assert verify(inst, Solution([Route(0, [1, a, 2, b, 3])], set())).feasible
    assert not verify(inst, Solution([Route(0, [1, a, 2, a, 3])], set())).feasible
