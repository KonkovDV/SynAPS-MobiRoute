"""Comparing methods and outside plans: the statistics, the runs and the report."""

from __future__ import annotations

import itertools
import json
import re
import statistics
from dataclasses import replace
from pathlib import Path

import pytest

from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.compare import (
    NO_PLAN,
    RANGE,
    Comparison,
    Run,
    bootstrap_mean_ci,
    compare,
    paired_statistics,
    sign_test,
    to_dict,
    to_markdown,
    wilcoxon_signed_rank,
)
from mobiroute.vrp.generators import cargo_day
from mobiroute.vrp.io import load_benchmark
from mobiroute.vrp.model import BreakRule, Instance
from mobiroute.vrp.solution import Solution
from mobiroute.vrp.verify import verify

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_sign_test_is_exact() -> None:
    # Nine wins and one loss: 2 * (1 + 10) / 2**10, to the last bit.
    assert sign_test(9, 1) == 0.021484375
    assert sign_test(1, 9) == 0.021484375
    assert sign_test(6, 0) == 0.03125  # six wins in six: the fewest that can pass 5%
    assert sign_test(5, 0) == 0.0625
    assert sign_test(5, 5) == 1.0
    assert sign_test(0, 0) == 1.0
    with pytest.raises(ValueError, match="SIGN_TEST_COUNT_INVALID"):
        sign_test(-1, 3)


def _enumerated_p(diffs: list[float]) -> float:
    """The exact two-sided p-value by brute force, for distinct magnitudes.

    Under the null hypothesis every sign pattern of the ranks is equally
    likely; the p-value is the share of the ``2**n`` patterns whose smaller
    rank sum is at most the observed one.
    """
    kept = [x for x in diffs if abs(x) >= 1e-9]
    by_size = sorted(kept, key=abs)
    ranks = [by_size.index(x) + 1 for x in kept]
    total = sum(ranks)
    plus = sum(r for r, x in zip(ranks, kept, strict=True) if x > 0)
    observed = min(plus, total - plus)
    hits = 0
    for signs in itertools.product((False, True), repeat=len(ranks)):
        s = sum(r for r, positive in zip(ranks, signs, strict=True) if positive)
        hits += min(s, total - s) <= observed
    return hits / 2 ** len(ranks)


@pytest.mark.parametrize(
    "diffs",
    [
        [0.031, -0.012, 0.044, 0.027, 0.019, -0.005, 0.038, 0.051],
        [-0.6, -0.5, -0.4, -0.3, -0.2, -0.1],
        [0.01, -0.02, 0.03, -0.04, 0.05, -0.06, 0.07, -0.08, 0.09, 0.1, -0.11, 0.12],
        [0.0, 0.02, -0.01, 0.03, 0.0, 0.04, -0.05],
        [0.3],
    ],
)
def test_exact_wilcoxon_matches_enumeration(diffs: list[float]) -> None:
    result = wilcoxon_signed_rank(diffs)
    assert result.method == "exact" and not result.tied_ranks
    assert result.n == sum(1 for x in diffs if x != 0.0)
    # Both sides are a whole count over 2**n, so they agree exactly.
    assert result.p_value == _enumerated_p(diffs)


@pytest.mark.parametrize("every", [3, 4])
def test_normal_approximation_is_close_to_the_exact_count_at_25(every: int) -> None:
    diffs = [(k + 1) / 1000 * (-1 if k % every == 0 else 1) for k in range(25)]
    exact = wilcoxon_signed_rank(diffs)
    normal = wilcoxon_signed_rank(diffs, method="normal")
    assert exact.method == "exact"
    assert normal.method == "normal" and not normal.tied_ranks and normal.z is not None
    assert abs(exact.p_value - normal.p_value) < 0.005
    # One more difference, and the automatic choice is the approximation.
    assert wilcoxon_signed_rank([*diffs, 0.026]).method == "normal"


def test_tied_magnitudes_get_average_ranks_and_the_normal_approximation() -> None:
    diffs = [0.02, -0.02, 0.03, 0.05, 0.01, 0.04]
    result = wilcoxon_signed_rank(diffs)
    assert result.method == "normal" and result.tied_ranks
    # Ranks 1, 2.5, 2.5, 4, 5, 6: the negative one shares rank 2.5.
    assert (result.w_plus, result.w_minus) == (18.5, 2.5)
    with pytest.raises(ValueError, match="WILCOXON_EXACT_NEEDS_DISTINCT_RANKS"):
        wilcoxon_signed_rank(diffs, method="exact")
    # A rank sum at its mean is no evidence at all.
    assert wilcoxon_signed_rank([0.01, -0.01]).p_value == 1.0
    assert wilcoxon_signed_rank([]).p_value == 1.0


def test_bootstrap_interval_repeats_and_holds_the_mean() -> None:
    values = [0.031, -0.012, 0.044, 0.027, 0.019, -0.005, 0.038, 0.051, 0.002, 0.024]
    low, high = bootstrap_mean_ci(values)
    assert bootstrap_mean_ci(values) == (low, high)
    assert low < statistics.fmean(values) < high
    assert bootstrap_mean_ci(values, seed=2) != (low, high)
    assert bootstrap_mean_ci([0.5]) == (0.5, 0.5)
    with pytest.raises(ValueError, match="BOOTSTRAP_NEEDS_VALUES"):
        bootstrap_mean_ci([])


def test_paired_statistics_on_given_values() -> None:
    rows = [
        ("mon", 95.0, 100.0),
        ("tue", 100.0, 100.0),
        ("wed", 104.0, 100.0),
        ("thu", 0.0, 0.0),
        ("fri", 5.0, 0.0),  # no relative difference to a zero
    ]
    pair = paired_statistics("alns", "ortools", "cost", rows, excluded=["sat"])
    assert pair.days == ("mon", "tue", "wed", "thu")
    assert pair.excluded_days == ("sat", "fri") and pair.excluded == 2
    assert (pair.wins, pair.ties, pair.losses) == (1, 2, 1)
    assert pair.diffs == pytest.approx((-0.05, 0.0, 0.04, 0.0))
    assert pair.mean_pct == pytest.approx(-0.25)
    assert pair.median_pct == pytest.approx(0.0)
    assert pair.sign_p == 1.0
    none = paired_statistics("alns", "ortools", "cost", [], excluded=["mon"])
    assert none.n == 0 and none.mean_pct is None and none.ci_pct is None
    assert none.sign_p is None and none.wilcoxon is None


def _cargo_days() -> list[Instance]:
    return [cargo_day(seed, n_orders=8) for seed in (1, 2, 3)]


@pytest.fixture(scope="module")
def three_days() -> Comparison:
    return compare(
        _cargo_days(),
        ["alns", "ortools"],
        reference="ortools",
        time_limit=1.0,
        iterations=200,
        seed=1,
    )


def test_every_day_gets_one_verified_run_per_method(three_days: Comparison) -> None:
    cmp = three_days
    days = {inst.name: inst for inst in _cargo_days()}
    assert cmp.days == tuple(days)
    assert [(r.day, r.method) for r in cmp.runs] == [
        (day, method) for day in cmp.days for method in ("alns", "ortools")
    ]
    for run in cmp.runs:
        assert run.verified and run.complete and run.skipped is None and not run.external
        assert run.served == run.orders == 8 and run.left_out == () and run.violations == ()
        assert run.plan is not None and run.seconds is not None
        verdict = verify(days[run.day], run.plan)
        assert (run.cost, run.distance, run.vehicles) == (
            verdict.cost.total,
            verdict.cost.distance,
            verdict.cost.vehicles,
        )
        assert run.empty_km is not None and 0.0 <= run.empty_km <= verdict.cost.distance


def test_paired_rows_follow_the_runs(three_days: Comparison) -> None:
    cmp = three_days
    assert [(p.method, p.metric) for p in cmp.paired] == [("alns", "cost"), ("alns", "distance")]
    for pair in cmp.paired:
        assert pair.reference == "ortools" and pair.n == 3 and pair.excluded == 0
        assert pair.wins + pair.ties + pair.losses == 3
        for day, r in zip(pair.days, pair.diffs, strict=True):
            x = getattr(cmp.run(day, "alns"), pair.metric)
            y = getattr(cmp.run(day, "ortools"), pair.metric)
            assert r == (x - y) / y
        assert pair.mean_pct is not None and pair.ci_pct is not None
        assert pair.ci_pct[0] <= pair.mean_pct <= pair.ci_pct[1]
        assert pair.sign_p is not None and 0.0 < pair.sign_p <= 1.0
        assert pair.wilcoxon is not None and 0.0 < pair.wilcoxon.p_value <= 1.0


def test_an_outside_plan_that_breaks_a_rule_is_shown_and_left_out() -> None:
    transfer, _digest = load_benchmark(EXAMPLES / "transfer.json")
    text = (EXAMPLES / "transfer-plan.json").read_text(encoding="utf-8")
    days = _cargo_days()[:2]
    # The client's plans, read back from solution.json as a pilot reads them:
    # for the cargo days, a construction without search.
    client = {
        inst.name: Solution.from_json(
            solve(inst, AlnsConfig(iterations=0, seed=5)).solution.to_json(inst), inst
        )
        for inst in days
    }
    client[transfer.name] = Solution.from_json(text, transfer)
    seen: list[Run] = []
    cmp = compare(
        [*days, transfer],
        ["alns"],
        external={"client": client},
        time_limit=1.0,
        iterations=100,
        progress=seen.append,
    )
    assert seen == list(cmp.runs)
    run = cmp.run("transfer", "client")
    assert run.external and run.skipped is None and not run.verified
    assert [v.split(":", 1)[0] for v in run.violations] == ["SCHEDULE"]
    assert run.cost is not None and run.empty_km is None  # priced, but it has no schedule
    for pair in cmp.paired:
        assert (pair.method, pair.reference) == ("client", "alns")
        assert pair.days == tuple(inst.name for inst in days)
        assert pair.excluded_days == ("transfer",)
    # Search starts from the same construction and keeps its best plan.
    cost = cmp.pair("client", "cost")
    assert cost.wins == 0 and cost.ties + cost.losses == 2
    report = to_markdown(cmp, lang="en")
    assert (
        "client, left out: transfer (client: the plan breaks a rule; "
        "ALNS: mandatory orders left out)."
    ) in report
    assert "| transfer | client | no |" in report


def test_a_refusing_solver_and_a_missing_plan_leave_empty_cells() -> None:
    day = cargo_day(1, n_orders=8)
    rests = replace(
        day,
        name="with-rests",
        vehicle_types=tuple(replace(vt, breaks=BreakRule()) for vt in day.vehicle_types),
    )
    cmp = compare([rests], ["ortools"], external={"client": {}})
    refused = cmp.run("with-rests", "ortools")
    assert refused.skipped == "ORTOOLS_REST_RULES_UNSUPPORTED" and not refused.verified
    missing = cmp.run("with-rests", "client")
    assert missing.skipped == NO_PLAN and missing.external
    pair = cmp.pair("client", "cost")
    assert pair.n == 0 and pair.excluded_days == ("with-rests",)
    report = to_markdown(cmp, lang="en")
    assert "the solver refused: `ORTOOLS_REST_RULES_UNSUPPORTED`" in report
    assert "no plan for this day" in report
    assert "no day on which both plans are verified" in report


def test_exact_method_skips_large_days_and_solves_small_ones() -> None:
    small, large = cargo_day(2, n_orders=5), cargo_day(1, n_orders=8)
    cmp = compare([small, large], ["exact"], time_limit=1.0, iterations=200, exact_cap=6)
    skipped = cmp.run(large.name, "exact")
    assert skipped.skipped == "EXACT_SIZE_CAP:8>6" and not skipped.verified
    assert skipped.cost is None and skipped.seconds is None
    solved = cmp.run(small.name, "exact")
    assert solved.verified and solved.complete
    assert solved.note.startswith(("CP-SAT", "ALNS plan"))
    assert cmp.paired == ()
    assert "skipped: 8 orders, above the exact method's cap of 6" in to_markdown(cmp, lang="en")
    assert "пропущен: 8 заказов, предел точного метода 6" in to_markdown(cmp)


def test_compare_refuses_what_it_cannot_compare() -> None:
    day = cargo_day(1, n_orders=8)
    with pytest.raises(ValueError, match="COMPARE_NO_DAYS"):
        compare([], ["alns"])
    with pytest.raises(ValueError, match="COMPARE_UNKNOWN_METHOD:vroom"):
        compare([day], ["vroom"])
    with pytest.raises(ValueError, match="COMPARE_DUPLICATE_DAY"):
        compare([day, day], ["alns"])
    with pytest.raises(ValueError, match="COMPARE_DUPLICATE_METHOD:alns"):
        compare([day], ["alns", "alns"])
    with pytest.raises(ValueError, match="COMPARE_UNKNOWN_DAY:client:monday"):
        compare([day], ["alns"], external={"client": {"monday": Solution()}})
    with pytest.raises(ValueError, match="COMPARE_LABEL_INVALID:ortools"):
        compare([day], ["alns"], external={"ortools": {}})
    with pytest.raises(ValueError, match="COMPARE_UNKNOWN_REFERENCE:ortools"):
        compare([day], ["alns"], reference="ortools")
    with pytest.raises(ValueError, match="COMPARE_NOTHING_TO_COMPARE"):
        compare([day], [])
    with pytest.raises(ValueError, match="COMPARE_TIME_LIMIT_INVALID"):
        compare([day], ["alns"], time_limit=0.0)
    with pytest.raises(ValueError, match="ALNS_SEED_INVALID"):
        compare([day], ["alns"], seed=-1)


def _assert_tables_are_rectangular(text: str) -> None:
    """Every row of every Markdown table has as many cells as its header."""
    width = None
    for line in text.splitlines():
        if not line.startswith("|"):
            width = None
            continue
        cells = len(re.split(r"(?<!\\)\|", line))
        if width is None:
            width = cells
        assert cells == width, line


def test_report_in_both_languages(three_days: Comparison) -> None:
    ru = to_markdown(three_days)
    en = to_markdown(three_days, lang="en")
    assert ru.startswith("# Сравнение методов") and en.startswith("# Comparison of methods")
    for text in (ru, en):
        _assert_tables_are_rectangular(text)
        assert not re.search(r"\b(None|nan|inf)\b", text, re.IGNORECASE)
        for day in three_days.days:
            assert f"| {day} | ALNS |" in text and f"| {day} | OR-Tools |" in text
    run = three_days.run(three_days.days[0], "alns")
    assert run.cost is not None
    assert f"| {run.cost:.2f} |".replace(".", ",") in ru and f"| {run.cost:.2f} |" in en
    assert "| да |" in ru and "| yes |" in en
    assert "по знаковому тесту" in ru and "по критерию Уилкоксона" in ru
    assert "by the sign test" in en and "by the Wilcoxon signed-rank test" in en


def test_reading_line_says_who_wins_by_how_much_and_how_sure(three_days: Comparison) -> None:
    # Nine days from 3.0 to 2.2% cheaper, one day 1% dearer.
    rows = [(f"d{k}", 97.0 + 0.1 * k, 100.0) for k in range(9)] + [("d9", 101.0, 100.0)]
    pair = paired_statistics("alns", "ortools", "cost", rows)
    assert (pair.wins, pair.ties, pair.losses) == (9, 0, 1)
    assert pair.sign_p == 0.021484375
    assert pair.wilcoxon is not None and pair.wilcoxon.p_value == 4 / 1024
    assert pair.mean_pct == pytest.approx(-2.24)
    assert pair.ci_pct is not None
    low, high = -pair.ci_pct[1], -pair.ci_pct[0]  # as a saving
    assert 0.0 < low < 2.24 < high
    cmp = replace(three_days, paired=(pair,))
    span = f"{low:.1f}{RANGE}{high:.1f}"
    ru = to_markdown(cmp)
    assert (
        f"ALNS дешевле OR-Tools в 9 днях из 10, в среднем на 2,2% "
        f"(95% ДИ {span.replace('.', ',')}%), p = 0,021 по знаковому тесту, "
        "p = 0,004 по критерию Уилкоксона."
    ) in ru
    en = to_markdown(cmp, lang="en")
    assert (
        f"ALNS is cheaper than OR-Tools on 9 of 10 days, by 2.2% on average (95% CI {span}%), "
        "p = 0.021 by the sign test, p = 0.004 by the Wilcoxon signed-rank test."
    ) in en
    assert "Both tests reject equal performance at the 5% level." in en


def test_json_form(three_days: Comparison) -> None:
    data = json.loads(json.dumps(to_dict(three_days), allow_nan=False))
    assert data["reference"] == "ortools" and data["methods"] == ["alns", "ortools"]
    assert len(data["runs"]) == 6 and all(run["verified"] for run in data["runs"])
    cost = data["paired"][0]
    assert (cost["method"], cost["metric"], cost["n"]) == ("alns", "cost", 3)
    assert [row["day"] for row in cost["days"]] == list(three_days.days)
    assert cost["sign_p"] == three_days.paired[0].sign_p
    assert data["settings"]["bootstrap_resamples"] == 10_000
