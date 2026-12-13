"""Inputs that used to slip past the checks or end in a traceback.

Each case was found by a review of the verifier and the readers: a value the
model took without complaint changed what the verifier could see, or a file
the readers should refuse with a code crashed instead.
"""

from __future__ import annotations

import copy
import math
from pathlib import Path

import pytest

from mobiroute.vrp import geo
from mobiroute.vrp.io import parse_lilim, parse_solomon, parse_vrplib
from mobiroute.vrp.model import BreakRule, Instance, Node, Request, VehicleType, single_profile

ROOT = Path(__file__).resolve().parents[1]
INF = math.inf


def _line(time: float = 10.0, window: tuple[float, float] = (0.0, 100.0)) -> Instance:
    return Instance(
        "line",
        (Node(0, 0.0, 1000.0), Node(1, *window)),
        (Request("o1", None, 1, (1.0,)),),
        (VehicleType("van", (5.0,)),),
        single_profile(((0.0, time), (time, 0.0))),
    )


@pytest.mark.parametrize(
    ("build", "code"),
    [
        (lambda: _line(time=1e308), "VRP_MATRIX_VALUE"),
        (lambda: _line(window=(1e308, INF)), "VRP_NODE_WINDOW_INVALID:1"),
        (lambda: _line(window=(0.0, 1e300)), "VRP_NODE_WINDOW_INVALID:1"),
    ],
)
def test_huge_times_are_refused_before_bellman_ford_can_overflow(build: object, code: str) -> None:
    # With 1e308 the sums overflowed to -inf, every comparison went false and
    # an impossible plan came out feasible (or the verifier hit an assert).
    with pytest.raises(ValueError, match=code):
        build()  # type: ignore[operator]
    assert _line(window=(0.0, INF)).nodes[1].latest == INF  # "no limit" stays allowed


def test_the_counter_resetting_part_of_a_split_break_is_not_the_shorter() -> None:
    def van(split: tuple[float, float]) -> VehicleType:
        return VehicleType("van", (5.0,), breaks=BreakRule(270.0, 45.0, split))

    base = _line()
    Instance("ok", base.nodes, base.requests, (van((15.0, 30.0)),), base.profiles)
    with pytest.raises(ValueError, match="VRP_BREAK_SPLIT_INVALID:van"):
        Instance("bad", base.nodes, base.requests, (van((30.0, 15.0)),), base.profiles)


def _solomon(fleet: str) -> str:
    text = (ROOT / "benchmark" / "instances" / "solomon" / "C101.txt").read_text()
    return text.replace("  25         200", f"  {fleet}         200", 1)


def test_text_formats_refuse_a_fractional_fleet() -> None:
    assert parse_solomon(_solomon("25")).vehicle_types[0].count == 25
    with pytest.raises(ValueError, match="SOLOMON_FLEET_INVALID"):
        parse_solomon(_solomon("2.7"))
    lilim = (ROOT / "benchmark" / "instances" / "lilim" / "LC101.txt").read_text()
    with pytest.raises(ValueError, match="LILIM_FLEET_INVALID"):
        parse_lilim("2.7" + lilim[lilim.index("\t") :], name="LC101")


VRPLIB = [
    "NAME : tiny", "TYPE : VRPTW", "DIMENSION : 3", "VEHICLES : 2", "CAPACITY : 10",
    "SERVICE_TIME : 5", "EDGE_WEIGHT_TYPE : EUC_2D", "NODE_COORD_SECTION",
    "1 0 0", "2 3 4", "3 1 1", "DEMAND_SECTION", "1 0", "2 4", "3 5",
    "DEPOT_SECTION", "1", "-1", "EOF",
]  # fmt: skip


@pytest.mark.parametrize(
    ("edit", "code"),
    [
        (lambda lines: [x for x in lines if x != "3 5"], "VRPLIB_DEMAND_MISSING:3"),
        (
            lambda lines: ["VEHICLES : 2.7" if x.startswith("VEHICLES") else x for x in lines],
            "VRPLIB_VEHICLES_INVALID",
        ),
        (
            lambda lines: ["VEHICLES : true" if x.startswith("VEHICLES") else x for x in lines],
            "VRPLIB_VEHICLES_INVALID",
        ),
        (lambda lines: ["2.9 3 4" if x == "2 3 4" else x for x in lines], "VRPLIB_NODE_ID_INVALID"),
    ],
)
def test_vrplib_errors_have_codes(edit: object, code: str) -> None:
    assert parse_vrplib("\n".join(VRPLIB)).vehicle_types[0].count == 2
    with pytest.raises(ValueError, match=code):
        parse_vrplib("\n".join(edit(VRPLIB)))  # type: ignore[operator]


def test_a_type_with_trips_but_nothing_to_carry_loads() -> None:
    # count 0 (or no orders) left max_trips at 2 with no reload stop, and the
    # model refused its own copy with VRP_TRIPS_INVALID.
    import json

    doc = json.loads((ROOT / "examples" / "chelny-day.geo.json").read_text(encoding="utf-8"))
    with_trips = next(vt for vt in doc["vehicle_types"] if vt.get("trips"))
    with_trips["count"] = 0
    inst = geo.build(copy.deepcopy(doc)).instance
    vt = next(v for v in inst.vehicle_types if v.id == with_trips["id"])
    assert vt.count == 0 and vt.max_trips == 1 and vt.reload_nodes == ()
