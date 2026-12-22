"""Coordinates in, route sheets out.

Geographic input (offline great-circle matrices and the OSRM table
service), the dispatcher's schedule and the route sheets built from it.
Every sheet is re-checked against the route's constraint system arc by arc,
and the shortest schedule is held to the verifier's numbers on random
routes (property-based, Hypothesis).
"""

from __future__ import annotations

import copy
import csv
import importlib.util
import io
import json
import math
import random
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mobiroute.cli import main
from mobiroute.vrp import geo
from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.generators import random_instance
from mobiroute.vrp.model import BreakRule, Instance, Matrix, SpeedProfile
from mobiroute.vrp.schedule import TIME_EPS, compact_schedule, route_arcs, route_timing
from mobiroute.vrp.sheets import (
    _trips_ru,
    route_sheets,
    sheets_csv,
    sheets_markdown,
    sheets_svg,
)
from mobiroute.vrp.solution import Route, Solution
from mobiroute.vrp.traffic import arrive, with_traffic
from mobiroute.vrp.verify import verify

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "chelny-day.geo.json"


def _doc() -> dict[str, Any]:
    """One depot and four orders 2-6 km around it: a drop, a pair, a collection, a drop."""
    return {
        "format": geo.FORMAT,
        "name": "tiny",
        "dimensions": ["kg", "m3"],
        "depots": [
            {"id": "D", "lat": 55.75, "lon": 52.40, "open": "06:00", "close": "22:00",
             "name": "depot"}
        ],
        "orders": [
            {"id": "A", "demand": [400, 1.0],
             "delivery": {"lat": 55.77, "lon": 52.43, "from": "08:00", "to": "12:00",
                          "service_min": 10}},
            {"id": "B", "demand": [300, 0.8],
             "pickup": {"lat": 55.73, "lon": 52.37, "from": "07:30", "to": "11:00",
                        "service_min": 15, "name": "supplier"},
             "delivery": {"lat": 55.76, "lon": 52.45, "from": "09:00", "to": "16:00",
                          "service_min": 10, "name": "customer"}},
            {"id": "C", "demand": [100, 0.3],
             "pickup": {"lat": 55.74, "lon": 52.47, "service_min": 5}},
            {"id": "E", "demand": [600, 1.5],
             "delivery": {"lat": 55.78, "lon": 52.36, "from": "13:00", "to": "17:00",
                          "service_min": 10}},
        ],
        "vehicle_types": [
            {"id": "van", "count": 1, "capacity": [1000, 4], "depot": "D",
             "shift": ["07:00", "19:00"], "cost_per_km": 20, "cost_per_hour": 600,
             "profile": "road"}
        ],
        "profiles": {"road": {"speed_kmh": 30, "detour": 1.3}},
    }  # fmt: skip


def _sheet_of(built: geo.GeoInstance, nodes: list[int]) -> Any:
    solution = Solution([Route(0, nodes)], set())
    verdict = verify(built.instance, solution)
    assert verdict.feasible, verdict.violations
    (sheet,) = route_sheets(built.instance, solution, verdict, built.places)
    return sheet


# -- clock and distances -------------------------------------------------------


def test_clock_and_minutes_round_trip() -> None:
    assert geo.minutes("07:30") == 450.0
    assert geo.minutes("24:00") == 1440.0
    assert geo.clock(450.0) == "07:30"
    assert geo.clock(449.6) == "07:30"
    assert geo.clock(1500.0) == "25:00"
    for bad in ("7.30", "12:75", "x:10", "-1:00"):
        with pytest.raises(ValueError, match="GEO_TIME_INVALID"):
            geo.minutes(bad)


def test_great_circle_distance_matches_known_values() -> None:
    moscow, spb = (55.7558, 37.6173), (59.9343, 30.3351)
    assert geo.haversine_km(moscow, spb) == pytest.approx(634, abs=3)
    assert geo.haversine_km(spb, moscow) == pytest.approx(geo.haversine_km(moscow, spb))
    assert geo.haversine_km(moscow, moscow) == 0.0
    # A degree of latitude is R * pi / 180 everywhere.
    assert geo.haversine_km((10.0, 20.0), (11.0, 20.0)) == pytest.approx(111.195, abs=1e-3)


def test_offline_matrices_are_the_great_circles_to_the_last_bit() -> None:
    dice = random.Random(7)
    places = [(dice.uniform(-80, 80), dice.uniform(-179, 179)) for _ in range(40)]
    _, km = geo.haversine_matrices(places, {"speed_kmh": 60, "detour": 1.0})
    assert km == tuple(tuple(geo.haversine_km(a, b) for b in places) for a in places)


def test_offline_matrices_apply_detour_and_speed() -> None:
    pts = [(55.75, 52.40), (55.76, 52.40)]
    mins, km = geo.haversine_matrices(pts, {"speed_kmh": 30, "detour": 1.5})
    direct = geo.haversine_km(*pts)
    assert km[0][0] == 0.0 and km[0][1] == pytest.approx(1.5 * direct)
    assert mins[1][0] == pytest.approx(1.5 * direct / 30 * 60)
    for bad in ({"speed_kmh": 0}, {"speed_kmh": 30, "detour": 0.9}):
        with pytest.raises(ValueError, match="GEO_PROFILE_INVALID"):
            geo.haversine_matrices(pts, bad)


# -- OSRM ------------------------------------------------------------------------


def _straight_line_osrm(calls: list[str]) -> Callable[[str, float], bytes]:
    """A fake OSRM ``table`` service on a line: a point ``0.01 k`` degrees north of
    55.75 is ``k`` km and ``k`` minutes out. Like OSRM, it reads ``sources`` and
    ``destinations`` as indices into the coordinates of this request."""

    def opener(url: str, timeout: float) -> bytes:
        calls.append(url)
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        assert query["annotations"] == ["duration,distance"]
        coords = parts.path.rsplit("/", 1)[1].split(";")
        km_out = [round((float(c.split(",")[1]) - 55.75) / 0.01) for c in coords]
        src = [km_out[int(x)] for x in query["sources"][0].split(";")]
        dst = [km_out[int(x)] for x in query["destinations"][0].split(";")]
        durations = [[60.0 * abs(a - b) for b in dst] for a in src]
        distances = [[1000.0 * abs(a - b) for b in dst] for a in src]
        body = {"code": "Ok", "durations": durations, "distances": distances}
        return json.dumps(body).encode()

    return opener


def test_osrm_source_queries_in_blocks_and_converts_units() -> None:
    points = [(55.75 + 0.01 * k, 52.40 + 0.02 * k) for k in range(5)]
    calls: list[str] = []
    source = geo.osrm_source("http://osrm.test/", block=2, opener=_straight_line_osrm(calls))
    mins, km = source(points, {"osrm_time_factor": 1.25})
    assert len(calls) == 9  # 3 x 3 blocks of at most two points
    path = urlsplit(calls[0]).path
    assert path.startswith("/table/v1/driving/")
    first = path.rsplit("/", 1)[1].split(";")[0]
    assert first == "52.400000,55.750000"  # OSRM wants lon,lat
    # Each request carries only its block's points, not the whole day.
    assert all(len(urlsplit(c).path.rsplit("/", 1)[1].split(";")) <= 4 for c in calls)
    assert km[0][4] == pytest.approx(4.0) and km[3][1] == pytest.approx(2.0)
    assert mins[0][4] == pytest.approx(4.0 * 1.25)
    assert all(km[a][b] == pytest.approx(abs(a - b)) for a in range(5) for b in range(5))


def test_osrm_errors_name_the_problem() -> None:
    pts = [(55.75, 52.40), (55.76, 52.41)]

    def refuse(url: str, timeout: float) -> bytes:
        return json.dumps({"code": "InvalidQuery"}).encode()

    def island(url: str, timeout: float) -> bytes:
        grid = [[0, None], [None, 0]]
        return json.dumps({"code": "Ok", "durations": grid, "distances": grid}).encode()

    with pytest.raises(ValueError, match="GEO_OSRM_InvalidQuery"):
        geo.osrm_source("http://osrm.test", opener=refuse)(pts, {})
    with pytest.raises(ValueError, match=r"GEO_OSRM_NO_ROUTE:55\.75,52\.4->55\.76,52\.41"):
        geo.osrm_source("http://osrm.test", opener=island)(pts, {})


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        # A drive of 0 km would be free: the search would send every van there.
        ({"distances": [[0, None], [900, 0]]}, "GEO_OSRM_NO_ROUTE:55.75,52.4->55.76,52.41"),
        ({}, "GEO_OSRM_ANSWER:distances"),
        ([1, 2], "GEO_OSRM_ANSWER"),
    ],
)
def test_osrm_never_turns_a_missing_distance_into_zero(answer: object, code: str) -> None:
    if isinstance(answer, dict):
        answer = {"code": "Ok", "durations": [[0, 60], [60, 0]], **answer}
    body = json.dumps(answer).encode()
    source = geo.osrm_source("http://osrm.test", opener=lambda url, timeout: body)
    with pytest.raises(ValueError, match=f"^{code}$"):
        source([(55.75, 52.40), (55.76, 52.41)], {})


@pytest.fixture
def osrm_server() -> Iterator[tuple[str, list[str]]]:
    """A local HTTP server speaking the straight-line OSRM above."""
    calls: list[str] = []
    answer = _straight_line_osrm(calls)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = answer(f"http://local{self.path}", 1.0)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", calls
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def scripted_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, list[Any], list[str]]]:
    """A server that answers with the next ``(status, body)`` of a script."""
    script: list[tuple[int, bytes]] = []
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            calls.append(self.path)
            status, body = script.pop(0)
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

        def log_message(self, *args: object) -> None:
            pass

    monkeypatch.setattr(geo, "_PAUSES", (0.0, 0.0))
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", script, calls
    finally:
        server.shutdown()
        server.server_close()


def test_a_router_refusal_keeps_its_reason(
    scripted_server: tuple[str, list[Any], list[str]],
) -> None:
    # Both routers explain a 400 in the body; a proxy's error page has no code.
    url, script, calls = scripted_server
    pts = [(55.75, 52.40), (55.76, 52.41)]
    script.append((400, b'{"code": "TooBig", "message": "Too many table coordinates"}'))
    with pytest.raises(ValueError, match=r"^GEO_OSRM_TooBig:Too many table coordinates$"):
        geo.osrm_source(url)(pts, {})
    script.append((400, b'{"error_code": 154, "error": "Path distance exceeds the max"}'))
    with pytest.raises(ValueError, match=r"^GEO_VALHALLA_154:Path distance exceeds the max$"):
        geo.valhalla_source(url)(pts, {})
    script.append((404, b"<html>not found</html>"))
    with pytest.raises(ValueError, match=r"^GEO_OSRM_HTTP_404$"):
        geo.osrm_source(url)(pts, {})
    script.append((200, b"<html>login</html>"))
    with pytest.raises(ValueError, match=r"^GEO_OSRM_ANSWER$"):
        geo.osrm_source(url)(pts, {})
    assert len(calls) == 4  # none of these is worth a second try


def test_a_busy_router_is_asked_again(
    scripted_server: tuple[str, list[Any], list[str]],
) -> None:
    url, script, calls = scripted_server
    pts = [(55.75, 52.40), (55.76, 52.41)]
    grid = [[0, 60], [120, 0]]
    good = json.dumps({"code": "Ok", "durations": grid, "distances": grid}).encode()
    script += [(503, b"busy"), (502, b""), (200, good)]
    mins, km = geo.osrm_source(url)(pts, {})
    assert mins == ((0.0, 1.0), (2.0, 0.0)) and km[1][0] == pytest.approx(0.12)
    script += [(503, b"busy")] * 3
    with pytest.raises(ValueError, match=r"^GEO_OSRM_HTTP_503$"):
        geo.osrm_source(url)(pts, {})
    assert len(calls) == 6


def test_load_reads_road_matrices_over_http(
    tmp_path: Path, osrm_server: tuple[str, list[str]]
) -> None:
    url, calls = osrm_server
    path = tmp_path / "day.geo.json"
    path.write_text(json.dumps(_doc()), encoding="utf-8")
    built = geo.load(str(path), osrm=url, osrm_profile="truck")
    assert calls and all("/table/v1/truck/" in c for c in calls)
    road = built.instance.profiles["road"]
    # The fake service puts a point (lat - 55.75) / 0.01 km out: node 0 at 0,
    # node 5 (55.78) at 3, node 2 (55.73) at -2.
    assert road.distance[0][5] == pytest.approx(3.0) and road.time[5][2] == pytest.approx(5.0)


# -- the document ----------------------------------------------------------------


def test_build_maps_orders_to_nodes_and_places() -> None:
    built = geo.build(_doc())
    inst = built.instance
    assert inst.n_nodes == len(built.places) == 6
    assert [p.role for p in built.places] == [
        "depot", "delivery", "pickup", "delivery", "pickup", "delivery"
    ]  # fmt: skip
    a, b, c, e = inst.requests
    assert (a.pickup, a.delivery) == (None, 1)
    assert (b.pickup, b.delivery) == (2, 3)
    assert (c.pickup, c.delivery) == (4, None)  # a collection to the depot
    assert e.demand == (600.0, 1.5)
    assert (inst.nodes[1].earliest, inst.nodes[1].latest) == (480.0, 720.0)
    assert inst.nodes[4].earliest == 0.0 and math.isinf(inst.nodes[4].latest)
    assert inst.nodes[2].service == 15.0
    vt = inst.vehicle_types[0]
    assert (vt.shift_start, vt.shift_end) == (420.0, 1140.0)
    assert vt.cost_per_time == pytest.approx(10.0)  # 600 an hour
    assert built.places[2].label == "supplier" and built.places[1].label == "A delivery"
    assert built.places[3].order == "B" and built.currency == ""
    # Plane coordinates in kilometres: 0.02 degrees of latitude north of the depot.
    assert inst.nodes[1].y - inst.nodes[0].y == pytest.approx(2.224, abs=1e-3)


def test_the_router_is_asked_for_every_place_once() -> None:
    day = _doc()
    warehouse = {"lat": 55.73, "lon": 52.37, "name": "supplier"}
    day["orders"] = [
        {**order, "id": f"{order['id']}{k}", "pickup": warehouse}
        for order in day["orders"]
        if "delivery" in order
        for k in range(3)
    ]
    asked: list[int] = []

    def counting(
        points: Sequence[tuple[float, float]], profile: Mapping[str, Any]
    ) -> tuple[Matrix, Matrix]:
        assert len(set(points)) == len(points)
        asked.append(len(points))
        return geo.haversine_matrices(points, profile)

    built = geo.build(day, source=counting)
    assert built.instance.n_nodes == 1 + 2 * 9
    assert asked == [1 + 1 + 3]  # the depot, the supplier, three customers
    stops = [(place.lat, place.lon) for place in built.places]
    mins, km = geo.haversine_matrices(stops, day["profiles"]["road"])
    road = built.instance.profiles["road"]
    assert (road.time, road.distance) == (mins, km)


def test_depot_loading_time_starts_the_shift() -> None:
    doc = _doc()
    doc["depots"][0]["load_min"] = 20
    built = geo.build(doc)
    assert built.instance.nodes[0].service == 20.0
    sheet = _sheet_of(built, [1, 2, 3, 4, 5])
    first = sheet.rows[0]
    assert first.kind == "depart" and first.end - first.start == pytest.approx(20.0)
    assert sheet.rows[1].arrive > first.end  # the drive starts after loading
    text = sheets_markdown([sheet], built.instance.dimensions)
    assert f"Начало {geo.clock(first.start)}, выезд {geo.clock(first.end)}" in text


def test_rests_trips_and_traffic_reach_the_model() -> None:
    doc = _doc()
    doc["currency"] = "RUB"
    doc["vehicle_types"][0] |= {
        "count": 2,
        "rests": {"max_driving_min": 240, "duration_min": 45},
        "trips": {"max": 3, "reload_min": 20},
    }
    built = geo.build(doc)
    inst = built.instance
    vt = inst.vehicle_types[0]
    assert vt.breaks == BreakRule(240.0, 45.0) and vt.max_trips == 3
    reloads = [k for k in range(inst.n_nodes) if inst.reload_type_of(k) == 0]
    assert len(reloads) == 4  # two units, two reloads each
    for k in reloads:
        assert built.places[k].role == "reload"
        assert (built.places[k].lat, built.places[k].lon) == (55.75, 52.40)
        assert inst.nodes[k].service == 20.0
    assert built.currency == "RUB"

    jam = _doc()
    jam["traffic"] = {"starts": ["00:00", "07:30", "10:00"], "factors": [1.0, 0.5, 1.0]}
    speed = geo.build(jam).instance.profiles["road"].speed
    assert speed == SpeedProfile((0.0, 450.0, 600.0), (1.0, 0.5, 1.0))


def _set(path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def change(doc: dict[str, Any]) -> None:
        *head, last = path.split(".")
        node: Any = doc
        for key in head:
            node = node[int(key)] if key.isdigit() else node[key]
        if value is None:
            del node[last]
        else:
            node[last] = value

    return change


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (_set("format", "other"), "GEO_FORMAT"),
        (lambda d: d["orders"].append(dict(d["orders"][0])), "GEO_DUPLICATE_ORDER:A"),
        (lambda d: d["depots"].append(dict(d["depots"][0])), "GEO_DUPLICATE_DEPOT:D"),
        (_set("vehicle_types.0.depot", "X"), "GEO_UNKNOWN_DEPOT:van"),
        (_set("orders.0.delivery.lat", 95.0), "GEO_COORDINATES_INVALID:A.delivery"),
        (_set("orders.0.delivery.lon", None), "GEO_STOP_INVALID:A.delivery"),
        (_set("orders.0.demand", [1.0]), "GEO_DEMAND_DIMENSIONS:A"),
        (_set("orders.0.delivery.to", "25:99"), "GEO_TIME_INVALID"),
        (_set("profiles", {}), "GEO_PROFILES_MISSING"),
        (_set("vehicle_types.0.capacity", [1000]), "VRP_CAPACITY_INVALID"),
        # A misspelt key used to load the day without the rule it names.
        (
            _set("vehicle_types.0.rest", {"max_driving_min": 270, "duration_min": 45}),
            "GEO_UNKNOWN_FIELD:vehicle_types.van.rest",
        ),
        (_set("orders.0.delivery.service", 5), "GEO_UNKNOWN_FIELD:orders.A.delivery.service"),
        (_set("profiles.road.speed", 30), "GEO_UNKNOWN_FIELD:profiles.road.speed"),
        (_set("colour", "red"), "GEO_UNKNOWN_FIELD:colour"),
        # Strings where lists belong split into letters: "truck" banned t, r, u, c, k.
        (
            _set(
                "zones",
                [{"id": "c", "center": [55.76, 52.42], "radius_km": 3, "banned_types": "van"}],
            ),
            "GEO_ZONE_INVALID:c:banned_types",
        ),
        (_set("orders.0.skills", "cold"), "GEO_FIELD_INVALID:A.skills"),
        (_set("vehicle_types.0.skills", "old cart"), "GEO_FIELD_INVALID:van.skills"),
        # NaN makes "weight > limit" false and a radius contain nothing.
        (
            _set("zones", [{"id": "c", "center": [55.76, 52.42], "radius_km": math.nan}]),
            "GEO_ZONE_INVALID:c:radius_km",
        ),
        (
            lambda d: (
                d["vehicle_types"][0].update(gross_weight_t=math.nan),
                d.update(
                    zones=[
                        {
                            "id": "c",
                            "center": [55.76, 52.42],
                            "radius_km": 3,
                            "max_gross_weight_t": 3.5,
                        }
                    ]
                ),
            ),
            "GEO_VEHICLE_ATTRIBUTE_INVALID:van:gross_weight_t",
        ),
        (_set("profiles.road.speed_kmh", math.inf), "GEO_PROFILE_INVALID"),
        (_set("profiles.road.speed_kmh", math.nan), "GEO_PROFILE_INVALID"),
        (_set("vehicle_types.0.hired", "false"), "GEO_FIELD_INVALID:van.hired"),
        (_set("vehicle_types.0.capacity", [True, 4]), "GEO_FIELD_INVALID:van.capacity"),
        (_set("depots.0.load_min", "abc"), "GEO_FIELD_INVALID:D.load_min"),
        (lambda d: d.update(depots=[], orders=[]), "GEO_NO_PLACES"),
    ],
)
def test_build_rejects_bad_documents(change: Callable[[dict[str, Any]], None], code: str) -> None:
    doc = copy.deepcopy(_doc())
    change(doc)
    with pytest.raises(ValueError, match=code):
        geo.build(doc)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (_set("depots", None), "GEO_FIELD_MISSING:depots"),
        (_set("vehicle_types.0.capacity", None), "GEO_FIELD_MISSING:capacity"),
        (_set("profiles.road", {"detour": 1.2}), "GEO_FIELD_MISSING:speed_kmh"),
        (_set("vehicle_types.0.rests", {"duration_min": 45}), "GEO_FIELD_MISSING:max_driving"),
        (_set("orders", "x"), "GEO_FIELD_INVALID"),
        (_set("vehicle_types.0.shift", ["07:00"]), "GEO_FIELD_INVALID"),
        (_set("dimensions", 5), "GEO_FIELD_INVALID"),
        (_set("orders.0.delivery.from", 480), "GEO_TIME_INVALID"),
        (_set("orders.0.delivery.lat", True), "GEO_STOP_INVALID:A.delivery"),
    ],
)
def test_malformed_documents_end_in_a_code_not_a_traceback(
    change: Callable[[dict[str, Any]], None], code: str
) -> None:
    doc = copy.deepcopy(_doc())
    change(doc)
    with pytest.raises(ValueError, match=code):
        geo.build(doc)
    with pytest.raises(ValueError, match="GEO_FORMAT"):
        geo.build([])  # type: ignore[arg-type]


def test_osrm_accepts_only_http() -> None:
    for url in ("file:///etc/passwd?", "ftp://osrm.test", "osrm.test:5000"):
        with pytest.raises(ValueError, match="GEO_OSRM_URL_INVALID"):
            geo.osrm_source(url)
    geo.osrm_source("https://osrm.test")


def test_sheets_neutralise_formulas_and_table_breakers() -> None:
    doc = _doc()
    doc["orders"][0]["delivery"]["name"] = '=HYPERLINK("http://x")'
    doc["orders"][1]["pickup"]["name"] = "Склад | ворота 3\n<b>2 этаж</b>"
    built = geo.build(doc)
    sheet = _sheet_of(built, [1, 2, 3, 4, 5])
    rows = list(csv.DictReader(io.StringIO(sheets_csv([sheet], built.instance.dimensions))))
    assert rows[1]["place"] == '\'=HYPERLINK("http://x")'
    text = sheets_markdown([sheet], built.instance.dimensions)
    line = next(x for x in text.splitlines() if "ворота" in x)
    assert "Склад \\| ворота 3 &lt;b&gt;2 этаж&lt;/b&gt;" in line
    header = next(x for x in text.splitlines() if x.startswith("| Рейс |"))
    assert line.count(" | ") == header.count(" | ")


def test_example_day_is_synthetic_and_matches_its_generator() -> None:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    names = [d["name"] for d in data["depots"]] + [
        o[role]["name"] for o in data["orders"] for role in ("pickup", "delivery") if role in o
    ]
    assert names and all("(условн.)" in n for n in names)
    spec = importlib.util.spec_from_file_location(
        "make_chelny_day", EXAMPLE.parent / "make_chelny_day.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.day(1, 45) == data


# -- the dispatcher's schedule -------------------------------------------------


def _with_rests(inst: Instance, drive: float, rest: float) -> Instance:
    types = tuple(replace(vt, breaks=BreakRule(drive, rest)) for vt in inst.vehicle_types)
    return replace(inst, vehicle_types=types)


def _random_sequence(inst: Instance, rng: random.Random, size: int) -> list[int]:
    seq: list[int] = []
    for r in rng.sample(range(inst.n_requests), min(size, inst.n_requests)):
        req = inst.requests[r]
        if req.is_pair:
            assert req.pickup is not None and req.delivery is not None
            i = rng.randint(0, len(seq))
            seq.insert(i, req.pickup)
            seq.insert(rng.randint(i + 1, len(seq)), req.delivery)
        else:
            seq.insert(rng.randint(0, len(seq)), req.nodes[0])
    return seq


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 10_000), size=st.integers(1, 6), rests=st.booleans())
def test_compact_schedule_is_admissible_shortest_and_returns_earliest(
    seed: int, size: int, rests: bool
) -> None:
    inst = random_instance(seed, n_requests=7, ride_share=0.4)
    if rests:
        inst = _with_rests(inst, 120.0, 30.0)
    rng = random.Random(seed)
    for _ in range(6):
        nodes = _random_sequence(inst, rng, size)
        for t in range(len(inst.vehicle_types)):
            timing = route_timing(inst, t, nodes)
            tight = compact_schedule(inst, t, nodes)
            assert tight.feasible == timing.feasible
            if not timing.feasible:
                continue
            z, arcs = route_arcs(inst, t, nodes, rest_gap=tight.rest_gap)
            b = [*tight.earliest, 0.0]
            assert all(b[a.head] - b[a.tail] <= a.weight + 1e-6 for a in arcs)
            assert b[0] >= timing.earliest[0] - 1e-9
            assert b[z - 1] == pytest.approx(timing.earliest[-1], abs=1e-6)
            assert b[z - 1] - b[0] == pytest.approx(timing.min_duration, abs=1e-6)


@settings(max_examples=40, deadline=None)
@given(
    seed=st.integers(0, 10_000),
    factors=st.lists(st.floats(0.3, 1.5), min_size=1, max_size=5),
)
def test_compact_schedule_under_traffic_is_admissible_and_shortest(
    seed: int, factors: list[float]
) -> None:
    base = random_instance(seed, n_requests=7, ride_share=0.0, max_duration=False)
    speed = SpeedProfile(tuple(180.0 * k for k in range(len(factors))), tuple(factors))
    inst = with_traffic(base, speed)
    rng = random.Random(seed)
    for _ in range(6):
        nodes = _random_sequence(inst, rng, rng.randint(1, 6))
        for t, vt in enumerate(inst.vehicle_types):
            timing = route_timing(inst, t, nodes)
            if not timing.feasible:
                continue
            b = compact_schedule(inst, t, nodes).earliest
            seq = [vt.start_depot, *nodes, vt.end_depot]
            assert b[0] >= max(inst.nodes[seq[0]].earliest, vt.shift_start) - TIME_EPS
            assert b[-1] <= vt.shift_end + TIME_EPS
            for k, node in enumerate(seq):
                assert inst.nodes[node].earliest - TIME_EPS <= b[k]
                assert b[k] <= inst.nodes[node].latest + TIME_EPS
            for k in range(len(seq) - 1):
                a, c = seq[k], seq[k + 1]
                leave = b[k] + inst.nodes[a].service
                assert b[k + 1] >= arrive(speed, leave, inst.profiles[vt.profile].time[a][c]) - 1e-6
            assert b[-1] - b[0] == pytest.approx(timing.min_duration, abs=1e-6)


# -- route sheets ----------------------------------------------------------------


@settings(max_examples=200, deadline=None)
@given(seed=st.integers(0, 10_000), drive=st.floats(40.0, 200.0), size=st.integers(2, 7))
def test_every_route_sheet_keeps_the_driving_time_rule(seed: int, drive: float, size: int) -> None:
    """A labour inspector's property: no sheet shows a stint over the limit."""
    inst = _with_rests(random_instance(seed, n_requests=8, ride_share=0.3), drive, 30.0)
    rng = random.Random(seed)
    for _ in range(5):
        nodes = _random_sequence(inst, rng, size)
        t = rng.randrange(len(inst.vehicle_types))
        served = {inst.request_of(n) for n in nodes}
        solution = Solution([Route(t, nodes)], set(range(inst.n_requests)) - served)
        verdict = verify(inst, solution)
        if not verdict.feasible:
            continue
        (sheet,) = route_sheets(inst, solution, verdict)
        assert sheet.compliant(), (sheet.longest_stint, sheet.stint_limit)
        assert sheet.longest_stint <= drive + 1e-6
        assert sheet.driving <= 2 * drive + 1e-6
        rests = [row for row in sheet.rows if row.kind == "rest"]
        assert len(rests) == (1 if sheet.driving > drive + 1e-6 else 0)


def test_sheet_puts_an_early_rest_before_the_drive() -> None:
    """Lemma 1's first case: the rest right after the work at a stop, then the drive.

    At 20 km/h with a 90-minute limit the admissible gap of route 1-2-3-4-5 is
    after the supplier, and both stints stay within the limit if the driver
    rests before leaving it, so the sheet shows the rest there (a mutation
    that dropped this row went unnoticed before this test).
    """
    doc = _doc()
    doc["profiles"]["road"]["speed_kmh"] = 20
    doc["vehicle_types"][0]["rests"] = {"max_driving_min": 90, "duration_min": 30}
    built = geo.build(doc)
    sheet = _sheet_of(built, [1, 2, 3, 4, 5])
    kinds = [row.kind for row in sheet.rows]
    assert kinds == [
        "depart", "delivery", "pickup", "rest", "delivery", "pickup", "delivery", "return"
    ]  # fmt: skip
    work, rest, after = sheet.rows[2], sheet.rows[3], sheet.rows[4]
    assert rest.place == work.place and rest.start == pytest.approx(work.end)
    assert rest.end - rest.start == pytest.approx(30.0)
    assert after.arrive > rest.end  # the drive comes after the rest
    assert sheet.longest_stint <= 90.0 + 1e-6 and sheet.compliant()


def test_sheet_leaves_late_rests_and_counts_load() -> None:
    doc = _doc()
    doc["profiles"]["road"]["speed_kmh"] = 15
    doc["vehicle_types"][0]["rests"] = {"max_driving_min": 90, "duration_min": 30}
    built = geo.build(doc)
    sheet = _sheet_of(built, [1, 2, 3, 4, 5])
    kinds = [row.kind for row in sheet.rows]
    assert kinds == [
        "depart", "delivery", "pickup", "rest", "delivery", "pickup", "delivery", "return"
    ]  # fmt: skip
    rest = sheet.rows[3]
    assert rest.end - rest.start == pytest.approx(30.0)
    # Lemma 1 admits the rest before the drive or on arrival; this route needs
    # the second: resting at the supplier would leave 109 min of driving after.
    assert rest.place == sheet.rows[4].place == "customer"
    assert rest.arrive == rest.start > sheet.rows[2].end
    assert sheet.rows[4].arrive == pytest.approx(rest.end)
    # Both drops ride from the depot; the collection rides back to it.
    assert sheet.rows[0].load == (1000.0, 2.5)
    assert [row.load[0] for row in sheet.rows[1:]] == [600, 900, 900, 600, 700, 100, 0]
    assert sheet.driving > 90.0 and sheet.trips == 1
    # The driving-time rule as an inspector reads it: each stint within 90 min,
    # the day within 180, the shift within the cap (none set here).
    assert 0 < sheet.longest_stint <= 90.0 < sheet.driving <= 180.0
    assert (sheet.stint_limit, sheet.driving_limit, sheet.shift_limit) == (90.0, 180.0, None)
    assert sheet.compliant()
    text = sheets_markdown([sheet], built.instance.dimensions)
    assert "Режим труда и отдыха соблюдён: непрерывно за рулём" in text
    late = replace(sheet, shift_limit=60.0)
    assert not late.compliant()
    assert "Driving-time rules VIOLATED" in sheets_markdown([late], ("kg", "m3"), lang="en")
    # No idle start: the van leaves later than the shift opens and does not wait.
    assert sheet.depart > 420.0 and sheet.waiting == pytest.approx(0.0, abs=1e-6)
    for row in sheet.rows:
        assert row.arrive <= row.start + 1e-9 and row.start <= row.end
        if row.window is not None:
            assert row.window[0] - 1e-9 <= row.start <= row.window[1] + 1e-9


def test_sheet_numbers_trips_at_the_reload_stop() -> None:
    doc = _doc()
    doc["currency"] = "RUB"
    doc["vehicle_types"][0] |= {"capacity": [700, 4], "trips": {"max": 2, "reload_min": 20}}
    built = geo.build(doc)
    reload = next(k for k in range(built.instance.n_nodes) if built.places[k].role == "reload")
    nodes = [1, 2, 3, 4, reload, 5]  # E (600 kg) cannot ride with A (400 kg) in a 700 kg van
    sheet = _sheet_of(built, nodes)
    assert sheet.trips == 2
    assert [row.trip for row in sheet.rows] == [1, 1, 1, 1, 1, 2, 2, 2]
    reload_row = sheet.rows[5]
    assert reload_row.kind == "reload" and reload_row.load == (600.0, 1.5)
    # Depot goods per trip in loading order (last drop first); B and C are not depot goods.
    assert sheet.loading == (("A",), ("E",))
    assert reload_row.end - reload_row.start == pytest.approx(20.0)
    assert sheet.rows[4].load == (100.0, 0.3)  # the collection, unloaded at the reload

    text = sheets_markdown([sheet], built.instance.dimensions, currency=built.currency)
    assert text.startswith("# Маршрутные листы")
    assert "## van #1 · своя · 2 рейса" in text and "₽" in text
    assert "| 2 | загрузка на складе |" in text
    assert "Порядок загрузки на складе, обратный порядку выгрузки: рейс 1: A; рейс 2: E." in text
    assert "| 100 | 0,3 |" in text  # decimal comma for people
    english = sheets_markdown([sheet], built.instance.dimensions, lang="en", currency="EUR")
    assert "## van #1 · own · 2 trips" in english and "€" in english
    assert "Loading order at the depot, reverse of the drops: trip 1: A; trip 2: E." in english

    rows = list(csv.DictReader(io.StringIO(sheets_csv([sheet], built.instance.dimensions))))
    assert len(rows) == len(sheet.rows)
    assert list(rows[0])[-2:] == ["load_kg", "load_m3"]
    assert [r["kind"] for r in rows][:3] == ["depart", "delivery", "pickup"]
    assert rows[1]["order"] == "A" and rows[1]["window_from"] == "08:00"
    assert rows[1]["lat"] == "55.770000" and rows[5]["trip"] == "2"
    assert rows[4]["window_from"] == rows[4]["window_to"] == ""  # no window at all


def test_sheets_add_up_to_the_verdict() -> None:
    built = geo.build(json.loads(EXAMPLE.read_text(encoding="utf-8")))
    inst = built.instance
    result = solve(inst, AlnsConfig(iterations=300, seed=1))
    assert result.verdict.feasible and not result.verdict.unassigned
    sheets = route_sheets(inst, result.solution, result.verdict, built.places)
    assert len(sheets) == result.verdict.cost.vehicles
    assert sum(s.cost for s in sheets) == pytest.approx(result.verdict.cost.total)
    assert sum(s.distance for s in sheets) == pytest.approx(result.verdict.cost.distance)
    loads = [q for s in sheets for row in s.rows for q in row.load]
    assert min(loads) >= 0.0 and all(q == round(q, 6) for q in loads)  # no float dust
    stops = [(row.order, row.kind) for s in sheets for row in s.rows if row.order]
    assert len(stops) == len(set(stops)) == sum(len(r.nodes) for r in inst.requests)
    assert len({s.vehicle for s in sheets}) == len(sheets)


def test_gantt_chart_draws_every_vehicle_and_every_stop() -> None:
    import xml.etree.ElementTree as ET

    doc = _doc()
    doc["currency"] = "RUB"
    doc["vehicle_types"][0] |= {"capacity": [700, 4], "trips": {"max": 2, "reload_min": 20}}
    built = geo.build(doc)
    reload = next(k for k in range(built.instance.n_nodes) if built.places[k].role == "reload")
    sheet = _sheet_of(built, [1, 2, 3, 4, reload, 5])
    svg = sheets_svg([sheet, sheet], title="tiny: маршрутные листы", currency="RUB")
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    bars = [el for el in root.iter(f"{ns}rect") if el.find(f"{ns}title") is not None]
    busy = [row for row in sheet.rows if row.end > row.start]
    assert len(bars) == 2 * len(busy)
    assert sum("reload" in (el.get("class") or "") for el in bars) == 2
    texts = "".join(el.text or "" for el in root.iter(f"{ns}text"))
    assert texts.count("van #1") == 2 and "₽" in texts and "2 рейса" in texts
    english = sheets_svg([sheet], title="tiny", lang="en")
    assert "2 trips" in english and "driving" in english
    with pytest.raises(ValueError, match="SHEETS_EMPTY"):
        sheets_svg([], title="none")


def test_sheets_refuse_what_they_cannot_describe() -> None:
    built = geo.build(_doc())
    inst = built.instance
    late = Solution([Route(0, [5, 1, 2, 3, 4])], set())  # E at 13:00 before A by 12:00
    verdict = verify(inst, late)
    assert not verdict.feasible
    with pytest.raises(ValueError, match="SHEETS_NEED_A_FEASIBLE_PLAN"):
        route_sheets(inst, late, verdict)
    fine = Solution([Route(0, [1, 2, 3, 4, 5])], set())
    with pytest.raises(ValueError, match="SHEETS_PLACES_MISMATCH"):
        route_sheets(inst, fine, verify(inst, fine), built.places[:-1])
    (plain,) = route_sheets(inst, fine, verify(inst, fine))
    assert plain.rows[1].lat is None and plain.rows[1].place == "#1"


@pytest.mark.parametrize(
    ("n", "text"),
    [(1, "1 рейс"), (2, "2 рейса"), (4, "4 рейса"), (5, "5 рейсов"), (11, "11 рейсов"),
     (12, "12 рейсов"), (21, "21 рейс"), (22, "22 рейса"), (111, "111 рейсов")],
)  # fmt: skip
def test_russian_plural_of_trips(n: int, text: str) -> None:
    assert _trips_ru(n) == text


# -- command line ----------------------------------------------------------------


def test_cli_solves_a_geo_day_into_route_sheets(tmp_path: Path) -> None:
    code = main(
        ["vrp-solve", "--geo", str(EXAMPLE), "--iterations", "200", "--sheets", "--svg",
         "--out-dir", str(tmp_path)]
    )  # fmt: skip
    assert code == 0
    text = (tmp_path / "route-sheets.md").read_text(encoding="utf-8")
    assert text.startswith("# Маршрутные листы") and "₽" in text
    rows = list(csv.DictReader(io.StringIO((tmp_path / "route-sheets.csv").read_text("utf-8"))))
    assert len({r["order"] for r in rows if r["kind"] == "delivery"}) == 45
    assert (tmp_path / "routes.svg").exists() and (tmp_path / "solution.json").exists()
    assert (tmp_path / "route-sheets.svg").read_text("utf-8").startswith("<svg")

    code = main(
        ["vrp-solve", "--geo", str(EXAMPLE), "--iterations", "50", "--sheets", "--lang", "en",
         "--out-dir", str(tmp_path / "en")]
    )  # fmt: skip
    assert code == 0
    assert (tmp_path / "en" / "route-sheets.md").read_text("utf-8").startswith("# Route sheets")


def test_cli_reports_a_bad_geo_file_in_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.geo.json"
    bad.write_text(json.dumps({"format": "nope"}), encoding="utf-8")
    assert main(["vrp-solve", "--geo", str(bad), "--out-dir", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert "GEO_FORMAT" in err and "Traceback" not in err


# -- truck restrictions and truck-aware matrices -------------------------------


def _zoned_doc() -> dict[str, Any]:
    """The tiny day with a centre zone closed to vehicles over 3.5 t or 3 m."""
    doc = _doc()
    doc["zones"] = [
        {"id": "centre", "polygon": [[55.765, 52.42], [55.775, 52.42], [55.775, 52.44],
                                     [55.765, 52.44]],
         "max_gross_weight_t": 3.5, "max_height_m": 3.0}
    ]  # fmt: skip
    van = doc["vehicle_types"][0] | {"id": "van", "gross_weight_t": 3.5, "height_m": 2.7}
    truck = van | {"id": "truck", "gross_weight_t": 12.0, "height_m": 3.8, "capacity": [5000, 30]}
    doc["vehicle_types"] = [van, truck]
    return doc


def test_zones_close_stops_to_vehicles_over_the_limits() -> None:
    built = geo.build(_zoned_doc())
    inst = built.instance
    a = inst.requests[0]  # its drop (55.77, 52.43) lies inside the centre
    assert "zone:centre" in a.skills
    assert all("zone:centre" not in r.skills for r in inst.requests[1:])
    van, truck = inst.vehicle_types
    assert "zone:centre" in van.skills and "zone:centre" not in truck.skills
    result = solve(inst, AlnsConfig(iterations=200, seed=1))
    assert result.verdict.feasible and not result.verdict.unassigned
    serving = next(r for r in result.solution.routes if a.delivery in r.nodes)
    assert inst.vehicle_types[serving.vehicle_type].id == "van"


def test_zone_shapes_limits_and_errors() -> None:
    circle = geo.Zone.parse({"id": "c", "center": [55.75, 52.40], "radius_km": 1.0,
                             "max_axle_load_t": 6, "banned_types": ["tractor"]})  # fmt: skip
    assert circle.contains(55.755, 52.40) and not circle.contains(55.77, 52.40)
    assert circle.admits("van", {"axle_load_t": 3})
    assert not circle.admits("truck", {"axle_load_t": 10})
    assert not circle.admits("tractor", {"axle_load_t": 3})
    with pytest.raises(ValueError, match="GEO_VEHICLE_ATTRIBUTE_MISSING:van:axle_load_t:c"):
        circle.admits("van", {})
    with pytest.raises(ValueError, match="GEO_ZONE_INVALID:x:polygon_or_circle"):
        geo.Zone.parse({"id": "x", "polygon": [[0, 0], [1, 1]]})


def test_valhalla_matrices_in_both_answer_shapes() -> None:
    pts = [(55.75 + 0.01 * k, 52.40) for k in range(3)]
    bodies: list[dict[str, Any]] = []

    def verbose(url: str, body: bytes, timeout: float) -> bytes:
        req = json.loads(body)
        bodies.append(req)
        assert url == "http://valhalla.test/sources_to_targets"
        n, m = len(req["sources"]), len(req["targets"])
        rows = [[{"time": 60.0 * abs(i - j), "distance": 1.0 * abs(i - j)} for j in range(m)]
                for i in range(n)]  # fmt: skip
        return json.dumps({"sources_to_targets": rows}).encode()

    profile = {"valhalla": {"costing": "truck", "options": {"weight": 12, "height": 3.8}}}
    mins, km = geo.valhalla_source("http://valhalla.test/", opener=verbose)(pts, profile)
    assert mins[0][2] == pytest.approx(2.0) and km[2][0] == pytest.approx(2.0)
    assert bodies[0]["costing"] == "truck"
    assert bodies[0]["costing_options"] == {"truck": {"weight": 12, "height": 3.8}}

    def concise(url: str, body: bytes, timeout: float) -> bytes:
        req = json.loads(body)
        n, m = len(req["sources"]), len(req["targets"])
        table = {"durations": [[120.0] * m for _ in range(n)],
                 "distances": [[3.0] * m for _ in range(n)]}  # fmt: skip
        return json.dumps({"sources_to_targets": table}).encode()

    mins, km = geo.valhalla_source("http://valhalla.test", block=2, opener=concise)(pts, {})
    assert mins[1][0] == pytest.approx(2.0) and km[0][1] == pytest.approx(3.0)

    def refuse(url: str, body: bytes, timeout: float) -> bytes:
        return json.dumps({"error_code": 171, "error": "No suitable edges"}).encode()

    with pytest.raises(ValueError, match="GEO_VALHALLA_171"):
        geo.valhalla_source("http://valhalla.test", opener=refuse)(pts, {})

    def no_length(url: str, body: bytes, timeout: float) -> bytes:
        cell = {"time": 60.0, "distance": None}
        return json.dumps({"sources_to_targets": [[cell] * 3] * 3}).encode()

    with pytest.raises(ValueError, match=r"GEO_VALHALLA_NO_ROUTE:55\.75,52\.4->55\.75,52\.4"):
        geo.valhalla_source("http://valhalla.test", opener=no_length)(pts, {})
    with pytest.raises(ValueError, match="GEO_VALHALLA_URL_INVALID"):
        geo.valhalla_source("file:///etc")


VRPLIB_TINY = "\n".join(
    [
        "NAME : tiny", "TYPE : VRPTW", "DIMENSION : 3", "VEHICLES : 2", "CAPACITY : 10",
        "SERVICE_TIME : 5", "EDGE_WEIGHT_TYPE : EUC_2D", "NODE_COORD_SECTION",
        "1 0 0", "2 3 4", "3 1 1", "DEMAND_SECTION", "1 0", "2 4", "3 5",
        "TIME_WINDOW_SECTION", "1 0 100", "2 10 20", "3 0 50", "DEPOT_SECTION", "1", "-1",
        "EOF",
    ]
)  # fmt: skip


def test_vrplib_reader_follows_each_rounding_convention() -> None:
    from mobiroute.vrp.io import load_benchmark, parse_vrplib

    exact = parse_vrplib(VRPLIB_TINY)
    dimacs = parse_vrplib(VRPLIB_TINY, rounding="dimacs")
    rounded = parse_vrplib(VRPLIB_TINY, rounding="round")

    def dist(inst: Instance) -> Any:
        return inst.profiles["default"].distance

    assert dist(exact)[0][2] == pytest.approx(2**0.5)
    assert dist(dimacs)[0][2] == 1.4 and dist(rounded)[0][2] == 1.0
    assert dist(rounded)[0][1] == 5.0
    assert exact.nodes[1].service == 5.0 and exact.nodes[0].service == 0.0
    assert (exact.nodes[1].earliest, exact.nodes[1].latest) == (10.0, 20.0)
    assert exact.vehicle_types[0].count == 2 and exact.vehicle_penalty == 0.0
    with pytest.raises(ValueError, match="VRPLIB_ROUNDING"):
        parse_vrplib(VRPLIB_TINY, rounding="ceil")
    path = ROOT / "benchmark" / "instances" / "uchoa-x" / "X-n502-k39.vrp"
    inst, digest = load_benchmark(path)
    assert inst.n_requests == 501 and inst.source == "vrplib:round" and len(digest) == 64


def test_duty_time_prices_the_waiting_everywhere() -> None:
    from mobiroute.vrp.fleet import route_money
    from mobiroute.vrp.insertion import Compiled
    from mobiroute.vrp.solution import evaluate, route_cost

    doc = _doc()
    doc["time_cost"] = "duty"
    duty = geo.build(doc).instance
    plain = geo.build(_doc()).instance
    nodes = [1, 2, 3, 4, 5]
    plan = Solution([Route(0, nodes)], set())
    _dist, driving, service = route_cost(plain, 0, nodes)
    wait = route_timing(duty, 0, nodes).min_duration - driving - service
    assert wait > 30.0  # the route waits for E's afternoon window
    rate = duty.vehicle_types[0].cost_per_time
    assert evaluate(duty, plan).total == pytest.approx(evaluate(plain, plan).total + rate * wait)
    assert route_money(Compiled(duty), 0, nodes) == pytest.approx(evaluate(duty, plan).total)
    verdict = verify(duty, plan)
    (sheet,) = route_sheets(duty, plan, verdict)
    assert sheet.cost == pytest.approx(verdict.cost.total)
    result = solve(duty, AlnsConfig(iterations=200, seed=1))
    assert result.verdict.feasible
    sheets = route_sheets(duty, result.solution, result.verdict)
    assert sum(s.cost for s in sheets) == pytest.approx(result.verdict.cost.total)
    with pytest.raises(ValueError, match="VRP_TIME_COST_INVALID"):
        geo.build(_doc() | {"time_cost": "hourly"})
