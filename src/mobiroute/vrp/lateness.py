"""How late a fixed stop sequence must run when its windows cannot all be met.

Soft time windows are the usual production answer to delays: allow lateness,
charge for it. The risk is that nobody sees how late the plan really is.
This module keeps windows hard in the plan and prices a delay explicitly:

* :func:`min_max_lateness` - the smallest ``delta`` such that opening every
  latest-start bound by ``delta`` makes the sequence schedulable. A uniform
  relaxation keeps the system a set of difference constraints, so each probe
  is one Bellman-Ford run and ``delta`` is found by bisection.
* :func:`min_total_lateness` - the schedule minimising the sum (optionally
  weighted) of minutes late over all stops, as a linear programme solved by
  GLOP. The constraint matrix is the incidence matrix of the constraint
  graph, so the dual is a min-cost flow and the LP optimum is exact, not an
  approximation.

Everything but the windows stays hard: ride limits, the shift cap and the
driver's break. A break can go to several places, so both functions take the
best of them. Under traffic a leg depends on its departure, but leaving later
never means arriving earlier: the least total comes from the earliest
departure that keeps the shift cap, and no programme is needed.

Both return ``None`` when no amount of lateness helps (a ride limit, the
shift cap or the driving limit is already violated by the legs themselves).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

from mobiroute.vrp import traffic
from mobiroute.vrp.model import Instance
from mobiroute.vrp.schedule import rest_places, route_arcs, shortest_paths


@dataclass(frozen=True, slots=True)
class LatePlan:
    """A schedule that may start stops after their windows close."""

    start_times: tuple[float, ...]
    lateness: tuple[float, ...]
    total: float
    worst: float
    late_stops: tuple[int, ...]
    #: Gaps of the driver's break, as in :class:`~mobiroute.vrp.schedule.RouteTiming`.
    rest_gap: int | None = None
    first_gap: int | None = None


def _under_traffic(
    inst: Instance, t: int, nodes: Sequence[int]
) -> tuple[list[float], list[float]] | None:
    """``(starts, minutes late)`` of the earliest schedule that keeps the shift cap.

    Every service start is a non-decreasing function of the departure, so no
    other schedule is less late at any stop.
    """
    vt = inst.vehicle_types[t]
    profile = inst.profiles[vt.profile]
    assert profile.speed is not None
    seq = [vt.start_depot, *nodes, vt.end_depot]
    e, s = [nd.earliest for nd in inst.nodes], [nd.service for nd in inst.nodes]
    cap = math.inf if vt.max_duration is None else vt.max_duration
    first = max(e[seq[0]], vt.shift_start)
    leave = traffic.first_within(profile.speed, seq, first, math.inf, cap, e, s, profile.time)
    if leave is None:
        return None
    starts = traffic.forward(profile.speed, seq, leave, e, s, profile.time)
    limits = [inst.nodes[node].latest for node in seq]
    limits[0] = min(limits[0], vt.shift_end)
    limits[-1] = min(limits[-1], vt.shift_end)
    return starts, [max(0.0, b - hi) for b, hi in zip(starts, limits, strict=True)]


def _feasible_with(
    inst: Instance,
    t: int,
    nodes: Sequence[int],
    delta: float,
    places: Sequence[tuple[int | None, int | None]],
) -> bool:
    for rest_gap, first_gap in places:
        z, arcs = route_arcs(inst, t, nodes, slack=delta, rest_gap=rest_gap, first_gap=first_gap)
        if shortest_paths(z + 1, arcs, z, to_root=True)[0] is not None:
            return True
    return False


def min_max_lateness(
    inst: Instance, t: int, nodes: Sequence[int], *, tol: float = 1e-4
) -> float | None:
    """Smallest uniform window extension that makes the sequence schedulable."""
    vt = inst.vehicle_types[t]
    if inst.profiles[vt.profile].speed is not None:
        run = _under_traffic(inst, t, nodes)
        return None if run is None else round(max(run[1]), 4)
    _driving, places, _excess = rest_places(inst, t, nodes)
    if not places:
        return None
    if _feasible_with(inst, t, nodes, 0.0, places):
        return 0.0
    # Start from the lateness of the as-early-as-possible schedule; ride or
    # shift limits may need more, so double until feasible or give up.
    time = inst.profiles[vt.profile].time
    seq = [vt.start_depot, *nodes, vt.end_depot]
    clock = max(inst.nodes[seq[0]].earliest, vt.shift_start)
    worst = 0.0
    for a, b in pairwise(seq):
        clock = max(clock + inst.nodes[a].service + time[a][b], inst.nodes[b].earliest)
        limit = min(inst.nodes[b].latest, vt.shift_end) if b == seq[-1] else inst.nodes[b].latest
        worst = max(worst, clock - limit)
    hi = max(1.0, worst + 1.0)
    while not _feasible_with(inst, t, nodes, hi, places):
        hi *= 2.0
        if hi > 1e7:
            return None
    lo = 0.0
    while hi - lo > tol:
        mid = 0.5 * (lo + hi)
        if _feasible_with(inst, t, nodes, mid, places):
            hi = mid
        else:
            lo = mid
    return round(hi, 4)


def min_total_lateness(
    inst: Instance,
    t: int,
    nodes: Sequence[int],
    *,
    weights: Mapping[int, float] | None = None,
) -> LatePlan | None:
    """Schedule with the least (weighted) total lateness; windows' opening stays hard."""
    vt = inst.vehicle_types[t]
    w = weights or {}
    seq = [vt.start_depot, *nodes, vt.end_depot]
    if inst.profiles[vt.profile].speed is not None:
        run = _under_traffic(inst, t, nodes)
        return None if run is None else _late_plan(seq, *run)
    best: tuple[float, LatePlan] | None = None
    for rest_gap, first_gap in rest_places(inst, t, nodes)[1]:
        found = _least_total(inst, t, nodes, w, rest_gap, first_gap)
        if found is not None and (best is None or found[0] < best[0] - 1e-9):
            best = found
    return None if best is None else best[1]


def _late_plan(
    seq: Sequence[int],
    starts: Sequence[float],
    late: Sequence[float],
    rest_gap: int | None = None,
    first_gap: int | None = None,
) -> LatePlan:
    values = tuple(round(x, 6) for x in late)
    return LatePlan(
        start_times=tuple(round(x, 6) for x in starts),
        lateness=values,
        total=round(sum(values), 6),
        worst=max(values),
        late_stops=tuple(seq[k] for k, v in enumerate(values) if v > 1e-6),
        rest_gap=rest_gap,
        first_gap=first_gap,
    )


def _least_total(
    inst: Instance,
    t: int,
    nodes: Sequence[int],
    w: Mapping[int, float],
    rest_gap: int | None,
    first_gap: int | None,
) -> tuple[float, LatePlan] | None:
    """``(weighted total, plan)`` with the driver's break in the given gaps."""
    from ortools.linear_solver import pywraplp

    solver = pywraplp.Solver.CreateSolver("GLOP")
    if solver is None:  # pragma: no cover - GLOP ships with OR-Tools
        raise RuntimeError("GLOP_UNAVAILABLE")
    vt = inst.vehicle_types[t]
    seq = [vt.start_depot, *nodes, vt.end_depot]
    z, arcs = route_arcs(inst, t, nodes, rest_gap=rest_gap, first_gap=first_gap)
    inf = solver.infinity()
    start = [solver.NumVar(-inf, inf, f"b{k}") for k in range(z)]
    late = [solver.NumVar(0.0, inf, f"late{k}") for k in range(z)]
    for arc in arcs:
        # B[head] - B[tail] <= weight, with the zero clock at z. A window's
        # closing is the only bound a late plan may break.
        if arc.tail == z:
            solver.Add(start[arc.head] - late[arc.head] <= arc.weight)
        elif arc.head == z:
            solver.Add(start[arc.tail] >= -arc.weight)
        else:
            solver.Add(start[arc.head] - start[arc.tail] <= arc.weight)
    goal = sum(w.get(seq[k], 1.0) * late[k] for k in range(z))
    solver.Minimize(goal)
    if solver.Solve() != solver.OPTIMAL:
        return None
    plan = _late_plan(
        seq,
        [b.solution_value() for b in start],
        [x.solution_value() for x in late],
        rest_gap,
        first_gap,
    )
    return solver.Objective().Value(), plan
