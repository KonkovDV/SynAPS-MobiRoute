"""Checking a plan made elsewhere: the plan reader, the certificate text, `vrp-verify`.

A carrier's own plan, or one from another solver, is read from JSON and goes
through the same verifier as the engine's plans. The certificate of a route
with no schedule is printed in words, with the minutes that make it up.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from mobiroute.cli import main
from mobiroute.vrp.io import instance_from_json
from mobiroute.vrp.model import (
    BreakRule,
    Instance,
    Node,
    Request,
    VehicleType,
    single_profile,
)
from mobiroute.vrp.schedule import describe, route_timing
from mobiroute.vrp.solution import Route, Solution
from mobiroute.vrp.verify import verify

ROOT = Path(__file__).resolve().parents[1]
TRANSFER = ROOT / "examples" / "transfer.json"
TRANSFER_PLAN = ROOT / "examples" / "transfer-plan.json"


def _two_rest_day() -> Instance:
    """Legs of 200, 200 and 140 minutes: legal with two rests, not with one."""
    time = ((0.0, 200.0, 140.0), (200.0, 0.0, 200.0), (140.0, 200.0, 0.0))
    nodes = (Node(0, 0.0, 2000.0), Node(1, 0.0, 2000.0), Node(2, 0.0, 2000.0))
    reqs = (Request("o1", None, 1, (1.0,)), Request("o2", None, 2, (1.0,)))
    van = VehicleType("van", (10.0,), breaks=BreakRule(270.0, 45.0))
    return Instance("two-rests", nodes, reqs, (van,), single_profile(time))


def test_a_route_needing_two_rests_is_short_by_the_best_cut() -> None:
    # Cuts after 0, 200, 400 and 540 minutes leave stints of at most 540, 340,
    # 400 and 540: the best is 340, 70 over the limit. Before the fix the
    # certificate said max(legs) - D = -70, a negative deficit.
    inst = _two_rest_day()
    timing = route_timing(inst, 0, [1, 2])
    assert not timing.feasible and timing.infeasibility is not None
    assert timing.infeasibility.labels == ("DRIVING",)
    assert timing.infeasibility.short_by == pytest.approx(70.0)
    verdict = verify(inst, Solution([Route(0, [1, 2])]))
    assert not verdict.feasible
    assert "SCHEDULE:0:short_by=70.00:DRIVING" in verdict.violations


def test_driving_before_the_snapshot_counts_in_the_deficit() -> None:
    # 300 minutes already driven, D = 270, then 60 out and 60 back: 420 in
    # all, under the daily 540, but even a rest at once leaves a stint of 300.
    time = ((0.0, 60.0), (60.0, 0.0))
    van = VehicleType("van", (10.0,), breaks=BreakRule(270.0, 45.0), prior_driving=300.0)
    inst = Instance(
        "snapshot",
        (Node(0, 0.0, 2000.0), Node(1, 0.0, 2000.0)),
        (Request("o1", None, 1, (1.0,)),),
        (van,),
        single_profile(time),
    )
    timing = route_timing(inst, 0, [1])
    assert not timing.feasible and timing.infeasibility is not None
    assert timing.infeasibility.labels == ("DRIVING",)
    assert timing.infeasibility.short_by == pytest.approx(30.0)


def test_every_certificate_deficit_is_positive() -> None:
    # A certificate names minutes the route is short by; zero or less would
    # say the route fits. Sweep the leg lengths around the limit.
    for a in range(120, 280, 20):
        for b in range(120, 280, 20):
            time = ((0.0, a, 140.0), (a, 0.0, b), (140.0, b, 0.0))
            nodes = (Node(0, 0.0, 3000.0), Node(1, 0.0, 3000.0), Node(2, 0.0, 3000.0))
            reqs = (Request("o1", None, 1, (1.0,)), Request("o2", None, 2, (1.0,)))
            van = VehicleType("van", (10.0,), breaks=BreakRule(270.0, 45.0))
            inst = Instance("sweep", nodes, reqs, (van,), single_profile(time))
            timing = route_timing(inst, 0, [1, 2])
            if not timing.feasible:
                assert timing.infeasibility is not None
                assert timing.infeasibility.short_by > 0.0, (a, b, timing.infeasibility)


def _transfer() -> Instance:
    return instance_from_json(TRANSFER.read_text(encoding="utf-8"))


def test_certificate_lines_carry_the_minutes_in_both_languages() -> None:
    inst = _transfer()
    timing = route_timing(inst, 0, [1, 2])
    assert not timing.feasible and timing.infeasibility is not None
    assert timing.infeasibility.short_by == pytest.approx(8.8)
    labels = timing.infeasibility.labels
    ru = describe(inst, labels, lang="ru", vehicle_type=0, clock=True)
    en = describe(inst, labels, lang="en", vehicle_type=0, clock=True)
    assert "Поставщик → Клиент: обслуживание 26 мин, переезд 162,8 мин" in ru
    assert "Клиент: начало не позже 12:00" in ru
    assert "Поставщик: начало не раньше 09:00" in ru
    assert "Поставщик → Клиент: 26 min service, 162.8 min drive" in en
    # The minutes add up to the deficit: 09:00 + 26 + 162.8 - 12:00.
    assert timing.infeasibility.short_by == pytest.approx(540 + 26 + 162.8 - 720)


def test_describe_names_each_rule_and_keeps_unknown_labels() -> None:
    inst = _two_rest_day()
    van = replace(inst.vehicle_types[0], max_duration=600.0)
    inst = replace(inst, vehicle_types=(van,))
    ru = describe(
        inst, ["DRIVING", "DURATION", "TRAFFIC", "SOMETHING:1"], lang="ru", vehicle_type=0
    )
    assert ru[0] == ("за рулём не больше 270 мин подряд и 540 мин в сутки, один перерыв на маршрут")
    assert ru[1] == "лимит длительности смены 600 мин"
    assert ru[2] == "скорость по часам суток (пробки)"
    assert ru[3] == "SOMETHING:1"
    # Without the vehicle the reading stays general, never invents numbers.
    assert describe(inst, ["DRIVING"], lang="en") == ["driving time limit"]


def test_a_shift_bound_applies_only_at_the_depots() -> None:
    inst = _transfer()
    van = replace(inst.vehicle_types[0], shift_start=420.0, shift_end=1000.0)
    inst = replace(inst, vehicle_types=(van,))
    lines = describe(
        inst, ["EARLIEST:0", "LATEST:0", "LATEST:2"], lang="en", vehicle_type=0, clock=True
    )
    assert lines == [
        "Склад cannot start before 07:00",
        "Склад must start by 16:40",
        "Клиент must start by 12:00",
    ]


@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        (("nodez",), [], "VRP_JSON_UNKNOWN_FIELD:nodez"),
        (
            ("vehicle_types", 0, "break"),
            {"max_driving": 270, "duration": 45},
            "VRP_JSON_UNKNOWN_FIELD:vehicle_types.truck.break",
        ),
        (("requests", 0, "maxride"), 60, "VRP_JSON_UNKNOWN_FIELD:requests.T1.maxride"),
    ],
)
def test_engine_json_refuses_unknown_keys(
    path: tuple[object, ...], value: object, code: str
) -> None:
    data = json.loads(TRANSFER.read_text(encoding="utf-8"))
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(ValueError, match=f"^{re.escape(code)}$"):
        instance_from_json(json.dumps(data))


def test_plan_json_round_trip() -> None:
    inst = _transfer()
    plan = Solution([Route(0, [1, 2])])
    back = Solution.from_json(plan.to_json(inst), inst)
    assert [(r.vehicle_type, list(r.nodes)) for r in back.routes] == [(0, [1, 2])]
    assert back.unassigned == plan.unassigned


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("not json", "PLAN_JSON_INVALID"),
        ("{}", "PLAN_ROUTES_MISSING"),
        ('{"routes": [1]}', "PLAN_ROUTE_INVALID"),
        (
            '{"routes": [{"vehicle_type": "spaceship", "nodes": [1, 2]}]}',
            "PLAN_UNKNOWN_VEHICLE_TYPE:spaceship",
        ),
        ('{"routes": [{"vehicle_type": "truck", "nodes": [1, 2.0]}]}', "PLAN_NODE_INVALID"),
        ('{"routes": [{"vehicle_type": "truck", "nodes": [1, true]}]}', "PLAN_NODE_INVALID"),
        ('{"routes": [], "unassigned": "T1"}', "PLAN_UNASSIGNED_INVALID"),
        ('{"routes": [], "unassigned": ["nope"]}', "PLAN_UNKNOWN_ORDER:nope"),
    ],
)
def test_plan_reader_refuses_with_a_code(text: str, code: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(code)}"):
        Solution.from_json(text, _transfer())


def test_a_rule_breaking_plan_reaches_the_verifier() -> None:
    # Reading checks the shape of the file; the rules are the verifier's.
    plan = Solution.from_json(
        '{"routes": [{"vehicle_type": "truck", "nodes": [2, 1]}]}', _transfer()
    )
    verdict = verify(_transfer(), plan)
    assert not verdict.feasible
    assert any(v.startswith("DELIVERY_BEFORE_PICKUP") for v in verdict.violations)


def test_vrp_verify_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = main(
        [
            "vrp-verify",
            "--instance",
            str(TRANSFER),
            "--plan",
            str(TRANSFER_PLAN),
            "--out-dir",
            str(tmp_path / "bad"),
        ]
    )
    assert bad == 2
    out = capsys.readouterr().out
    assert "не хватает 8,8 мин" in out
    verdict = json.loads((tmp_path / "bad" / "verdict.json").read_text(encoding="utf-8"))
    assert verdict["feasible"] is False
    assert verdict["certificates"][0]["short_by"] == pytest.approx(8.8)

    # Opening the supplier at 08:00 gives the drive room: the plan holds.
    data = json.loads(TRANSFER.read_text(encoding="utf-8"))
    data["nodes"][1]["earliest"] = 480
    fits = tmp_path / "fits.json"
    fits.write_text(json.dumps(data), encoding="utf-8")
    assert main(["vrp-verify", "--instance", str(fits), "--plan", str(TRANSFER_PLAN)]) == 0

    # A plan that leaves the order out is valid but incomplete.
    empty = tmp_path / "empty-plan.json"
    empty.write_text('{"routes": [], "unassigned": ["T1"]}', encoding="utf-8")
    assert main(["vrp-verify", "--instance", str(fits), "--plan", str(empty)]) == 3

    # A file that does not parse is an input error, not a traceback.
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    assert main(["vrp-verify", "--instance", str(fits), "--plan", str(broken)]) == 2


def _readme_block(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(
        r"<!-- vrp-verify:begin -->\n```text\n(.*?)```\n<!-- vrp-verify:end -->", text, re.S
    )
    assert match, f"{path.name}: the vrp-verify example block is missing"
    return match.group(1)


@pytest.mark.parametrize(("readme", "lang"), [("README.md", "ru"), ("README.en.md", "en")])
def test_readme_certificate_is_the_command_output(
    readme: str, lang: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The example in the README is what the command prints, not a mock-up."""
    code = main(
        [
            "vrp-verify",
            "--instance",
            "examples/transfer.json",
            "--plan",
            "examples/transfer-plan.json",
            "--lang",
            lang,
        ]
    )
    assert code == 2
    printed = capsys.readouterr().out
    block = _readme_block(ROOT / readme)
    command = block.splitlines()[0]
    assert command.startswith("$ mobiroute vrp-verify")
    assert block.split("\n", 1)[1] == printed
