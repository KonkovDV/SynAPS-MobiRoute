"""`vrp-solve --solver auto`: the method follows the size of the day and the budget.

Up to 16 orders with at least 10 s of budget the exact mode runs (CP-SAT
warm-started from ALNS, the cheapest verified plan kept); above that size, on
a shorter budget or when prices are asked for, ALNS runs. The choice and its
reason are printed before the summary, so a dispatcher sees why.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mobiroute.cli import main
from mobiroute.vrp.generators import random_instance
from mobiroute.vrp.io import instance_to_json

ROOT = Path(__file__).resolve().parents[1]


def _small_day(tmp_path: Path) -> Path:
    inst = random_instance(102, n_requests=6, n_types=2, ride_share=0.4, penalty=1000.0)
    path = tmp_path / "small.json"
    path.write_text(instance_to_json(inst), encoding="utf-8")
    return path


def test_auto_takes_the_exact_mode_on_a_small_day(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        ["vrp-solve", "--instance", str(_small_day(tmp_path)), "--solver", "auto",
         "--time-limit", "12", "--out-dir", str(tmp_path / "out")]
    )  # fmt: skip
    out = capsys.readouterr().out
    assert code == 0
    assert "метод: точный (CP-SAT, тёплый старт от ALNS) — заказов 6, не больше 16" in out
    assert "бюджет 12,0 с" in out  # noqa: RUF001 (seconds)
    assert "CP-SAT OPTIMAL" in out
    verdict = json.loads((tmp_path / "out" / "verdict.json").read_text("utf-8"))
    assert verdict["feasible"]


def test_auto_keeps_alns_above_sixteen_orders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        ["vrp-solve", "--generate", "cargo", "--orders", "20", "--iterations", "200",
         "--solver", "auto", "--out-dir", str(tmp_path / "out")]
    )  # fmt: skip
    out = capsys.readouterr().out
    assert code == 0
    assert "метод: ALNS — заказов 20, больше 16" in out
    assert "ALNS, 200 итераций" in out and "CP-SAT" not in out


def test_auto_keeps_alns_on_a_short_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        ["vrp-solve", "--instance", str(_small_day(tmp_path)), "--solver", "auto",
         "--time-limit", "4", "--lang", "en", "--out-dir", str(tmp_path / "out")]
    )  # fmt: skip
    out = capsys.readouterr().out
    assert code == 0
    assert "method: ALNS: a budget of 4 s, under the 10 s two CP-SAT runs need" in out
    assert "CP-SAT" not in out.split("\n", 1)[1]


def test_auto_keeps_alns_when_prices_are_asked_for(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    example = ROOT / "examples" / "chelny-day.geo.json"
    code = main(
        ["vrp-solve", "--geo", str(example), "--iterations", "300", "--prices",
         "--solver", "auto", "--out-dir", str(tmp_path / "out")]
    )  # fmt: skip
    out = capsys.readouterr().out
    assert code == 0
    assert "метод: ALNS — для цен нужен пул маршрутов ALNS" in out
    assert (tmp_path / "out" / "prices.json").is_file()


@pytest.mark.parametrize(
    ("orders", "time_limit", "prices", "method", "reason"),
    [
        (16, 10.0, False, "exact", "fits"),
        (17, 60.0, False, "alns", "size"),
        (16, 9.99, False, "alns", "budget"),
        (1, None, False, "exact", "fits"),
        (3, 60.0, True, "alns", "prices"),
        (500, 2.0, False, "alns", "size"),
    ],
)
def test_the_choice_at_the_thresholds(
    orders: int, time_limit: float | None, prices: bool, method: str, reason: str
) -> None:
    from mobiroute.vrp.method import DEFAULT_BUDGET, REASONS, choose_method

    choice = choose_method(orders, time_limit, prices=prices)
    assert (choice.method, choice.reason) == (method, reason)
    assert choice.reason in REASONS
    assert choice.budget == (DEFAULT_BUDGET if time_limit is None else time_limit)


def test_the_choice_explains_itself_in_both_languages() -> None:
    from mobiroute.vrp.method import EXACT_MAX_ORDERS, choose_method, explain

    for args in ((8, 30.0, False), (40, 30.0, False), (8, 5.0, False), (8, 30.0, True)):
        choice = choose_method(args[0], args[1], prices=args[2])
        ru, en = explain(choice, "ru"), explain(choice, "en")
        assert ru.startswith("метод: ") and en.startswith("method: ")
        if choice.reason in ("size", "fits"):
            assert str(EXACT_MAX_ORDERS) in ru and str(EXACT_MAX_ORDERS) in en
    fields = choose_method(8, 30.0).to_dict()
    assert fields["method"] == "exact" and fields["reason"] == "fits"
    assert fields["exact_max_orders"] == EXACT_MAX_ORDERS


def _rules_cases() -> list[tuple[str, object]]:
    from dataclasses import replace

    from mobiroute.vrp.model import BreakRule, SpeedProfile, add_reload_stops

    base = random_instance(103, n_requests=12, n_types=2, ride_share=0.0, penalty=1000.0)
    rest = BreakRule(270.0, 45.0, split=(15.0, 30.0))
    rush = SpeedProfile(starts=(0.0, 480.0, 600.0), factors=(1.0, 0.6, 1.0))
    return [
        (
            "rests",
            replace(
                base, vehicle_types=tuple(replace(vt, breaks=rest) for vt in base.vehicle_types)
            ),
        ),
        ("trips", add_reload_stops(base, base.vehicle_types[0].id, 2, 15.0)),
        (
            "traffic",
            replace(
                base,
                profiles={k: replace(p, speed=rush) for k, p in base.profiles.items()},
            ),
        ),
        ("duty", replace(base, time_cost="duty")),
    ]


@pytest.mark.parametrize(
    ("rule", "inst"), _rules_cases(), ids=lambda v: v if isinstance(v, str) else ""
)
def test_rules_the_exact_model_leaves_out_send_the_day_to_alns(rule: str, inst: object) -> None:
    """A small day with a rule CP-SAT does not model must not be sent to CP-SAT.

    Before the fix a 12-order day with an Order 160 rest got the exact mode,
    which refused it with ``EXACT_REST_RULES_UNSUPPORTED``.
    """
    from mobiroute.vrp.method import choose_for, exact_rules, explain
    from mobiroute.vrp.model import Instance

    assert isinstance(inst, Instance)
    assert exact_rules(inst) == (rule,)
    choice = choose_for(inst, 30.0)
    assert (choice.method, choice.reason, choice.rules) == ("alns", "rules", (rule,))
    assert "точная модель не учитывает" in explain(choice, "ru")
    assert "the exact model leaves out" in explain(choice, "en")


def test_auto_solves_a_small_day_with_a_rest_rule(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from mobiroute.vrp.model import Instance

    inst = dict(_rules_cases())["rests"]
    assert isinstance(inst, Instance)
    path = tmp_path / "rests.json"
    path.write_text(instance_to_json(inst), encoding="utf-8")
    code = main(
        [
            "vrp-solve",
            "--instance",
            str(path),
            "--solver",
            "auto",
            "--time-limit",
            "12",
            "--iterations",
            "300",
            "--out-dir",
            str(tmp_path / "out"),
        ]
    )
    out = capsys.readouterr().out
    assert "метод: ALNS — точная модель не учитывает перерывы водителя" in out
    assert "CP-SAT" not in out
    assert code in (0, 3)
    plan = json.loads((tmp_path / "out" / "solution.json").read_text(encoding="utf-8"))
    assert plan
