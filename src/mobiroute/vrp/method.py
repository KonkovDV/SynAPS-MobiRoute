"""Which method to run on a day: the exact mode or ALNS.

The exact mode (CP-SAT warm-started from the ALNS plan, the cheapest verified
plan kept) pays off on small days with a few seconds to spare; above that, the
model grows with the square of the stops and the budget is better spent on
ALNS. The CP-SAT model also leaves out some rules of the day (driver rests,
several trips per shift, time-of-day traffic, a shift paid from departure to
return); a day with any of them goes to ALNS, which keeps them all. The CLI
(``vrp-solve --solver auto``) and the HTTP service (``"solver": "auto"``) take
the same decision from here, so a day gets the same method whichever way it
arrives.

Evidence for the thresholds: at 8 orders CP-SAT proves the optimum on 40 of
40 random instances in under two seconds on average; at 14 orders proofs are
rare in 20 s, and the exact mode is worth its time for its start, the best of
four ALNS runs, which misses the best known plan far less often than one run
(``docs/benchmarks/exact-vs-alns.md``, ``docs/benchmarks/warm-start.md``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobiroute.vrp.model import Instance

# The exact mode up to this many orders, ALNS above.
EXACT_MAX_ORDERS = 16
# Below this budget the two CP-SAT runs would get a few seconds each: too short
# to improve on ALNS, so ALNS gets the whole budget.
EXACT_MIN_SECONDS = 10.0
# The exact mode's budget when the caller gives none.
DEFAULT_BUDGET = 60.0

# Why the method was picked: a stable code for programs, the words for people.
REASONS = ("prices", "rules", "size", "budget", "fits")
# Rules of a day the CP-SAT model leaves out (``Instance.require_core_model``
# and the operating-time objective of ``solve_exact``).
EXACT_RULES = ("rests", "trips", "traffic", "duty")

_RULE_RU = {
    "rests": "перерывы водителя",
    "trips": "несколько рейсов за смену",
    "traffic": "пробки по времени суток",
    "duty": "оплату смены от выезда до возврата",
}
_RULE_EN = {
    "rests": "driver rests",
    "trips": "several trips per shift",
    "traffic": "time-of-day traffic",
    "duty": "a shift paid from departure to return",
}


@dataclass(frozen=True)
class MethodChoice:
    """The method for a day and the reason for it.

    ``method`` is ``"exact"`` or ``"alns"``; ``reason`` is one of ``REASONS``:
    ``prices`` (prices need the ALNS route pool), ``rules`` (the day has a
    rule the exact model leaves out, named in ``rules``), ``size`` (more
    orders than ``EXACT_MAX_ORDERS``), ``budget`` (less time than
    ``EXACT_MIN_SECONDS``) or ``fits`` (the day fits the exact mode).
    """

    method: str
    reason: str
    orders: int
    budget: float
    rules: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict[str, object]:
        """The choice as JSON fields, thresholds included, for an API response."""
        return {
            "method": self.method,
            "reason": self.reason,
            "rules": list(self.rules),
            "orders": self.orders,
            "budget_s": self.budget,
            "exact_max_orders": EXACT_MAX_ORDERS,
            "exact_min_seconds": EXACT_MIN_SECONDS,
        }


def exact_rules(inst: Instance) -> tuple[str, ...]:
    """The rules of this day the exact model leaves out, in ``EXACT_RULES`` order."""
    found = {
        "rests": inst.has_rest_rules,
        "trips": inst.has_reloads,
        "traffic": inst.has_traffic,
        "duty": inst.time_cost != "operating",
    }
    return tuple(rule for rule in EXACT_RULES if found[rule])


def choose_method(
    orders: int,
    time_limit: float | None,
    *,
    prices: bool = False,
    rules: tuple[str, ...] = (),
) -> MethodChoice:
    """Pick the exact mode or ALNS for a day of ``orders`` orders.

    Prices need the route pool of ALNS, so ``prices`` keeps ALNS at any size;
    so do ``rules`` the exact model leaves out (see ``exact_rules``). Then the
    size decides, then the budget; without ``time_limit`` the exact mode has
    its default of ``DEFAULT_BUDGET`` seconds.
    """
    budget = DEFAULT_BUDGET if time_limit is None else float(time_limit)
    if prices:
        return MethodChoice("alns", "prices", orders, budget, rules)
    if rules:
        return MethodChoice("alns", "rules", orders, budget, rules)
    if orders > EXACT_MAX_ORDERS:
        return MethodChoice("alns", "size", orders, budget)
    if budget < EXACT_MIN_SECONDS:
        return MethodChoice("alns", "budget", orders, budget)
    return MethodChoice("exact", "fits", orders, budget)


def choose_for(inst: Instance, time_limit: float | None, *, prices: bool = False) -> MethodChoice:
    """``choose_method`` for an instance: its size and the rules it carries."""
    return choose_method(inst.n_requests, time_limit, prices=prices, rules=exact_rules(inst))


def _num_ru(x: float) -> str:
    """One decimal with a comma, as Russian text writes numbers."""
    return f"{x:.1f}".replace(".", ",")


def explain(choice: MethodChoice, lang: str = "ru") -> str:
    """The choice in one line, in Russian (``"ru"``) or English."""
    n, limit, b = choice.orders, EXACT_MAX_ORDERS, choice.budget
    if lang == "ru":
        if choice.reason == "prices":
            return "метод: ALNS — для цен нужен пул маршрутов ALNS"
        if choice.reason == "rules":
            named = ", ".join(_RULE_RU[r] for r in choice.rules)
            return f"метод: ALNS — точная модель не учитывает {named}"
        if choice.reason == "size":
            return (
                f"метод: ALNS — заказов {n}, больше {limit}: точная модель на таком "
                "размере не успевает"
            )
        if choice.reason == "budget":
            return (
                f"метод: ALNS — бюджет {_num_ru(b)} с, меньше "  # noqa: RUF001 (seconds)
                f"{EXACT_MIN_SECONDS:g} с для двух прогонов CP-SAT"  # noqa: RUF001 (seconds)
            )
        return (
            f"метод: точный (CP-SAT, тёплый старт от ALNS) — заказов {n}, не больше "
            f"{limit}; бюджет {_num_ru(b)} с"  # noqa: RUF001 (seconds)
        )
    if choice.reason == "prices":
        return "method: ALNS: prices need the ALNS route pool"
    if choice.reason == "rules":
        named = ", ".join(_RULE_EN[r] for r in choice.rules)
        return f"method: ALNS: the exact model leaves out {named}"
    if choice.reason == "size":
        return f"method: ALNS: {n} orders, above {limit}, too many for the exact model"
    if choice.reason == "budget":
        return (
            f"method: ALNS: a budget of {b:g} s, under the "
            f"{EXACT_MIN_SECONDS:g} s two CP-SAT runs need"
        )
    return (
        f"method: exact (CP-SAT warm-started from ALNS): {n} orders, at most "
        f"{limit}; a budget of {b:g} s"
    )
