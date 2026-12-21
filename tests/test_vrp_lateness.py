"""Least lateness of a fixed route against every place for the break and every departure."""

from __future__ import annotations

import itertools
import math
import random

import pytest

from mobiroute.vrp.lateness import min_max_lateness, min_total_lateness
from mobiroute.vrp.model import (
    BreakRule,
    Instance,
    Node,
    Profile,
    Request,
    SpeedProfile,
    VehicleType,
    euclidean_matrix,
)
from mobiroute.vrp.schedule import route_timing
from mobiroute.vrp.traffic import arrive


def _day(rng: random.Random, van: VehicleType, speed: SpeedProfile | None = None) -> Instance:
    """Four deliveries with short windows: a route over them in any order is late somewhere."""
    points = [(rng.uniform(0, 80), rng.uniform(0, 80)) for _ in range(5)]
    nodes = [Node(0, 0.0, 2000.0, rng.choice([0.0, 15.0]))]
    for k in range(1, 5):
        opens = rng.uniform(0.0, 200.0)
        nodes.append(Node(k, opens, opens + 20.0, rng.choice([0.0, 10.0])))
    road = euclidean_matrix(points)
    orders = tuple(Request(f"o{k}", None, k, (1.0,)) for k in range(1, 5))
    profiles = {"default": Profile("default", road, road, speed)}
    return Instance("late", tuple(nodes), orders, (van,), profiles)


def _breaks(rule: BreakRule, legs: list[float]) -> list[tuple[int, ...]]:
    """Gaps between two stops that may hold the break, or its two parts.

    The driver rests before the drive of the gap or on arrival, and drives at
    most the limit on either side. The first part of a split break may lie in
    any gap up to that of the second and does not start the count anew.
    """
    limit, total = rule.max_driving + 1e-9, sum(legs)
    driven = [sum(legs[:k]) for k in range(len(legs) + 1)]
    ok = [
        k
        for k in range(len(legs))
        if any(before <= limit and total - before <= limit for before in driven[k : k + 2])
    ]
    whole: list[tuple[int, ...]] = [(k,) for k in ok]
    return whole if rule.split is None else whole + [(first, k) for k in ok for first in range(k)]


def _late(inst: Instance, seq: list[int], leave: float, pauses: dict[int, float]) -> list[float]:
    """Minutes late at every stop, then the time of return, when no one waits without need."""
    speed = inst.profiles["default"].speed
    time = inst.profiles["default"].time
    clock, out = leave, []
    for k, (a, b) in enumerate(itertools.pairwise(seq)):
        clock += inst.nodes[a].service + pauses.get(k, 0.0)
        clock = clock + time[a][b] if speed is None else arrive(speed, clock, time[a][b])
        clock = max(clock, inst.nodes[b].earliest)
        out.append(max(0.0, clock - inst.nodes[b].latest))
    return [*out, clock]


@pytest.mark.parametrize("split", [None, (15.0, 30.0)])
def test_the_break_goes_where_it_makes_the_route_least_late(
    split: tuple[float, float] | None,
) -> None:
    compared = helped = 0
    for seed in range(120):
        rng = random.Random(seed)
        rule = BreakRule(rng.uniform(90.0, 160.0), 45.0, split)
        inst = _day(rng, VehicleType("van", (9.0,), breaks=rule))
        nodes = rng.sample(range(1, 5), 4)
        seq = [0, *nodes, 0]
        legs = [inst.profiles["default"].time[a][b] for a, b in itertools.pairwise(seq)]
        worst, total = min_max_lateness(inst, 0, nodes), min_total_lateness(inst, 0, nodes)
        if sum(legs) <= rule.max_driving:
            places: list[dict[int, float]] = [{}]
        else:
            places = []
            for held in _breaks(rule, legs):
                pause = dict.fromkeys(held, 0.0)
                parts = (45.0,) if len(held) == 1 else (15.0, 30.0)
                for k, minutes in zip(held, parts, strict=True):
                    pause[k] += minutes
                places.append(pause)
        if not places:
            assert worst is None and total is None, seed
            continue
        runs = [_late(inst, seq, 0.0, pause)[:-1] for pause in places]
        assert worst == pytest.approx(min(max(r) for r in runs), abs=2e-3), seed
        assert total is not None and worst is not None
        assert total.total == pytest.approx(min(sum(r) for r in runs), abs=1e-3), seed
        assert (worst < 1e-3) == route_timing(inst, 0, nodes).feasible, seed
        compared += 1
        helped += len({round(sum(r), 3) for r in runs}) > 1
    assert compared > 60 and helped > 15


def test_under_traffic_the_earliest_departure_within_the_cap_is_least_late() -> None:
    capped = 0
    for seed in range(120):
        rng = random.Random(seed)
        starts = (0.0, rng.uniform(40.0, 90.0), rng.uniform(120.0, 200.0))
        speed = SpeedProfile(starts, tuple(rng.uniform(0.4, 1.1) for _ in starts))
        cap = rng.uniform(180.0, 420.0) if rng.random() < 0.7 else None
        inst = _day(rng, VehicleType("van", (9.0,), max_duration=cap), speed)
        nodes = rng.sample(range(1, 5), 4)
        seq = [0, *nodes, 0]
        runs = []
        for k in range(1601):
            leave = 0.5 * k
            *late, back = _late(inst, seq, leave, {})
            if cap is None or back - leave <= cap:
                runs.append((sum(late), max(late), leave))
        plan = min_total_lateness(inst, 0, nodes)
        if not runs:
            continue
        total, worst, leave = min(runs)
        assert plan is not None, seed
        # The grid can only be later than the exact departure.
        assert plan.total <= total + 1e-6 and plan.total >= total - 4 * 0.5 / 0.3, seed
        assert min_max_lateness(inst, 0, nodes) == pytest.approx(plan.worst, abs=1e-3), seed
        assert plan.worst <= worst + 1e-6, seed
        capped += leave > 0.0
        assert math.isfinite(plan.total)
    assert capped > 10
