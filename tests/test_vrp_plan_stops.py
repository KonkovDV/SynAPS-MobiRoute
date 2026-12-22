"""A plan from another system may name its stops by order ids.

A carrier's actual routes are lists of orders, not node indices of this
engine's model. A route written as ``"stops": ["101", "109", "109"]`` reads
the first appearance of an order as its first stop and the second as its
delivery, and must give the same plan, and the same verdict, as the node
form. ``"reload"`` stands for a return to the depot between two trips.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mobiroute.cli import main
from mobiroute.vrp import geo, tabular
from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.generators import dc_day
from mobiroute.vrp.model import Instance
from mobiroute.vrp.solution import RELOAD, Solution
from mobiroute.vrp.verify import verify

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "examples" / "csv"


def _csv_day() -> tuple[dict[str, object], Instance]:
    imported = tabular.to_geo(
        CSV / "orders.csv", CSV / "vehicles.csv", CSV / "depots.csv", name="csv-day"
    )
    return imported.doc, geo.build(imported.doc).instance


def _by_orders(inst: Instance, sol: Solution) -> dict[str, object]:
    """The plan with every order stop written as its order id."""
    owner = {n: req.id for req in inst.requests for n in req.nodes}
    return {
        "routes": [
            {
                "vehicle_type": inst.vehicle_types[r.vehicle_type].id,
                "stops": [owner.get(n, n) for n in r.nodes],
            }
            for r in sol.routes
        ],
        "unassigned": [inst.requests[k].id for k in sorted(sol.unassigned)],
    }


def test_stops_by_order_give_the_same_plan_and_verdict() -> None:
    _doc, inst = _csv_day()
    sol = solve(inst, AlnsConfig(iterations=300, seed=1)).solution
    assert any(inst.requests[k].is_pair for k in range(inst.n_requests))
    again = Solution.from_json(json.dumps(_by_orders(inst, sol)), inst)
    assert [(r.vehicle_type, r.nodes) for r in again.routes] == [
        (r.vehicle_type, r.nodes) for r in sol.routes
    ]
    assert again.unassigned == sol.unassigned
    first, second = verify(inst, sol), verify(inst, again)
    assert (first.feasible, first.cost.total) == (second.feasible, second.cost.total)


def test_vrp_verify_reads_a_plan_written_by_orders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    doc, inst = _csv_day()
    day = tmp_path / "day.geo.json"
    day.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    sol = solve(geo.load(str(day)).instance, AlnsConfig(iterations=300, seed=1)).solution
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_by_orders(inst, sol), ensure_ascii=False), encoding="utf-8")
    assert main(["vrp-verify", "--geo", str(day), "--plan", str(plan)]) == 0
    assert "план выполним" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("route", "code"),
    [
        ({"vehicle_type": "Фургон", "stops": ["101", "101"]}, "PLAN_ORDER_STOPS_EXCEEDED:101"),
        ({"vehicle_type": "Фургон", "stops": ["999"]}, "PLAN_UNKNOWN_ORDER:999"),
        ({"vehicle_type": "Фургон", "stops": ["101"], "nodes": [1]}, "PLAN_ROUTE_INVALID"),
        ({"vehicle_type": "Фургон"}, "PLAN_ROUTE_INVALID"),
        ({"vehicle_type": "Фургон", "stops": "101"}, "PLAN_ROUTE_INVALID"),
    ],
)
def test_a_route_by_orders_that_names_no_stop_is_refused(
    route: dict[str, object], code: str
) -> None:
    _doc, inst = _csv_day()
    with pytest.raises(ValueError, match=code):
        Solution.from_json(json.dumps({"routes": [route]}), inst)


def test_a_missing_delivery_is_read_and_left_to_the_verifier() -> None:
    _doc, inst = _csv_day()
    pair = next(req for req in inst.requests if req.is_pair)
    plan = {"routes": [{"vehicle_type": "Фургон", "stops": [pair.id]}]}
    sol = Solution.from_json(json.dumps(plan), inst)
    assert sol.routes[0].nodes == [pair.pickup]
    assert not verify(inst, sol).feasible


def test_a_return_to_the_depot_needs_no_number() -> None:
    inst = dc_day(1, n_stores=24, trips=2)
    sol = solve(inst, AlnsConfig(iterations=200, seed=1)).solution
    reloads = {n for vt in inst.vehicle_types for n in vt.reload_nodes}
    assert sum(1 for r in sol.routes for n in r.nodes if n in reloads) > 1
    numbered = _by_orders(inst, sol)
    routes = numbered["routes"]
    assert isinstance(routes, list)
    named = [{**r, "stops": [RELOAD if n in reloads else n for n in r["stops"]]} for r in routes]
    for plan in (named, [routes[0], *named[1:]], [*named[:-1], routes[-1]]):
        again = Solution.from_json(json.dumps({**numbered, "routes": plan}), inst)
        first, second = verify(inst, sol), verify(inst, again)
        assert second.feasible, second.violations
        assert first.cost.total == second.cost.total


def test_a_type_has_only_so_many_returns() -> None:
    inst = dc_day(1, n_stores=24, trips=2)
    vt = next(vt for vt in inst.vehicle_types if vt.reload_nodes)
    trips = [RELOAD] * (len(vt.reload_nodes) + 1)
    plan = {"routes": [{"vehicle_type": vt.id, "stops": trips}]}
    with pytest.raises(ValueError, match=f"PLAN_RELOADS_EXCEEDED:{vt.id}"):
        Solution.from_json(json.dumps(plan), inst)


@pytest.mark.parametrize("doc_name", ["tables.md", "tables.ru.md"])
def test_the_documented_plan_reads_on_the_example_day(doc_name: str) -> None:
    text = (ROOT / "docs" / doc_name).read_text(encoding="utf-8")
    block = text.split("```json\n", 1)[1].split("```", 1)[0]
    _doc, inst = _csv_day()
    sol = Solution.from_json(block, inst)
    assert len(sol.routes) == 2 and len(sol.unassigned) == 1
