"""A matrix source that remembers: the same matrices for a fraction of the cells."""

from __future__ import annotations

import json
import random
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from mobiroute.vrp import geo
from mobiroute.vrp.model import Matrix

VAN = {"speed_kmh": 32, "detour": 1.3}
Place = tuple[float, float]


def places(n: int, seed: int = 1) -> list[Place]:
    rng = random.Random(seed)
    return [(55.7 + rng.random() / 10, 52.3 + rng.random() / 5) for _ in range(n)]


class Osrm:
    """An OSRM ``table`` service over great circles that counts its cells."""

    def __init__(self) -> None:
        self.cells: list[tuple[int, int]] = []
        self.down = False

    def __call__(self, url: str, timeout: float) -> bytes:
        if self.down:
            return json.dumps({"code": "TooBig"}).encode()
        parts = urlsplit(url)
        points = [
            (float(lat), float(lon))
            for lon, lat in (p.split(",") for p in parts.path.rsplit("/", 1)[1].split(";"))
        ]
        query = parse_qs(parts.query)
        ends = [
            [points[int(k)] for k in query[side][0].split(";")]
            for side in ("sources", "destinations")
        ]
        self.cells.append((len(ends[0]), len(ends[1])))
        km = [[geo.haversine_km(a, b) for b in ends[1]] for a in ends[0]]
        body = {
            "code": "Ok",
            "durations": [[90.0 * d for d in row] for row in km],
            "distances": [[1000.0 * d for d in row] for row in km],
        }
        return json.dumps(body).encode()


def test_a_remembered_source_returns_the_same_matrices_to_the_last_bit() -> None:
    rng = random.Random(3)
    known = places(12)
    source = geo.Remembered(geo.haversine_matrices)
    for _ in range(60):
        asked = rng.choices(known, k=rng.randint(1, 14))  # repeats included
        if rng.random() < 0.7:
            asked = list(dict.fromkeys(asked))
        assert source(asked, VAN) == geo.haversine_matrices(asked, VAN)


def test_one_order_more_takes_one_row_and_one_column() -> None:
    server = Osrm()
    day = places(9)
    once = geo.osrm_source("http://osrm.test", opener=Osrm())
    source = geo.Remembered(geo.osrm_source("http://osrm.test", opener=server))
    assert source(day[:8], {}) == once(day[:8], {})
    assert server.cells == [(8, 8)]
    # The new place may stand anywhere among the others.
    longer = [*day[:3], day[8], *day[3:8]]
    assert source(longer, {}) == once(longer, {})
    assert server.cells == [(8, 8), (8, 1), (1, 9)]
    # Fewer places, another order, the same again: nothing to ask for.
    for known in (day[:8], day[::-1], day[2:5], longer):
        assert source(known, {}) == once(known, {})
    assert len(server.cells) == 3


def test_every_profile_is_remembered_by_itself() -> None:
    day = places(4)
    source = geo.Remembered(geo.haversine_matrices)
    slow = {**VAN, "speed_kmh": 16}
    for profile in (VAN, slow, VAN, slow):
        assert source(day, profile) == geo.haversine_matrices(day, profile)


def test_valhalla_is_asked_for_a_part_too() -> None:
    cells: list[tuple[int, int]] = []

    def answer(url: str, body: bytes, timeout: float) -> bytes:
        ask = json.loads(body)
        ends = [[(p["lat"], p["lon"]) for p in ask[side]] for side in ("sources", "targets")]
        cells.append((len(ends[0]), len(ends[1])))
        km = [[geo.haversine_km(a, b) for b in ends[1]] for a in ends[0]]
        table = {"durations": [[60.0 * d for d in row] for row in km], "distances": km}
        return json.dumps({"sources_to_targets": table}).encode()

    day = places(6)
    once = geo.valhalla_source("http://valhalla.test", opener=answer)
    source = geo.Remembered(once)
    source(day[:5], {})
    extended = source(day, {})
    assert cells == [(5, 5), (5, 1), (1, 6)]
    assert extended == once(day, {})


def test_a_plain_function_is_asked_for_the_whole_unless_all_is_known() -> None:
    asked: list[int] = []

    def plain(points: Sequence[Place], profile: Mapping[str, Any]) -> tuple[Matrix, Matrix]:
        asked.append(len(points))
        return geo.haversine_matrices(points, profile)

    day = places(5)
    source = geo.Remembered(plain)
    for part in (day[:4], day, day[:3], day[::-1]):
        assert source(part, VAN) == geo.haversine_matrices(part, VAN)
    assert asked == [4, 5]


def test_a_router_that_fails_leaves_the_memory_as_it_was() -> None:
    server = Osrm()
    day = places(5)
    source = geo.Remembered(geo.osrm_source("http://osrm.test", opener=server))
    source(day[:4], {})
    server.down = True
    with pytest.raises(ValueError, match="GEO_OSRM_TooBig"):
        source(day, {})
    source(day[:4], {})
    server.down = False
    source(day, {})
    assert server.cells == [(4, 4), (4, 1), (1, 5)]


def test_only_the_last_matrices_are_kept() -> None:
    server = Osrm()
    day = places(9)
    source = geo.Remembered(geo.osrm_source("http://osrm.test", opener=server), keep=1)
    source(day[:3], {})
    source(day[3:6], {})
    source(day[:3], {})
    assert server.cells == [(3, 3)] * 3


def test_a_day_built_from_memory_is_the_same_day() -> None:
    def order(k: int, place: Place) -> dict[str, Any]:
        stop = {"lat": place[0], "lon": place[1], "service_min": 5}
        return {"id": f"A{k}", "delivery": stop, "demand": [1]}

    spots = places(7)
    day = {
        "format": geo.FORMAT,
        "name": "day",
        "dimensions": ["kg"],
        "depots": [{"id": "D", "lat": 55.75, "lon": 52.4}],
        "orders": [order(k, spots[k]) for k in range(6)],
        "vehicle_types": [
            {"id": "van", "count": 2, "capacity": [9], "depot": "D", "trips": {"max": 2}}
        ],
        "profiles": {"van": VAN},
    }
    source = geo.Remembered(geo.haversine_matrices)
    assert geo.build(day, source=source) == geo.build(day)
    more = {**day, "orders": [*day["orders"], order(6, spots[6])]}
    assert geo.build(more, source=source) == geo.build(more)
    fewer = {**day, "orders": day["orders"][2:]}
    assert geo.build(fewer, source=source) == geo.build(fewer)
