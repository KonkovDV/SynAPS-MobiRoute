"""Tiny days solved to the end: ALNS and the exact model against every plan there is.

Each rule of the model gets its own class of random days (:mod:`tests.vrp_oracle`).
A plan below the best one breaks a rule, a plan above it is a gap in the
search. Both have happened: returns to the depot the repair never opened,
orders refused one at a time where only two together paid off, routes left
illegal by a removal on a road matrix, a proof the exact model gave on a
matrix where a detour is quicker than the direct leg.
"""

from __future__ import annotations

import pytest

from mobiroute.vrp.alns import AlnsConfig, search_objective, solve
from mobiroute.vrp.exact import solve_exact
from mobiroute.vrp.model import Instance
from tests.vrp_oracle import MUST_SERVE, RULES, best_plan, tiny_day

#: Days of the slow run whose best plan none of the runs below finds, and why.
#: An entry that is found again must be deleted here.
KNOWN_GAPS: dict[str, dict[int, str]] = {
    "trips": {
        286: "the first trip has to take its two stops the longer way round to be back in time",
        330: "a refusal and a second trip each cost money and only together save it",
        740: "a refusal and a second trip each cost money and only together save it",
    },
    "traffic": {348: "the cheaper type can drive the route only with its stops in another order"},
    "vehicles-first": {200: "an order moves to a route that needs a larger vehicle to take it"},
    "asymmetric": {565: "two routes exchange vehicles at a loss before a third order pays for it"},
}
#: Seed and iterations; a day is missed when no run reaches its best plan, so
#: a miss is a move the search does not have rather than bad luck.
RUNS = ((1, 400), (2, 1000), (3, 2000))
EXACT_RULES = ("plain", "optional", "vehicles-first", "vehicle-price", "asymmetric")


def _found(inst: Instance, optimum: float) -> bool:
    slack = 1e-6 * max(1.0, optimum)
    for seed, iterations in RUNS:
        run = solve(inst, AlnsConfig(iterations=iterations, seed=seed))
        assert run.verdict.feasible, (inst.name, run.verdict.violations)
        assert run.objective >= optimum - slack, (inst.name, run.solution.as_lists())
        if run.objective <= optimum + slack:
            return True
    return False


def _missed(rule: str, seeds: range) -> set[int]:
    days = ((seed, tiny_day(rule, seed)) for seed in seeds)
    return {seed for seed, inst in days if not _found(inst, best_plan(inst)[0])}


@pytest.mark.parametrize("rule", RULES)
def test_alns_finds_the_best_plan_of_a_tiny_day(rule: str) -> None:
    assert _missed(rule, range(30)) == {s for s in KNOWN_GAPS.get(rule, {}) if s < 30}


@pytest.mark.slow
@pytest.mark.parametrize("rule", RULES)
def test_alns_finds_the_best_plan_of_a_thousand_tiny_days(rule: str) -> None:
    assert _missed(rule, range(1000)) == set(KNOWN_GAPS.get(rule, {}))


@pytest.mark.parametrize("rule", EXACT_RULES)
def test_the_exact_model_proves_the_best_plan_of_a_tiny_day(rule: str) -> None:
    for seed in range(60):
        inst = tiny_day(rule, seed)
        optimum, _plan = best_plan(inst)
        run = solve_exact(inst, time_limit=10.0, workers=1)
        assert run.verdict.feasible, inst.name
        if optimum >= MUST_SERVE:
            assert run.status == "INFEASIBLE", inst.name
            continue
        assert run.status == "OPTIMAL", inst.name
        assert search_objective(inst, run.solution) == pytest.approx(optimum), inst.name
