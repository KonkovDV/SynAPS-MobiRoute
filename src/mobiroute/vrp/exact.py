"""Exact CP-SAT model of the rich VRP for small instances.

One ``AddCircuit`` per vehicle unit (Laborie & Rogerie's optional-node
circuit): a self-loop on a node means the unit skips it, a self-loop on the
depot means the unit stays home. Because every unit has its own circuit,
heterogeneous capacity, cost, skills, travel profile and shift are plain
per-unit data. Time and load propagate along chosen arcs; pickup before
delivery, ride limits and the shift cap are linear constraints guarded by
the visit literal. Identical units of one type are ordered (a unit is used
only if the previous one is) to break symmetry.

Times are scaled to integers and travel is rounded *up*, and a delivery
starts at least one grid step after its pickup (time alone orders the two
stops, also when no service or leg lies between them), so every model
solution is feasible in real numbers; ``OPTIMAL`` means optimal for that
conservative integer model. The plan's real cost always comes from
:func:`mobiroute.vrp.verify.verify`.

Two settings come from the SynAPS scheduling core. ``hint`` warm-starts the
search with a known plan (usually the ALNS one): its routes are given to the
first units of their type, and CP-SAT starts from that assignment instead of
from nothing, so the incumbent is there at once and the search works on the
bound. ``deterministic`` makes a run reproducible: with a wall-clock limit
the result depends on the machine and its load, so the binding stop becomes
CP-SAT's deterministic time (half of ``time_limit``), the wall clock is only
a safety at twice the limit, and several workers share one interleaved,
deterministic search. ``ExactRun.reproducible`` says whether the
deterministic stop, not the safety, ended the run.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from mobiroute.vrp.model import Instance
from mobiroute.vrp.solution import MUST_SERVE_PENALTY, Route, Solution
from mobiroute.vrp.verify import Verdict, verify

#: Share of ``time_limit`` given as deterministic time in a deterministic run.
DETERMINISTIC_FRACTION = 0.5
#: Wall-clock safety of a deterministic run, as a multiple of ``time_limit``.
WALL_SAFETY = 2.0


def open_day_horizon(inst: Instance, up: Callable[[float], int]) -> int | None:
    """Grid time by which every feasible route can be back, if some depot never closes.

    ``up`` puts minutes on the solver's grid, rounding up as the models round
    window openings and legs. ``None`` when the start and end depot of every
    type with units close (a window or the shift end): the latest finite
    bound is then a horizon. Otherwise a route may come back after every
    finite window. In the earliest schedule of a feasible route every time
    is a window opening plus services and legs that follow it, each at most
    once (the shift cap and ride limits can only subtract), so it ends by
    the latest opening plus, over all nodes, the service and the longest
    leg out of the node.
    """
    if all(
        math.isfinite(min(inst.nodes[depot].latest, vt.shift_end))
        for vt in inst.vehicle_types
        if vt.count > 0
        for depot in (vt.start_depot, vt.end_depot)
    ):
        return None
    opening = max(
        [nd.earliest for nd in inst.nodes] + [vt.shift_start for vt in inst.vehicle_types]
    )
    profiles = list(inst.profiles.values())
    return up(opening) + sum(
        up(nd.service + max(max(p.time[k]) for p in profiles)) for k, nd in enumerate(inst.nodes)
    )


def quickest_gaps(inst: Instance, vehicle_type: int) -> dict[tuple[int, int], float]:
    """Least minutes from the start of a pickup to the start of its delivery, per pair.

    The direct leg is not a lower bound on a road matrix: a detour over a
    third stop can be quicker, service included. The value is therefore the
    shortest path over the service nodes with ``service + travel`` on every
    arc (Floyd-Warshall). Where the direct leg is the quickest way, as in any
    matrix with the triangle inequality, its value is returned untouched.
    """
    time = inst.profile_of(vehicle_type).time
    nodes = [n for req in inst.requests for n in req.nodes]
    least = {a: {b: inst.nodes[a].service + time[a][b] for b in nodes} for a in nodes}
    for via in nodes:
        onward = least[via]
        for a in nodes:
            row = least[a]
            head = row[via]
            for b in nodes:
                if head + onward[b] < row[b] - 1e-9:
                    row[b] = head + onward[b]
    return {
        (req.pickup, req.delivery): least[req.pickup][req.delivery]
        for req in inst.requests
        if req.pickup is not None and req.delivery is not None
    }


@dataclass(frozen=True, slots=True)
class ExactRun:
    solution: Solution
    verdict: Verdict
    status: str
    model_objective: float | None
    model_bound: float | None
    seconds: float
    units: int
    arcs: int
    #: Boolean literals set from ``hint`` (0: no warm start).
    hinted: int = 0
    #: ``True`` if a deterministic run ended by the deterministic stop or a
    #: proof; ``False`` if the wall-clock safety cut it, or the run was not
    #: deterministic.
    reproducible: bool = False


def solve_exact(
    inst: Instance,
    *,
    time_limit: float = 30.0,
    workers: int = 8,
    scale: int = 100,
    max_units_per_type: int | None = None,
    hint: Solution | None = None,
    deterministic: bool = False,
) -> ExactRun:
    from ortools.sat.python import cp_model

    inst.require_core_model("EXACT")
    if inst.time_cost != "operating":
        # The model prices driving and service on the arcs; a shift paid from
        # departure to return (waiting included) is another objective, and an
        # "OPTIMAL" for the wrong objective would be a false claim.
        raise ValueError("EXACT_DUTY_TIME_COST_UNSUPPORTED")
    n_req = inst.n_requests
    dims = len(inst.dimensions)
    units: list[int] = []
    for t, vt in enumerate(inst.vehicle_types):
        cap_units = min(vt.count, max(1, n_req))
        if max_units_per_type is not None:
            cap_units = min(cap_units, max_units_per_type)
        units += [t] * cap_units
    service_nodes = [n for r in inst.requests for n in r.nodes]
    model: Any = cp_model.CpModel()
    visit: dict[tuple[int, int], Any] = {}
    used: list[Any] = []
    arcs_total = 0
    objective_terms: list[Any] = []
    starts: list[Any] = []

    def up(x: float) -> int:
        return math.ceil(x * scale - 1e-9)

    def down(x: float) -> int:
        return math.floor(x * scale + 1e-9)

    finite = [nd.latest for nd in inst.nodes if math.isfinite(nd.latest)]
    finite += [vt.shift_end for vt in inst.vehicle_types if math.isfinite(vt.shift_end)]
    horizon = down(max(finite)) if finite else 0
    bound = open_day_horizon(inst, up)
    if bound is not None:
        # A unit may return after every finite window: the horizon must hold
        # its return, or a feasible day would read as infeasible. The grid
        # step between a pickup and its delivery (below) adds one per order.
        horizon = max(horizon, bound + n_req)

    def cap(x: float) -> int:
        """Latest grid time at or before ``x`` within the horizon; ``x`` may be infinite."""
        return min(horizon, down(x)) if math.isfinite(x) else horizon

    succ: dict[int, dict[tuple[int, int], Any]] = {}
    quickest = {t: quickest_gaps(inst, t) for t in set(units)}
    for k, t in enumerate(units):
        vt = inst.vehicle_types[t]
        prof = inst.profiles[vt.profile]
        allowed = [
            n
            for n in service_nodes
            if inst.requests[inst.request_of(n)].skills <= vt.skills
            and all(
                q <= c + 1e-9
                for q, c in zip(inst.requests[inst.request_of(n)].demand, vt.capacity, strict=True)
            )
        ]
        # Local circuit: 0 is the depot (start for outgoing arcs, end for incoming).
        local = [-1, *allowed]
        arcs: list[tuple[int, int, Any]] = []
        lits: dict[tuple[int, int], Any] = {}
        u_used = model.new_bool_var(f"used{k}")
        used.append(u_used)
        arcs.append((0, 0, ~u_used))
        start_hi = cap(min(inst.nodes[vt.start_depot].latest, vt.shift_end))
        end_lo = up(inst.nodes[vt.end_depot].earliest)
        t_start = model.new_int_var(
            up(max(inst.nodes[vt.start_depot].earliest, vt.shift_start)), start_hi, f"ts{k}"
        )
        t_end = model.new_int_var(
            end_lo, cap(min(inst.nodes[vt.end_depot].latest, vt.shift_end)), f"te{k}"
        )
        starts.append(t_start)
        times: dict[int, Any] = {}
        loads: dict[int, list[Any]] = {}
        for a, node in enumerate(local):
            if a == 0:
                continue
            nd = inst.nodes[node]
            v_lit = model.new_bool_var(f"v{k}_{node}")
            visit[(k, node)] = v_lit
            arcs.append((a, a, ~v_lit))
            model.add_implication(v_lit, u_used)
            lo = up(nd.earliest)
            hi = cap(nd.latest)
            if hi < lo:
                # No grid point lies in the window (it is narrower than one
                # step, or opens after the horizon): on this grid the unit
                # cannot serve the node. Clamping the domain instead would
                # let the model visit outside the window.
                model.add(v_lit == 0)
                hi = lo
            times[node] = model.new_int_var(lo, hi, f"t{k}_{node}")
            loads[node] = [
                model.new_int_var(0, down(vt.capacity[d]), f"q{k}_{node}_{d}") for d in range(dims)
            ]
        start_load = [
            sum(
                up(inst.requests[inst.request_of(n)].demand[d]) * visit[(k, n)]
                for n in allowed
                if inst.requests[inst.request_of(n)].pickup is None
            )
            for d in range(dims)
        ]

        def delta(node: int, d: int) -> int:
            req = inst.requests[inst.request_of(node)]
            q = up(req.demand[d])
            return q if node == req.pickup else -q

        for a, na in enumerate(local):
            for b, nb in enumerate(local):
                if a == b:
                    continue
                src = vt.start_depot if a == 0 else na
                dst = vt.end_depot if b == 0 else nb
                if a == 0 and b == 0:
                    continue
                lit = model.new_bool_var(f"x{k}_{a}_{b}")
                arcs.append((a, b, lit))
                lits[(a, b)] = lit
                gap = up(inst.nodes[src].service + prof.time[src][dst])
                tail_time = t_start if a == 0 else times[na]
                head_time = t_end if b == 0 else times[nb]
                model.add(head_time >= tail_time + gap).only_enforce_if(lit)
                if b != 0:
                    for d in range(dims):
                        base = start_load[d] if a == 0 else loads[na][d]
                        model.add(loads[nb][d] == base + delta(nb, d)).only_enforce_if(lit)
                arc_cost = vt.cost_per_distance * prof.distance[src][dst] + vt.cost_per_time * (
                    prof.time[src][dst] + (inst.nodes[dst].service if b != 0 else 0.0)
                )
                objective_terms.append(round(arc_cost * scale) * lit)
        model.add_circuit(arcs)
        arcs_total += len(arcs)
        succ[k] = lits
        for d in range(dims):
            model.add(start_load[d] <= down(vt.capacity[d]))
        if vt.max_duration is not None:
            longest = down(vt.max_duration)
            shift_cap = model.add(t_end - t_start <= longest)
            if end_lo - start_hi > longest:
                # An idle unit has no shift, but its depot times stay in their
                # windows: when even the closest pair breaks the cap (the end
                # depot opens too late, say) the cap would make the whole
                # model infeasible, so it binds only a used unit. Elsewhere
                # the plain constraint is the same model, and an unchanged
                # model keeps the deterministic studies repeatable.
                shift_cap.only_enforce_if(u_used)
        for req in inst.requests:
            if not req.is_pair:
                continue
            assert req.pickup is not None and req.delivery is not None
            if (k, req.pickup) not in visit:
                continue
            vp, vd = visit[(k, req.pickup)], visit[(k, req.delivery)]
            model.add(vp == vd)
            # Other stops may lie between the two, and on a road matrix a way
            # through one of them can be quicker than the direct leg.
            gap = up(quickest[t][(req.pickup, req.delivery)])
            # Time alone puts the pickup first. With no service and no leg
            # between the two stops (gap 0) the circuit could take the delivery
            # first at the same minute, so a pair gets at least one grid step.
            gap = max(gap, 1)
            model.add(times[req.delivery] >= times[req.pickup] + gap).only_enforce_if(vp)
            if req.max_ride is not None:
                # B[d] - (B[p] + s_p) <= L, i.e. B[d] - B[p] <= L + s_p.
                limit = down(req.max_ride + inst.nodes[req.pickup].service)
                model.add(times[req.delivery] - times[req.pickup] <= limit).only_enforce_if(vp)
        objective_terms.append(round((vt.fixed_cost + inst.vehicle_penalty) * scale) * u_used)
    # Symmetry: identical units of one type are used in order.
    for k in range(1, len(units)):
        if units[k] == units[k - 1]:
            model.add_implication(used[k], used[k - 1])
    for r, req in enumerate(inst.requests):
        first = req.nodes[0]
        lits_r = [visit[(k, first)] for k in range(len(units)) if (k, first) in visit]
        served = sum(lits_r) if lits_r else 0
        if req.penalty is None:
            model.add(served == 1)
        else:
            model.add(served <= 1)
            miss = model.new_bool_var(f"miss{r}")
            model.add(served + miss == 1)
            objective_terms.append(round(min(req.penalty, MUST_SERVE_PENALTY) * scale) * miss)
    model.minimize(sum(objective_terms))
    hinted = 0 if hint is None else _add_hint(model, inst, hint, units, used, visit, succ)
    solver: Any = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit)
    solver.parameters.num_workers = int(workers)
    solver.parameters.random_seed = 0
    if deterministic:
        solver.parameters.max_deterministic_time = float(time_limit) * DETERMINISTIC_FRACTION
        solver.parameters.max_time_in_seconds = float(time_limit) * WALL_SAFETY
        if workers > 1:
            # One interleaved search shared by the workers. The batch size must
            # be set: with the default, OR-Tools 9.15 gave another plan on 2 of
            # 8 identical runs; with an explicit size, 19 of 19 runs agreed,
            # four processes at a time included.
            solver.parameters.interleave_search = True
            solver.parameters.interleave_batch_size = int(workers)
    began = time.perf_counter()
    status = solver.solve(model)
    elapsed = time.perf_counter() - began
    proved = status in (cp_model.OPTIMAL, cp_model.INFEASIBLE)
    reproducible = deterministic and (proved or elapsed < float(time_limit) * WALL_SAFETY * 0.95)
    routes: list[Route] = []
    objective = bound = None
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        objective = solver.objective_value / scale
        bound = solver.best_objective_bound / scale
        for k, t in enumerate(units):
            if not solver.value(used[k]):
                continue
            nxt = {a: b for (a, b), lit in succ[k].items() if solver.value(lit)}
            vt = inst.vehicle_types[t]
            allowed_local = [-1] + [n for n in service_nodes if (k, n) in visit]
            nodes: list[int] = []
            cur = nxt.get(0)
            while cur is not None and cur != 0 and len(nodes) <= len(service_nodes):
                nodes.append(allowed_local[cur])
                cur = nxt.get(cur)
            if nodes:
                routes.append(Route(t, nodes))
            del vt
    served = {inst.request_of(n) for r in routes for n in r.nodes}
    sol = Solution(routes, set(range(n_req)) - served)
    return ExactRun(
        solution=sol,
        verdict=verify(inst, sol),
        status=str(solver.status_name(status)),
        model_objective=objective,
        model_bound=bound,
        seconds=round(elapsed, 3),
        units=len(units),
        arcs=arcs_total,
        hinted=hinted,
        reproducible=reproducible,
    )


def _add_hint(
    model: Any,
    inst: Instance,
    hint: Solution,
    units: list[int],
    used: list[Any],
    visit: dict[tuple[int, int], Any],
    succ: dict[int, dict[tuple[int, int], Any]],
) -> int:
    """Hint the unit, visit and arc literals of ``hint``; return how many.

    Routes go to the first free units of their type, which agrees with the
    symmetry cut (identical units are used in order). A route the model
    cannot hold (no unit left, a node the unit may not visit) is left out:
    a partial hint still guides the first descent, and CP-SAT completes it.
    """
    free: dict[int, list[int]] = {}
    for k, t in enumerate(units):
        free.setdefault(t, []).append(k)
    route_of: dict[int, list[int]] = {}
    for route in hint.routes:
        if not route.nodes or not free.get(route.vehicle_type):
            continue
        k = free[route.vehicle_type][0]
        if all((k, n) in visit for n in route.nodes):
            free[route.vehicle_type].pop(0)
            route_of[k] = list(route.nodes)
    # Unit k's circuit numbers its nodes 1, 2, ... in the order they were
    # added to ``visit``; 0 is the depot.
    local: dict[int, dict[int, int]] = {}
    for kk, node in visit:
        positions = local.setdefault(kk, {})
        positions[node] = len(positions) + 1
    count = 0
    for k in range(len(units)):
        nodes = route_of.get(k, [])
        model.add_hint(used[k], 1 if nodes else 0)
        count += 1
        for node in local.get(k, {}):
            model.add_hint(visit[(k, node)], 1 if node in nodes else 0)
            count += 1
        path = [0, *(local[k][n] for n in nodes), 0] if nodes else []
        chosen = set(pairwise(path))
        for arc, lit in succ[k].items():
            model.add_hint(lit, 1 if arc in chosen else 0)
            count += 1
    return count


#: ALNS searches the exact mode takes its start from. On the 14-order days of
#: ``docs/benchmarks/warm-start.md`` one search ends at the best known plan in
#: 78% of runs and was once 30% dearer; the best of four in 88%, never more
#: than 2% dearer.
START_RUNS = 4


@dataclass(frozen=True, slots=True)
class ExactMode:
    """The plan ``solve_exact_mode`` kept, its verdict and where it came from."""

    solution: Solution
    verdict: Verdict
    #: ``"warm"`` or ``"cold"``: a CP-SAT run; ``"alns"``: the ALNS start,
    #: which CP-SAT did not beat; ``"none"``: no run gave a feasible plan, and
    #: the last CP-SAT run's plan is returned with its verdict.
    source: str
    #: CP-SAT status of the kept run, or of the last run for ``"alns"`` and
    #: ``"none"``.
    status: str
    #: CP-SAT runs made: one when the warm run proves the optimum, else two.
    runs: int

    def label(self, lang: str = "en") -> str:
        """Where the plan came from, in Russian (``"ru"``) or English."""
        ru = lang == "ru"
        if self.source == "alns":
            return "план ALNS, CP-SAT лучше не нашёл" if ru else "ALNS plan, CP-SAT found no better"
        if self.source == "warm":
            return f"CP-SAT {self.status}, " + ("тёплый старт" if ru else "warm start")
        if self.source == "cold":
            return f"CP-SAT {self.status}, " + ("холодный старт" if ru else "cold start")
        return f"CP-SAT {self.status}"


def solve_exact_mode(
    inst: Instance,
    *,
    time_limit: float = 60.0,
    iterations: int | None = None,
    seed: int = 1,
    start_time_limit: float | None = None,
) -> ExactMode:
    """The exact mode of ``vrp-solve``, ``vrp-compare`` and the HTTP service.

    As in the SynAPS core: ALNS gives CP-SAT a plan to start from, and that
    plan stays among the candidates, so by the search objective the answer is
    never worse than the heuristic one. The start is the best of
    ``START_RUNS`` searches of ``iterations`` each (default 2000) with seeds
    from ``seed`` on: on a small day a search takes a fraction of a second,
    and now and then one settles far from the best plan. A cold run gets the
    other half of ``time_limit`` when the warm run does not prove the optimum,
    because a hint can also hold the search near itself. Both runs are
    deterministic: the same input gives the same plan on any machine. The plan
    with the lowest search objective among the verified ones is kept.

    ``start_time_limit`` also stops the ALNS start at that many seconds,
    shared by its searches: a safety for a service that takes ``iterations``
    from its clients. A search that comes near its share cools faster, and
    then its plan depends on the machine's speed; without it the whole mode
    repeats on any machine.

    Rules the CP-SAT model leaves out are refused with a code before any
    search (see :mod:`mobiroute.vrp.method` for the choice that avoids them).
    """
    from mobiroute.vrp.alns import AlnsConfig, search_objective, solve

    inst.require_core_model("EXACT")
    if inst.time_cost != "operating":
        raise ValueError("EXACT_DUTY_TIME_COST_UNSUPPORTED")
    budget = time_limit / 2
    share = None if start_time_limit is None else start_time_limit / START_RUNS
    starts = [
        solve(
            inst,
            AlnsConfig(
                iterations=2000 if iterations is None else iterations,
                time_limit=share,
                seed=(seed + k) % 2**64,
            ),
        )
        for k in range(START_RUNS)
    ]
    start = min(
        starts,
        key=lambda run: (not run.verdict.feasible, search_objective(inst, run.solution)),
    )
    hint = start.solution if start.verdict.feasible else None
    runs = [("warm", solve_exact(inst, time_limit=budget, hint=hint, deterministic=True))]
    if runs[0][1].status != "OPTIMAL":
        runs.append(("cold", solve_exact(inst, time_limit=budget, deterministic=True)))
    last = runs[-1][1]
    options = [
        (
            search_objective(inst, ex.solution),
            ExactMode(ex.solution, ex.verdict, name, ex.status, len(runs)),
        )
        for name, ex in runs
        if ex.verdict.feasible
    ]
    if start.verdict.feasible:
        options.append(
            (
                search_objective(inst, start.solution),
                ExactMode(start.solution, start.verdict, "alns", last.status, len(runs)),
            )
        )
    if options:
        # ``min`` keeps the first of equal objectives: a CP-SAT plan before the
        # ALNS start, as the CLI always did.
        return min(options, key=lambda o: o[0])[1]
    return ExactMode(last.solution, last.verdict, "none", last.status, len(runs))
