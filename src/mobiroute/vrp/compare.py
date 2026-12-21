"""Methods and outside plans side by side on the same days, with paired statistics.

A pilot asks two questions of a routing engine: is its plan better than the
one the client made for the same day, and which of the engine's methods
should run. Both get one answer here. Every method solves every day, and
plans made elsewhere (the client's, read from files in the shape of
``solution.json`` with :meth:`~mobiroute.vrp.solution.Solution.from_json`)
join them as further columns. Whoever made a plan,
:func:`mobiroute.vrp.verify.verify` re-times and re-prices it: a solver's own
objective, with its own rounding, never enters the comparison, and a plan
that breaks a rule is shown but not scored.

The statistics are paired by day. A method and the reference planned the
same orders with the same fleet, so the spread between days (a heavy Monday,
a light Friday) cancels in their difference. Each day gives the relative
difference ``r = (x - y) / y`` of the method's value ``x`` over the
reference's ``y``, for cost and for distance, on the days where both plans
are verified and serve every mandatory order. On those differences:

* wins, ties (``|r| < 1e-9``) and losses, with the exact sign test;
* the mean and median of ``r``, and a percentile bootstrap interval of the
  mean (Efron & Tibshirani 1993) drawn from a fixed seed, so a report
  repeats;
* the Wilcoxon signed-rank test (Wilcoxon 1945), which Demšar (2006)
  recommends for two methods over many data sets: exact up to 25 untied
  differences, otherwise the normal approximation with tie and continuity
  corrections.

The functions behind the numbers (:func:`sign_test`,
:func:`wilcoxon_signed_rank`, :func:`bootstrap_mean_ci`,
:func:`paired_statistics`) are public, so each can be checked against a
table or a brute-force count.
"""

from __future__ import annotations

import math
import random
import statistics
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.exact import solve_exact_mode
from mobiroute.vrp.kpi import plan_kpi
from mobiroute.vrp.model import Instance, has_code
from mobiroute.vrp.ortools_baseline import solve_ortools
from mobiroute.vrp.solution import Solution
from mobiroute.vrp.verify import verify

#: Methods this module runs, under the names ``vrp-solve --solver`` uses.
METHODS = ("alns", "ortools", "exact")
#: How the methods are named in reports.
METHOD_NAMES = {"alns": "ALNS", "ortools": "OR-Tools", "exact": "CP-SAT"}
#: Values compared day by day; lower is better for both.
METRICS = ("cost", "distance")
#: A relative difference below this is a tie: the same legs summed in another
#: order differ in the last bits, not in money.
TIE = 1e-9
#: Most untied differences for the exact Wilcoxon distribution. Above it the
#: normal approximation is within a few thousandths of the exact p-value.
WILCOXON_EXACT_MAX = 25
BOOTSTRAP_RESAMPLES = 10_000
#: Fixed so that a report repeats: the same differences give the same interval.
BOOTSTRAP_SEED = 1
#: Orders per day above which the exact method is skipped: CP-SAT's model has
#: one circuit per vehicle unit over all stops, and beyond a few dozen orders
#: it seldom proves anything within the budget of a comparison.
EXACT_CAP = 30
#: ``Run.skipped`` for a day an outside source gave no plan for.
NO_PLAN = "NO_PLAN"
#: ``Run.note`` of a plan given from outside.
OUTSIDE = "outside plan"

WilcoxonMethod = Literal["auto", "exact", "normal"]


def sign_test(wins: int, losses: int) -> float:
    """Exact two-sided sign test of ``wins`` against ``losses``.

    Ties are left out before the call: they say nothing about which method is
    better. If both methods were equally good, each remaining day would be a
    win with probability 1/2, so the rarer outcome counts like heads in
    ``wins + losses`` tosses of a fair coin; the p-value is twice its lower
    tail, capped at 1. The sum is kept in integers, so the value is exact:
    9 wins and 1 loss give 22/1024 = 0.021484375.
    """
    if wins < 0 or losses < 0:
        raise ValueError(f"SIGN_TEST_COUNT_INVALID:{wins}:{losses}")
    n = wins + losses
    tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1))
    return min(1.0, 2 * tail / (1 << n))


@dataclass(frozen=True, slots=True)
class WilcoxonResult:
    """Two-sided Wilcoxon signed-rank test of paired differences against zero."""

    #: Differences that were ranked; ties (``|d| < TIE``) are dropped first.
    n: int
    #: Rank sums of the positive and of the negative differences.
    w_plus: float
    w_minus: float
    p_value: float
    #: ``"exact"``: the null distribution counted over all ``2**n`` sign
    #: patterns. ``"normal"``: the normal approximation with tie and
    #: continuity corrections.
    method: str
    #: Some absolute differences are equal and share an average rank. The
    #: exact count assumes distinct ranks, so such samples use the normal
    #: approximation at any size.
    tied_ranks: bool
    #: The approximation's standard normal statistic (``None`` when exact).
    z: float | None = None


def _ranks(magnitudes: Sequence[float]) -> tuple[list[float], list[int]]:
    """Ranks from 1 by size, average ranks for equal values, and the tie group sizes."""
    n = len(magnitudes)
    order = sorted(range(n), key=lambda k: magnitudes[k])
    ranks = [0.0] * n
    groups: list[int] = []
    k = 0
    while k < n:
        j = k
        while j + 1 < n and magnitudes[order[j + 1]] - magnitudes[order[k]] < TIE:
            j += 1
        for x in range(k, j + 1):
            ranks[order[x]] = (k + j + 2) / 2
        groups.append(j - k + 1)
        k = j + 1
    return ranks, groups


def _exact_wilcoxon_p(n: int, low: int) -> float:
    """Two-sided p-value of the smaller rank sum ``low`` over ranks 1..n.

    ``count[s]`` is the number of subsets of {1, ..., n} that sum to ``s``,
    which is the number of sign patterns with ``W+ = s`` (rank k joins the
    subset when its difference is positive). Adding rank ``k`` gives
    ``count_k(s) = count_(k-1)(s) + count_(k-1)(s - k)``. The distribution is
    symmetric, so the two tails are twice the lower one.
    """
    top = n * (n + 1) // 2
    count = [1] + [0] * top
    for k in range(1, n + 1):
        for s in range(top, k - 1, -1):
            count[s] += count[s - k]
    return min(1.0, 2 * sum(count[: low + 1]) / (1 << n))


def wilcoxon_signed_rank(
    diffs: Sequence[float], *, method: WilcoxonMethod = "auto"
) -> WilcoxonResult:
    """Two-sided Wilcoxon signed-rank test of paired differences against zero.

    Ties with zero (``|d| < TIE``) are dropped, Wilcoxon's own convention.
    The remaining absolute differences are ranked from 1, equal ones sharing
    their average rank; ``W+`` and ``W-`` sum the ranks of the positive and
    of the negative differences. ``method="auto"`` counts the exact null
    distribution for up to :data:`WILCOXON_EXACT_MAX` differences with
    distinct ranks, and otherwise uses the normal approximation: mean
    ``n(n+1)/4``, variance ``n(n+1)(2n+1)/24`` less ``(t^3 - t)/48`` for
    every group of ``t`` equal ranks, and half a rank of continuity
    correction. ``"exact"`` and ``"normal"`` force one of the two; the exact
    count refuses tied ranks.
    """
    d = [float(x) for x in diffs if abs(x) >= TIE]
    n = len(d)
    ranks, groups = _ranks([abs(x) for x in d])
    w_plus = math.fsum(r for r, x in zip(ranks, d, strict=True) if x > 0)
    w_minus = math.fsum(r for r, x in zip(ranks, d, strict=True) if x < 0)
    tied = any(size > 1 for size in groups)
    if method == "auto":
        exact = n <= WILCOXON_EXACT_MAX and not tied
    elif method == "exact":
        if tied:
            raise ValueError("WILCOXON_EXACT_NEEDS_DISTINCT_RANKS")
        exact = True
    elif method == "normal":
        exact = False
    else:
        raise ValueError(f"WILCOXON_METHOD_UNKNOWN:{method}")
    if n == 0:
        # Nothing to rank: no evidence either way.
        return WilcoxonResult(0, 0.0, 0.0, 1.0, "exact", False)
    if exact:
        p = _exact_wilcoxon_p(n, round(min(w_plus, w_minus)))
        return WilcoxonResult(n, w_plus, w_minus, p, "exact", tied)
    mean = n * (n + 1) / 4
    var = n * (n + 1) * (2 * n + 1) / 24 - sum(t**3 - t for t in groups) / 48
    dev = w_plus - mean
    # The continuity correction moves the statistic half a rank towards the
    # mean, and no further: a rank sum at the mean is no evidence at all.
    size = max(0.0, abs(dev) - 0.5)
    z = math.copysign(size, dev) / math.sqrt(var)
    p = min(1.0, math.erfc(size / math.sqrt(2.0 * var)))
    return WilcoxonResult(n, w_plus, w_minus, p, "normal", tied, z)


def _quantile(xs: Sequence[float], q: float) -> float:
    """Quantile of sorted ``xs``, interpolated linearly between order statistics."""
    h = (len(xs) - 1) * q
    lo = math.floor(h)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (h - lo) * (xs[hi] - xs[lo])


def bootstrap_mean_ci(
    values: Sequence[float],
    *,
    level: float = 0.95,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[float, float]:
    """Percentile bootstrap interval of the mean (Efron & Tibshirani 1993, ch. 13).

    Draws ``resamples`` samples of the same size with replacement, takes the
    mean of each, and returns the ``(1 - level) / 2`` and ``(1 + level) / 2``
    quantiles of those means. The interval assumes no shape of the
    distribution, which matters here: relative differences between plans
    are often skewed, a method that is a little better on most days being
    much worse on one hard day. The generator is seeded, so the same values
    give the same interval on every run and machine.
    """
    xs = [float(v) for v in values]
    if not xs:
        raise ValueError("BOOTSTRAP_NEEDS_VALUES")
    if not 0.0 < level < 1.0:
        raise ValueError(f"BOOTSTRAP_LEVEL_INVALID:{level}")
    if resamples < 1:
        raise ValueError(f"BOOTSTRAP_RESAMPLES_INVALID:{resamples}")
    rng = random.Random(seed)
    n = len(xs)
    means = sorted(math.fsum(rng.choices(xs, k=n)) / n for _ in range(resamples))
    alpha = (1.0 - level) / 2.0
    return _quantile(means, alpha), _quantile(means, 1.0 - alpha)


@dataclass(frozen=True, slots=True)
class Run:
    """One plan for one day: where it came from and what the verifier found."""

    day: str
    #: A method of :data:`METHODS` or the label of an outside source.
    method: str
    #: The plan was given, not solved here.
    external: bool
    #: Why there is no plan: ``EXACT_SIZE_CAP:<orders>><cap>``, the error code
    #: of a solver that refuses the day's rules, or :data:`NO_PLAN`. ``None``
    #: when there is a plan.
    skipped: str | None
    #: How the plan was made, much as ``vrp-solve`` labels it
    #: (``"OR-Tools SUCCESS"``, ``"CP-SAT OPTIMAL, warm start"``).
    note: str
    feasible: bool
    complete: bool
    orders: int
    served: int
    #: Mandatory orders the plan leaves without a vehicle.
    left_out: tuple[str, ...]
    violations: tuple[str, ...]
    #: Money of the routes (``verdict.cost.total``), without search penalties.
    cost: float | None
    distance: float | None
    vehicles: int | None
    #: Kilometres driven with nothing on board (:func:`~mobiroute.vrp.kpi.plan_kpi`);
    #: only a feasible plan has a schedule, so ``None`` for the others.
    empty_km: float | None
    #: Wall-clock seconds of the method, verification excluded; ``None`` for
    #: a plan given from outside.
    seconds: float | None
    plan: Solution | None = field(default=None, repr=False)

    @property
    def verified(self) -> bool:
        """There is a plan and it keeps every rule."""
        return self.skipped is None and self.feasible

    @property
    def comparable(self) -> bool:
        """Verified and serving every mandatory order: only such plans are scored."""
        return self.verified and self.complete


@dataclass(frozen=True, slots=True)
class Paired:
    """One method against the reference on one metric, over the days both can be scored."""

    method: str
    reference: str
    metric: str
    #: Days in the statistics: both plans verified and complete.
    days: tuple[str, ...]
    #: On those days: the method's values, the reference's, and ``(x - y) / y``.
    values: tuple[float, ...]
    reference_values: tuple[float, ...]
    diffs: tuple[float, ...]
    #: Days left out: a plan is missing, breaks a rule or leaves a mandatory
    #: order without a vehicle, or the reference value is zero.
    excluded_days: tuple[str, ...]
    #: Days the method is better (``r <= -TIE``), equal, and worse.
    wins: int
    ties: int
    losses: int
    mean_pct: float | None
    median_pct: float | None
    #: 95% percentile bootstrap interval of the mean, in percent.
    ci_pct: tuple[float, float] | None
    #: Exact sign test over the days that are not ties.
    sign_p: float | None
    wilcoxon: WilcoxonResult | None

    @property
    def n(self) -> int:
        return len(self.days)

    @property
    def excluded(self) -> int:
        return len(self.excluded_days)


def paired_statistics(
    method: str,
    reference: str,
    metric: str,
    rows: Sequence[tuple[str, float, float]],
    excluded: Sequence[str] = (),
) -> Paired:
    """Paired statistics of ``method`` against ``reference`` on one metric.

    ``rows`` holds ``(day, method's value, reference's value)`` for the days
    on which both plans are verified and complete; ``excluded`` names the
    other days. A reference value of zero has no relative difference: the
    day is a tie when the method's value is zero too, and is excluded
    otherwise.
    """
    days: list[str] = []
    values: list[float] = []
    refs: list[float] = []
    diffs: list[float] = []
    left = list(excluded)
    for day, x, y in rows:
        if y > 0.0:
            r = (x - y) / y
        elif x == y:
            r = 0.0
        else:
            left.append(day)
            continue
        days.append(day)
        values.append(x)
        refs.append(y)
        diffs.append(r)
    wins = sum(1 for r in diffs if r <= -TIE)
    losses = sum(1 for r in diffs if r >= TIE)
    mean: float | None = None
    median: float | None = None
    ci: tuple[float, float] | None = None
    sign_p: float | None = None
    rank_test: WilcoxonResult | None = None
    if diffs:
        lo, hi = bootstrap_mean_ci(diffs)
        mean = 100.0 * statistics.fmean(diffs)
        median = 100.0 * statistics.median(diffs)
        ci = (100.0 * lo, 100.0 * hi)
        sign_p = sign_test(wins, losses)
        rank_test = wilcoxon_signed_rank(diffs)
    return Paired(
        method=method,
        reference=reference,
        metric=metric,
        days=tuple(days),
        values=tuple(values),
        reference_values=tuple(refs),
        diffs=tuple(diffs),
        excluded_days=tuple(left),
        wins=wins,
        ties=len(diffs) - wins - losses,
        losses=losses,
        mean_pct=mean,
        median_pct=median,
        ci_pct=ci,
        sign_p=sign_p,
        wilcoxon=rank_test,
    )


@dataclass(frozen=True, slots=True)
class Comparison:
    """Every run of every method and outside plan, and the paired statistics."""

    days: tuple[str, ...]
    #: Methods solved here.
    methods: tuple[str, ...]
    #: Labels of the plans given from outside.
    external: tuple[str, ...]
    reference: str
    #: Day by day, each method and then each outside label.
    runs: tuple[Run, ...]
    #: Every label but the reference, cost and then distance.
    paired: tuple[Paired, ...]
    time_limit: float
    iterations: int | None
    seed: int
    exact_cap: int

    @property
    def labels(self) -> tuple[str, ...]:
        return (*self.methods, *self.external)

    def run(self, day: str, label: str) -> Run:
        for run in self.runs:
            if run.day == day and run.method == label:
                return run
        raise KeyError((day, label))

    def pair(self, label: str, metric: str) -> Paired:
        for pair in self.paired:
            if pair.method == label and pair.metric == metric:
                return pair
        raise KeyError((label, metric))


def _verified_run(
    inst: Instance,
    label: str,
    plan: Solution,
    *,
    external: bool,
    note: str,
    seconds: float | None,
) -> Run:
    """Verify ``plan`` and record what a comparison reads from it.

    The verdict a solver returns with its plan is not reused: verifying
    every plan here, outside plans included, is what makes the columns
    comparable.
    """
    verdict = verify(inst, plan)
    empty = plan_kpi(inst, plan, verdict).empty_distance if verdict.feasible else None
    mandatory = {req.id for req in inst.requests if req.penalty is None}
    return Run(
        day=inst.name,
        method=label,
        external=external,
        skipped=None,
        note=note,
        feasible=verdict.feasible,
        complete=verdict.complete,
        orders=inst.n_requests,
        served=len(verdict.served),
        left_out=tuple(r for r in verdict.unassigned if r in mandatory),
        violations=verdict.violations,
        cost=verdict.cost.total,
        distance=verdict.cost.distance,
        vehicles=verdict.cost.vehicles,
        empty_km=empty,
        seconds=seconds,
        plan=plan,
    )


def _skipped_run(inst: Instance, label: str, why: str, *, external: bool) -> Run:
    return Run(
        day=inst.name,
        method=label,
        external=external,
        skipped=why,
        note="",
        feasible=False,
        complete=False,
        orders=inst.n_requests,
        served=0,
        left_out=(),
        violations=(),
        cost=None,
        distance=None,
        vehicles=None,
        empty_km=None,
        seconds=None,
    )


def _solve_exact(
    inst: Instance, time_limit: float, iterations: int | None, seed: int
) -> tuple[Solution, str]:
    """The exact mode of ``vrp-solve --solver exact``: :func:`solve_exact_mode`."""
    mode = solve_exact_mode(inst, time_limit=time_limit, iterations=iterations, seed=seed)
    return mode.solution, mode.label("en")


def _solve(
    inst: Instance, method: str, time_limit: float, iterations: int | None, seed: int
) -> tuple[Solution, str]:
    if method == "alns":
        # A time budget alone means "use the budget", as in ``vrp-solve``: no
        # iteration cap unless one is given.
        cap = iterations if iterations is not None else 10**9
        res = solve(inst, AlnsConfig(iterations=cap, time_limit=time_limit, seed=seed))
        return res.solution, f"ALNS {res.iterations} it, {res.backend}"
    if method == "ortools":
        run = solve_ortools(inst, time_limit=time_limit)
        return run.solution, f"OR-Tools {run.status}"
    return _solve_exact(inst, time_limit, iterations, seed)


def _method_run(
    inst: Instance,
    method: str,
    *,
    time_limit: float,
    iterations: int | None,
    seed: int,
    exact_cap: int,
) -> Run:
    if method == "exact" and inst.n_requests > exact_cap:
        return _skipped_run(
            inst, method, f"EXACT_SIZE_CAP:{inst.n_requests}>{exact_cap}", external=False
        )
    started = time.perf_counter()
    try:
        plan, note = _solve(inst, method, time_limit, iterations, seed)
    except ValueError as exc:
        # A solver that does not model a rule of the day (rests, reload
        # stops, a paid shift) refuses it with a code; over many days that is
        # one empty cell, not the end of the comparison. An error without a
        # code is a bug and propagates.
        if not has_code(exc):
            raise
        return _skipped_run(inst, method, str(exc), external=False)
    seconds = time.perf_counter() - started
    return _verified_run(inst, method, plan, external=False, note=note, seconds=seconds)


def _check(
    days: Sequence[Instance],
    methods: Sequence[str],
    external: Mapping[str, Mapping[str, Solution]],
    time_limit: float,
    iterations: int | None,
    seed: int,
    exact_cap: int,
) -> None:
    if not days:
        raise ValueError("COMPARE_NO_DAYS")
    names: set[str] = set()
    for inst in days:
        if inst.name in names:
            # Outside plans and table rows are keyed by the day's name.
            raise ValueError(f"COMPARE_DUPLICATE_DAY:{inst.name}")
        names.add(inst.name)
    seen: set[str] = set()
    for method in methods:
        if method not in METHODS:
            raise ValueError(f"COMPARE_UNKNOWN_METHOD:{method}")
        if method in seen:
            raise ValueError(f"COMPARE_DUPLICATE_METHOD:{method}")
        seen.add(method)
    for label, plans in external.items():
        if not label or label in METHODS:
            raise ValueError(f"COMPARE_LABEL_INVALID:{label}")
        for day in plans:
            if day not in names:
                # A plan for a day that is not compared is a typo or the
                # wrong file; ignoring it would hide that.
                raise ValueError(f"COMPARE_UNKNOWN_DAY:{label}:{day}")
    if not methods and not external:
        raise ValueError("COMPARE_NOTHING_TO_COMPARE")
    if not math.isfinite(time_limit) or time_limit <= 0:
        raise ValueError(f"COMPARE_TIME_LIMIT_INVALID:{time_limit}")
    if iterations is not None and (isinstance(iterations, bool) or iterations < 0):
        raise ValueError(f"COMPARE_ITERATIONS_INVALID:{iterations}")
    if isinstance(exact_cap, bool) or exact_cap < 0:
        raise ValueError(f"COMPARE_EXACT_CAP_INVALID:{exact_cap}")
    AlnsConfig(seed=seed)  # refuses a seed the Rust kernel cannot take


def compare(
    days: Sequence[Instance],
    methods: Sequence[str],
    *,
    external: Mapping[str, Mapping[str, Solution]] | None = None,
    reference: str | None = None,
    time_limit: float = 10.0,
    iterations: int | None = None,
    seed: int = 1,
    exact_cap: int = EXACT_CAP,
    progress: Callable[[Run], None] | None = None,
) -> Comparison:
    """Run ``methods`` on every day, verify every plan, and pair each with the reference.

    ``methods`` are names from :data:`METHODS`. ``external`` maps a label
    (``"client"``) to that source's plans by day name; a day it has no plan
    for gets a skipped run. ``reference`` is a method or a label, by default
    the first method (or the first label when no method runs).

    ``time_limit`` is the budget of every method on every day: ALNS runs
    until it, or until ``iterations`` when given; OR-Tools uses it as its
    wall-clock limit; the exact method splits it between a warm and a cold
    CP-SAT run after an ALNS start (the best of four searches of
    ``iterations`` each, default 2000), and skips days of more than
    ``exact_cap`` orders. ``progress`` is called with each run as it is done.
    """
    outside = dict(external or {})
    _check(days, methods, outside, time_limit, iterations, seed, exact_cap)
    labels = (*methods, *outside)
    ref = labels[0] if reference is None else reference
    if ref not in labels:
        raise ValueError(f"COMPARE_UNKNOWN_REFERENCE:{ref}")
    runs: list[Run] = []
    for inst in days:
        for method in methods:
            run = _method_run(
                inst,
                method,
                time_limit=time_limit,
                iterations=iterations,
                seed=seed,
                exact_cap=exact_cap,
            )
            runs.append(run)
            if progress is not None:
                progress(run)
        for label, plans in outside.items():
            plan = plans.get(inst.name)
            if plan is None:
                run = _skipped_run(inst, label, NO_PLAN, external=True)
            else:
                run = _verified_run(inst, label, plan, external=True, note=OUTSIDE, seconds=None)
            runs.append(run)
            if progress is not None:
                progress(run)
    index = {(run.day, run.method): run for run in runs}
    names = tuple(inst.name for inst in days)
    paired: list[Paired] = []
    for label in labels:
        if label == ref:
            continue
        for metric in METRICS:
            rows: list[tuple[str, float, float]] = []
            left: list[str] = []
            for day in names:
                a, b = index[(day, label)], index[(day, ref)]
                if a.comparable and b.comparable:
                    rows.append((day, _value(a, metric), _value(b, metric)))
                else:
                    left.append(day)
            paired.append(paired_statistics(label, ref, metric, rows, left))
    return Comparison(
        days=names,
        methods=tuple(methods),
        external=tuple(outside),
        reference=ref,
        runs=tuple(runs),
        paired=tuple(paired),
        time_limit=time_limit,
        iterations=iterations,
        seed=seed,
        exact_cap=exact_cap,
    )


def _value(run: Run, metric: str) -> float:
    value = run.cost if metric == "cost" else run.distance
    assert value is not None
    return value


# -- reports -------------------------------------------------------------------

#: The sign between the ends of a range of numbers.
RANGE = "–"  # noqa: RUF001 (en dash, the range sign in Russian and English)


def _num(x: float, digits: int, ru: bool, *, sign: bool = False) -> str:
    text = format(x, f"+.{digits}f" if sign else f".{digits}f")
    if float(text) == 0.0:
        text = format(0.0, f".{digits}f")  # no "-0.00" for a difference rounded away
    return text.replace(".", ",") if ru else text


def _p(p: float, ru: bool) -> str:
    return ("< 0,001" if ru else "< 0.001") if p < 0.001 else _num(p, 3, ru)


def _p_is(p: float, ru: bool) -> str:
    """``p = 0,021`` or ``p < 0,001``, for a sentence."""
    text = _p(p, ru)
    return f"p {text}" if text.startswith("<") else f"p = {text}"


def _cell(text: str) -> str:
    """Text safe inside a Markdown table cell."""
    return text.replace("|", "\\|").replace("\n", " ")


def _name(label: str) -> str:
    return METHOD_NAMES.get(label, label)


def _plural_ru(n: int, one: str, few: str, many: str) -> str:
    """The Russian noun form after a count, as in 1 day, 2 days, 5 days."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _skip_text(code: str, ru: bool) -> str:
    if code == NO_PLAN:
        return "плана на этот день нет" if ru else "no plan for this day"
    if code.startswith("EXACT_SIZE_CAP:"):
        orders, cap = code.split(":", 1)[1].split(">")
        if ru:
            noun = _plural_ru(int(orders), "заказ", "заказа", "заказов")
            return f"пропущен: {orders} {noun}, предел точного метода {cap}"
        return f"skipped: {orders} orders, above the exact method's cap of {cap}"
    return f"решатель отказался: `{code}`" if ru else f"the solver refused: `{code}`"


#: Russian for the phrases of ``Run.note``.
_NOTE_RU = (
    ("ALNS plan, CP-SAT found no better", "план ALNS, CP-SAT лучше не нашёл"),
    ("warm start", "тёплый старт"),
    ("cold start", "холодный старт"),
    (" it, ", " итер., "),
    (OUTSIDE, "внешний план"),
)


def _note(run: Run, ru: bool) -> str:
    if run.skipped is not None:
        return _skip_text(run.skipped, ru)
    note = run.note
    if ru:
        for en, rus in _NOTE_RU:
            note = note.replace(en, rus)
    parts = [note] if note else []
    if run.violations:
        # The code of each violation, counted; the details are vrp-verify's job.
        heads: dict[str, int] = {}
        for v in run.violations:
            head = v.split(":", 1)[0]
            heads[head] = heads.get(head, 0) + 1
        codes = ", ".join(f"`{h}`" if c == 1 else f"`{h}` ({c})" for h, c in heads.items())
        parts.append(("нарушения: " if ru else "violations: ") + codes)
    return "; ".join(parts)


def _runs_table(cmp: Comparison, ru: bool) -> list[str]:
    if ru:
        head = (
            "| День | Метод | Проверен | Обслужено | Без машины | Стоимость | Пробег "
            "| Машин | Порожний пробег | Время, с | Примечание |"  # noqa: RUF001 (seconds)
        )
    else:
        head = (
            "| Day | Method | Verified | Served | Left out | Cost | Distance "
            "| Vehicles | Empty km | Time, s | Note |"
        )
    lines = [head, "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    dash = "—"
    for run in cmp.runs:
        if run.skipped is not None:
            cells = [dash] * 8
        else:
            yes, no = ("да", "нет") if ru else ("yes", "no")
            cells = [
                yes if run.feasible else no,
                f"{run.served}/{run.orders}",
                str(len(run.left_out)),
                dash if run.cost is None else _num(run.cost, 2, ru),
                dash if run.distance is None else _num(run.distance, 2, ru),
                dash if run.vehicles is None else str(run.vehicles),
                dash if run.empty_km is None else _num(run.empty_km, 1, ru),
                dash if run.seconds is None else _num(run.seconds, 2, ru),
            ]
        row = [_cell(run.day), _cell(_name(run.method)), *cells, _cell(_note(run, ru))]
        lines.append("| " + " | ".join(row) + " |")
    return lines


def _paired_table(cmp: Comparison, ru: bool) -> list[str]:
    if ru:
        head = (
            "| Метод | Показатель | n | Лучше / вровень / хуже | Средняя разность, % "
            "| Медиана, % | 95% ДИ, % | p, знаковый тест | p, Уилкоксон | Вне расчёта |"
        )
    else:
        head = (
            "| Method | Metric | n | Wins / ties / losses | Mean difference, % "
            "| Median, % | 95% CI, % | p, sign test | p, Wilcoxon | Excluded |"
        )
    lines = [head, "| --- | --- | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    dash = "—"
    for pair in cmp.paired:
        metric = {"cost": "стоимость", "distance": "пробег"}[pair.metric] if ru else pair.metric
        mean = median = ci = sign_p = wilcoxon = dash
        if pair.mean_pct is not None and pair.median_pct is not None:
            mean = _num(pair.mean_pct, 2, ru, sign=True)
            median = _num(pair.median_pct, 2, ru, sign=True)
        if pair.ci_pct is not None:
            lo, hi = (_num(x, 2, ru, sign=True) for x in pair.ci_pct)
            ci = f"[{lo}; {hi}]" if ru else f"[{lo}, {hi}]"
        if pair.sign_p is not None:
            sign_p = _p(pair.sign_p, ru)
        if pair.wilcoxon is not None:
            wilcoxon = _p(pair.wilcoxon.p_value, ru)
            if pair.wilcoxon.method == "normal":
                wilcoxon += " (норм.)" if ru else " (normal)"
        row = [
            _cell(_name(pair.method)),
            metric,
            str(pair.n),
            f"{pair.wins} / {pair.ties} / {pair.losses}",
            mean,
            median,
            ci,
            sign_p,
            wilcoxon,
            str(pair.excluded),
        ]
        lines.append("| " + " | ".join(row) + " |")
    return lines


def _why_out(run: Run, ru: bool) -> str | None:
    """Why a run cannot be scored, or ``None`` if it can."""
    if run.skipped is not None:
        return "нет плана" if ru else "no plan"
    if not run.feasible:
        return "план нарушает правила" if ru else "the plan breaks a rule"
    if not run.complete:
        return "не все обязательные заказы" if ru else "mandatory orders left out"
    return None


def _excluded_lines(cmp: Comparison, ru: bool) -> list[str]:
    """For each method, the days left out of its statistics and why."""
    index = {(run.day, run.method): run for run in cmp.runs}
    lines: list[str] = []
    for label in cmp.labels:
        days: list[str] = []
        for pair in cmp.paired:
            if pair.method == label:
                days += [d for d in pair.excluded_days if d not in days]
        if not days:
            continue
        reasons = []
        for day in days:
            why = []
            for who in (label, cmp.reference):
                run = index.get((day, who))
                text = None if run is None else _why_out(run, ru)
                if text is not None:
                    why.append(f"{_name(who)}: {text}")
            if not why:
                why.append("нулевое значение эталона" if ru else "the reference value is zero")
            reasons.append(f"{_cell(day)} ({'; '.join(why)})")
        lead = "вне расчёта" if ru else "left out"
        lines.append(f"- {_cell(_name(label))}, {lead}: " + ", ".join(reasons) + ".")
    return lines


#: Per metric and language: the method better, the method worse (with the
#: reference after them), then the same two words alone.
_WORDS = {
    ("cost", True): ("дешевле", "дороже", "дешевле", "дороже"),
    ("distance", True): ("проезжает меньше", "проезжает больше", "меньше", "больше"),
    ("cost", False): ("is cheaper than", "is more expensive than", "cheaper", "more expensive"),
    ("distance", False): ("drives less than", "drives more than", "less", "more"),
}


def _span(lo: float, hi: float, digits: int, ru: bool) -> str:
    a, b = _num(lo, digits, ru), _num(hi, digits, ru)
    if lo >= 0.0:
        return f"{a}{RANGE}{b}"
    return f"от {a} до {b}" if ru else f"from {a} to {b}"


def _conclusion(pair: Paired, ru: bool) -> str:
    """What the two tests allow one to say at the 5% level."""
    assert pair.sign_p is not None and pair.wilcoxon is not None
    untied = pair.wins + pair.losses
    best = sign_test(untied, 0)
    if best >= 0.05:
        if ru:
            return (
                f"Дней без ничьей: {untied}; даже выигрыш во всех дал бы по знаковому тесту "
                f"{_p_is(best, ru)}: для вывода на уровне 5% дней слишком мало."
            )
        return (
            f"Days that are not ties: {untied}; even winning all of them would give "
            f"{_p_is(best, ru)} by the sign test: too few days for a conclusion at the 5% level."
        )
    by_sign = pair.sign_p < 0.05
    by_rank = pair.wilcoxon.p_value < 0.05
    if by_sign and by_rank:
        if ru:
            return "Знаковый тест и критерий Уилкоксона отвергают равенство методов на уровне 5%."
        return "Both tests reject equal performance at the 5% level."
    if not by_sign and not by_rank:
        if ru:
            return (
                "Ни один тест не отвергает равенство на уровне 5%: "
                "на этих днях разница может быть случайной."
            )
        return (
            "Neither test rejects equal performance at the 5% level: "
            "on these days the difference may be chance."
        )
    if ru:
        return "Тесты расходятся на уровне 5%: чтобы решить, нужны ещё дни."
    return "The tests disagree at the 5% level: more days are needed to decide."


def _reading(pair: Paired, ru: bool) -> str:
    """One plain sentence or two from the numbers of one paired row."""
    a, b = _name(pair.method), _name(pair.reference)
    cost = pair.metric == "cost"
    if pair.n == 0:
        if ru:
            what = "стоимость" if cost else "пробег"
            return (
                f"{a} против {b}, {what}: нет ни одного дня, где и план метода, и план "
                "эталона проверены и обслуживают все обязательные заказы."
            )
        what = "cost" if cost else "distance"
        return (
            f"{a} against {b}, {what}: no day on which both plans are verified "
            "and serve every mandatory order."
        )
    if pair.wins == 0 and pair.losses == 0:
        if ru:
            what = "по стоимости" if cost else "по пробегу"
            return f"{a} и {b} не различаются {what} ни в одном из дней сравнения (n = {pair.n})."
        what = "cost" if cost else "distance"
        return f"{a} and {b} have the same {what} on every compared day (n = {pair.n})."
    assert pair.mean_pct is not None and pair.ci_pct is not None
    assert pair.sign_p is not None and pair.wilcoxon is not None
    head_better, head_worse, short_better, short_worse = _WORDS[(pair.metric, ru)]
    better = pair.wins >= pair.losses
    count = pair.wins if better else pair.losses
    mean, (lo, hi) = pair.mean_pct, pair.ci_pct
    # Say the mean as a size in the direction it points, with its interval.
    mean_better = mean < 0.0
    size, low, high = (-mean, -hi, -lo) if mean_better else (mean, lo, hi)
    digits = 1 if size >= 1.0 else 2
    ci = _span(low, high, digits, ru)
    amount = _num(size, digits, ru)
    if ru:
        days = "дне" if count % 10 == 1 and count % 100 != 11 else "днях"
        line = f"{a} {head_better if better else head_worse} {b} в {count} {days} из {pair.n}"
        if mean == 0.0:
            line += ", в среднем разницы нет"
        elif mean_better == better:
            line += f", в среднем на {amount}% (95% ДИ {ci}%)"
        else:
            word = short_better if mean_better else short_worse
            line += f", но в среднем {word} на {amount}% (95% ДИ {ci}%)"
        line += (
            f", {_p_is(pair.sign_p, ru)} по знаковому тесту, "
            f"{_p_is(pair.wilcoxon.p_value, ru)} по критерию Уилкоксона"
        )
        if pair.wilcoxon.method == "normal":
            line += " (нормальное приближение)"
    else:
        line = f"{a} {head_better if better else head_worse} {b} on {count} of {pair.n} days"
        if mean == 0.0:
            line += ", with no difference on average"
        elif mean_better == better:
            line += f", by {amount}% on average (95% CI {ci}%)"
        else:
            word = short_better if mean_better else short_worse
            line += f", but {word} by {amount}% on average (95% CI {ci}%)"
        line += (
            f", {_p_is(pair.sign_p, ru)} by the sign test, "
            f"{_p_is(pair.wilcoxon.p_value, ru)} by the Wilcoxon signed-rank test"
        )
        if pair.wilcoxon.method == "normal":
            line += " (normal approximation)"
    return f"{line}. {_conclusion(pair, ru)}"


def _settings(cmp: Comparison, ru: bool) -> str:
    parts: list[str] = []
    seconds = _num(cmp.time_limit, 1, ru)
    if cmp.methods:
        if ru:
            parts.append(f"лимит времени на день и метод: {seconds} с")  # noqa: RUF001 (seconds)
        else:
            parts.append(f"time limit per day and method: {seconds} s")
    if "alns" in cmp.methods or "exact" in cmp.methods:
        no_cap = "без предела" if ru else "no cap"
        its = no_cap if cmp.iterations is None else str(cmp.iterations)
        parts.append(f"итераций ALNS: {its}" if ru else f"ALNS iterations: {its}")
        parts.append(f"сид {cmp.seed}" if ru else f"seed {cmp.seed}")
    if "exact" in cmp.methods:
        cap = cmp.exact_cap
        if ru:
            # Genitive after "up to": 21 orders take the singular, 30 the plural.
            noun = "заказа" if cap % 10 == 1 and cap % 100 != 11 else "заказов"
            parts.append(f"точный метод: до {cap} {noun}")
        else:
            parts.append(f"exact method: up to {cap} orders")
    if not parts:
        return ""
    text = "; ".join(parts)
    return text[0].upper() + text[1:] + "."


def to_markdown(cmp: Comparison, lang: str = "ru") -> str:
    """The comparison as a report: the runs, the paired statistics and what they say.

    Russian by default, with decimal commas; ``lang="en"`` for English.
    """
    ru = lang == "ru"
    ref = _cell(_name(cmp.reference))
    n = len(cmp.days)
    if ru:
        lines = [
            "# Сравнение методов",
            "",
            f"Дней: {n}; эталон: {ref}. Каждый план, свой или внешний, проверен одним "
            "верификатором (`mobiroute.vrp.verify`) и оценён одной моделью стоимости; "
            "план, нарушающий правила, показан, но в попарное сравнение не входит.",
        ]
    else:
        lines = [
            "# Comparison of methods",
            "",
            f"Days: {n}; reference: {ref}. Every plan, the engine's or an outside one, is "
            "checked by the same verifier (`mobiroute.vrp.verify`) and priced by the same cost "
            "model; a plan that breaks a rule is shown but kept out of the paired comparison.",
        ]
    settings = _settings(cmp, ru)
    if settings:
        lines += ["", settings]
    lines += ["", "## Прогоны" if ru else "## Runs", "", *_runs_table(cmp, ru)]
    if not cmp.paired:
        lines += [
            "",
            "Один план на день: попарного сравнения нет."
            if ru
            else "One plan per day: there is nothing to pair.",
            "",
        ]
        return "\n".join(lines)
    if ru:
        lines += [
            "",
            f"## Попарное сравнение, эталон: {ref}",
            "",
            "Для каждого дня считается относительная разность r = (x - y) / y, где x — "
            "значение метода, y — эталона; r < 0: метод лучше. Учитываются дни, где и план "
            "метода, и план эталона проверены и обслуживают все обязательные заказы; "
            "ничья: |r| < 1e-9. "
            "Интервал — 95% перцентильный бутстреп средней (10 000 выборок, "
            "фиксированный сид).",
        ]
    else:
        lines += [
            "",
            f"## Paired with the reference: {ref}",
            "",
            "Each day gives the relative difference r = (x - y) / y, where x is the method's "
            "value and y the reference's; r < 0 means the method is better. Only days on which "
            "both plans are verified and serve every mandatory order count; a tie is "
            "|r| < 1e-9. The interval is the 95% percentile bootstrap of the mean "
            "(10,000 resamples, fixed seed).",
        ]
    lines += ["", *_paired_table(cmp, ru)]
    if any(p.wilcoxon is not None and p.wilcoxon.method == "normal" for p in cmp.paired):
        lines += [
            "",
            "(норм.) — нормальное приближение: дней без ничьей больше 25 или среди |r| есть равные."
            if ru
            else "(normal): the normal approximation, used above 25 untied days or when "
            "values of |r| are equal.",
        ]
    excluded = _excluded_lines(cmp, ru)
    if excluded:
        lines += ["", *excluded]
    lines += ["", "## Как читать" if ru else "## Reading", ""]
    lines += [f"- {_reading(pair, ru)}" for pair in cmp.paired]
    lines.append("")
    return "\n".join(lines)


def _r(x: float | None, digits: int) -> float | None:
    return None if x is None else round(x, digits)


def to_dict(cmp: Comparison) -> dict[str, object]:
    """The comparison for JSON: settings, every run, every paired row with its days."""
    return {
        "days": list(cmp.days),
        "methods": list(cmp.methods),
        "external": list(cmp.external),
        "reference": cmp.reference,
        "settings": {
            "time_limit": cmp.time_limit,
            "iterations": cmp.iterations,
            "seed": cmp.seed,
            "exact_cap": cmp.exact_cap,
            "tie": TIE,
            "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "bootstrap_seed": BOOTSTRAP_SEED,
        },
        "runs": [
            {
                "day": run.day,
                "method": run.method,
                "external": run.external,
                "skipped": run.skipped,
                "note": run.note,
                "verified": run.verified,
                "feasible": run.feasible,
                "complete": run.complete,
                "orders": run.orders,
                "served": run.served,
                "unassigned_mandatory": list(run.left_out),
                "violations": list(run.violations),
                "cost": _r(run.cost, 4),
                "distance": _r(run.distance, 4),
                "vehicles": run.vehicles,
                "empty_km": _r(run.empty_km, 4),
                "seconds": _r(run.seconds, 3),
            }
            for run in cmp.runs
        ],
        "paired": [_paired_dict(pair) for pair in cmp.paired],
    }


def _paired_dict(pair: Paired) -> dict[str, object]:
    w = pair.wilcoxon
    return {
        "method": pair.method,
        "reference": pair.reference,
        "metric": pair.metric,
        "n": pair.n,
        "wins": pair.wins,
        "ties": pair.ties,
        "losses": pair.losses,
        "excluded": pair.excluded,
        "excluded_days": list(pair.excluded_days),
        "mean_pct": _r(pair.mean_pct, 4),
        "median_pct": _r(pair.median_pct, 4),
        "ci95_pct": None if pair.ci_pct is None else [round(x, 4) for x in pair.ci_pct],
        "sign_p": pair.sign_p,
        "wilcoxon": None
        if w is None
        else {
            "n": w.n,
            "w_plus": w.w_plus,
            "w_minus": w.w_minus,
            "p": w.p_value,
            "method": w.method,
            "tied_ranks": w.tied_ranks,
            "z": _r(w.z, 4),
        },
        "days": [
            {
                "day": d,
                "value": round(x, 4),
                "reference": round(y, 4),
                "diff_pct": round(100 * r, 4),
            }
            for d, x, y, r in zip(
                pair.days, pair.values, pair.reference_values, pair.diffs, strict=True
            )
        ],
    }


__all__ = [
    "BOOTSTRAP_RESAMPLES",
    "BOOTSTRAP_SEED",
    "EXACT_CAP",
    "METHODS",
    "METHOD_NAMES",
    "METRICS",
    "NO_PLAN",
    "TIE",
    "WILCOXON_EXACT_MAX",
    "Comparison",
    "Paired",
    "Run",
    "WilcoxonResult",
    "bootstrap_mean_ci",
    "compare",
    "paired_statistics",
    "sign_test",
    "to_dict",
    "to_markdown",
    "wilcoxon_signed_rank",
]
