"""From coordinates to an instance: geographic input and road matrices.

Format ``mobiroute.vrp.geo.v1`` (JSON). Times are ``"HH:MM"`` strings,
durations are minutes, distances kilometres::

    {
      "format": "mobiroute.vrp.geo.v1",
      "name": "city-day",
      "currency": "RUB",
      "dimensions": ["kg", "m3", "pallets"],
      "depots": [{"id": "DC", "lat": 55.74, "lon": 52.40, "open": "06:00",
                  "close": "22:00", "load_min": 20, "name": "warehouse"}],
      "orders": [{"id": "A17",
                  "pickup":   {"lat": ..., "lon": ..., "from": "08:00", "to": "10:00",
                               "service_min": 20, "name": "supplier"},
                  "delivery": {"lat": ..., "lon": ..., "from": "09:00", "to": "13:00",
                               "service_min": 15, "name": "customer"},
                  "demand": [420, 1.6, 1], "skills": ["cold"],
                  "penalty": null, "max_ride_min": null}],
      "zones": [{"id": "center", "polygon": [[55.75, 52.38], [55.77, 52.38],
                                             [55.77, 52.43], [55.75, 52.43]],
                 "max_gross_weight_t": 3.5, "max_height_m": 3.0,
                 "banned_types": []}],
      "vehicle_types": [{"id": "van", "count": 6, "capacity": [1500, 9, 4],
                         "gross_weight_t": 3.5, "height_m": 2.7,
                         "depot": "DC", "end_depot": "DC",
                         "shift": ["06:00", "20:00"], "max_duration_min": 600,
                         "fixed_cost": 0, "cost_per_km": 18, "cost_per_hour": 450,
                         "skills": ["tail_lift"], "profile": "van", "hired": false,
                         "rests": {"max_driving_min": 270, "duration_min": 45,
                                   "split_min": [15, 30]},
                         "trips": {"max": 2, "reload_min": 30}}],
      "profiles": {"van": {"speed_kmh": 32, "detour": 1.3},
                   "truck": {"speed_kmh": 26, "detour": 1.3, "osrm_time_factor": 1.25}}
    }

A ``zone`` is a polygon or a circle (``center``, ``radius_km``) with road-sign
limits: ``max_gross_weight_t`` (sign 3.11), ``max_axle_load_t`` (3.12),
``max_height_m`` (3.13), ``banned_types`` (3.4 or a pass regime). Stops inside
it may be served only by vehicle types that keep every limit; those types
must state ``gross_weight_t``, ``axle_load_t`` or ``height_m`` as needed.
A profile may carry ``"valhalla": {"costing": "truck", "options": {"weight":
12, "height": 3.8, "axle_load": 8, "hazmat": false}}`` for truck-aware
matrices from a Valhalla server (``vrp-solve --valhalla URL``).

An order without ``pickup`` is loaded at the depot; without ``delivery`` it
is a collection. ``rests``, ``trips``, ``traffic`` and ``currency`` (a label
for route sheets) are optional. ``traffic`` is one speed profile for the
whole network (``starts`` as ``"HH:MM"``, ``factors`` as shares of free-flow
speed). A file that sets ``traffic`` and also ``rests`` or ``max_ride_min``
is refused (``VRP_TRAFFIC_WITH_RIDE_LIMITS_OR_RESTS_UNSUPPORTED``): each rule
is solved, the two are not solved on the same day. ``count`` and
``trips.max`` are whole numbers; ``2.7`` is an error, not two.

Road matrices come from one of two sources:

* ``haversine`` (offline): great-circle distance times a detour factor, at
  the profile's average speed. Good enough to try the engine on real
  places; a routing engine is better.
* ``osrm``: the ``table`` service of an OSRM server (Luxen & Vetter 2011),
  queried in blocks of ``block`` points, durations in seconds and distances
  in metres converted to minutes and kilometres; a profile's
  ``osrm_time_factor`` slows a car profile down for trucks.

Whatever the source, it gets every pair of coordinates once: a day of 200
orders from one warehouse is a table of 201 places, not of 401 stops, a
quarter of the cells to compute, or to pay for. :class:`Remembered` goes on
from there: a day with one order more is asked for one row and one column.

Plane coordinates of the instance (for maps) are an equirectangular
projection around the mean latitude, in kilometres.
"""

from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from operator import itemgetter
from typing import Any, NamedTuple

from mobiroute.vrp.model import (
    BreakRule,
    Instance,
    Matrix,
    Node,
    Profile,
    Request,
    SpeedProfile,
    VehicleType,
    add_reload_stops,
    has_code,
    items_of,
    refuse_unknown,
    require_count,
    require_flag,
    require_names,
    require_number,
    require_whole,
)

EARTH_KM = 6371.0088
FORMAT = "mobiroute.vrp.geo.v1"

Points = Sequence[tuple[float, float]]
#: ``points -> (minutes, kilometres)`` for one profile.
MatrixSource = Callable[[Points, Mapping[str, Any]], tuple[Matrix, Matrix]]
#: ``origins, destinations -> (minutes, kilometres)`` for one profile.
Table = Callable[[Points, Points, Mapping[str, Any]], tuple[Matrix, Matrix]]


@dataclass(frozen=True, slots=True)
class Router:
    """A matrix source that can be asked for a part of the matrix."""

    table: Table

    def __call__(self, points: Points, profile: Mapping[str, Any]) -> tuple[Matrix, Matrix]:
        return self.table(points, points, profile)


@dataclass(frozen=True, slots=True)
class Place:
    """What a node of the instance is in the real world."""

    lat: float
    lon: float
    label: str
    order: str | None
    role: str  # "depot", "pickup", "delivery", "reload"


@dataclass(frozen=True, slots=True)
class GeoInstance:
    """An instance built from coordinates, with the places behind its nodes."""

    instance: Instance
    places: tuple[Place, ...]
    currency: str = ""


def minutes(text: str) -> float:
    """``"HH:MM"`` to minutes after midnight (``"24:00"`` and later allowed)."""
    if not isinstance(text, str):
        raise ValueError(f"GEO_TIME_INVALID:{text!r}")
    try:
        hours, mins = text.strip().split(":")
        value = int(hours) * 60 + int(mins)
    except ValueError as exc:
        raise ValueError(f"GEO_TIME_INVALID:{text}") from exc
    if not 0 <= int(mins) < 60 or value < 0:
        raise ValueError(f"GEO_TIME_INVALID:{text}")
    return float(value)


def clock(value: float) -> str:
    """Minutes after midnight to ``"HH:MM"`` (rounded to the minute)."""
    total = round(value)
    return f"{total // 60:02d}:{total % 60:02d}"


def _finite(value: object, code: str, *, low: float = 0.0, strict: bool = False) -> float:
    """A finite JSON number not below ``low`` (above it if ``strict``).

    Zone limits, vehicle sizes, speeds and radii are geo-only data that the
    model does not check again. ``NaN`` makes ``value > limit`` false, so a
    40 t truck would pass a 3.5 t sign, and an infinite speed would make
    every drive take no time.
    """
    number = require_number(value, code)
    if not math.isfinite(number) or number < low or (strict and number == low):
        raise ValueError(code)
    return number


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance between ``(lat, lon)`` points in kilometres."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


def _great_circles(points: Points) -> list[list[float]]:
    """:func:`haversine_km` of all pairs, computed once for both directions."""
    known = [(math.radians(lat), math.radians(lon)) for lat, lon in points]
    placed = [(lat, lon, math.cos(lat)) for lat, lon in known]
    rows = [[0.0] * len(placed) for _ in placed]
    for i, (lat1, lon1, cos1) in enumerate(placed):
        row = rows[i]
        for j in range(i):
            lat2, lon2, cos2 = placed[j]
            h = math.sin((lat2 - lat1) / 2) ** 2 + cos1 * cos2 * math.sin((lon2 - lon1) / 2) ** 2
            row[j] = rows[j][i] = 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))
    return rows


def haversine_matrices(points: Points, profile: Mapping[str, Any]) -> tuple[Matrix, Matrix]:
    """Offline matrices: great circle times ``detour``, at ``speed_kmh``."""
    return _by_speed(_great_circles(points), profile)


def _haversine_table(
    origins: Points, destinations: Points, profile: Mapping[str, Any]
) -> tuple[Matrix, Matrix]:
    """A part of :func:`haversine_matrices`, the same to the last bit."""
    return _by_speed([[haversine_km(a, b) for b in destinations] for a in origins], profile)


def _by_speed(circles: list[list[float]], profile: Mapping[str, Any]) -> tuple[Matrix, Matrix]:
    detour = _finite(profile.get("detour", 1.3), "GEO_PROFILE_INVALID", low=1.0)
    speed = _finite(profile["speed_kmh"], "GEO_PROFILE_INVALID", strict=True)
    km = tuple(tuple(detour * d for d in row) for row in circles)
    mins = tuple(tuple(d / speed * 60.0 for d in row) for row in km)
    return mins, km


class _Known(NamedTuple):
    """A matrix as its source returned it, and the row of every place."""

    seat: dict[tuple[float, float], int]
    minutes: Matrix
    km: Matrix


class Remembered:
    """A matrix source that is not asked twice for the same pair of places.

    A day with one order more is the last day and one row and one column. A
    router is asked for these two only, which matters most where every cell
    is paid for: a new order on a day of 400 places takes 801 cells, not
    160,801. The last ``keep`` matrices of every profile are held as they were
    returned, so remembering them takes no copies. A source that cannot be
    asked for a part (a plain function) is asked for the whole again unless
    it is all known.
    """

    def __init__(self, source: MatrixSource, *, keep: int = 4) -> None:
        self.source = source
        self.keep = keep
        self._table: Table | None = (
            _haversine_table if source is haversine_matrices else getattr(source, "table", None)
        )
        self._known: dict[str, list[_Known]] = {}

    def __call__(self, points: Points, profile: Mapping[str, Any]) -> tuple[Matrix, Matrix]:
        known = self._known.setdefault(json.dumps(profile, sort_keys=True), [])
        places = list(points)
        last = max(known, key=lambda k: sum(1 for p in places if p in k.seat), default=None)
        if last is not None and places == list(last.seat):
            return last.minutes, last.km
        unknown = {p for p in places if last is None or p not in last.seat}
        if last is None or (unknown and (self._table is None or len(unknown) == len(set(places)))):
            minutes, km = self.source(places, profile)
        else:
            minutes, km = self._extended(last, places, profile)
        if len(set(places)) == len(places):
            known.insert(0, _Known({p: k for k, p in enumerate(places)}, minutes, km))
            del known[self.keep :]
        return minutes, km

    def _extended(
        self, last: _Known, places: Points, profile: Mapping[str, Any]
    ) -> tuple[Matrix, Matrix]:
        """The matrix of these places from the last one and the two parts it lacks."""
        old = [p for p in dict.fromkeys(places) if p in last.seat]
        new = [p for p in dict.fromkeys(places) if p not in last.seat]
        nothing: Matrix = ((),) * len(old)
        right, below = (nothing, nothing), (nothing[:0], nothing[:0])
        if new and self._table is not None:
            right = self._table(old, new, profile)
            below = self._table(new, [*old, *new], profile)
        place = {p: k for k, p in enumerate([*old, *new])}
        kept = _picker([last.seat[p] for p in old])
        order = _picker([place[p] for p in places])

        def joined(known: Matrix, right: Matrix, below: Matrix) -> Matrix:
            rows = [
                order((*kept(known[last.seat[p]]), *more))
                for p, more in zip(old, right, strict=True)
            ]
            rows += [order(row) for row in below]
            return tuple(rows[place[p]] for p in places)

        return joined(last.minutes, right[0], below[0]), joined(last.km, right[1], below[1])


def _picker(seats: Sequence[int]) -> Callable[[Sequence[float]], tuple[float, ...]]:
    """Reads these positions of a row, also where there is one or none."""
    if len(seats) > 1:
        return itemgetter(*seats)
    return lambda row: tuple(row[k] for k in seats)


#: Answers of a router or of the proxy before it that a second try may clear.
_BUSY = frozenset({429, 502, 503, 504})
#: Seconds before the second and the third try.
_PAUSES = (0.5, 2.0)


def _fetch(request: str | urllib.request.Request, limit: float, router: str) -> bytes:
    """Body of a router's answer, asked for again while the router is busy.

    A router names the reason of a refusal in the body of its 4xx answer, so
    that body is read like any other. An error page that is not JSON leaves
    only its status: ``GEO_OSRM_HTTP_502``.
    """
    pauses = iter(_PAUSES)
    while True:
        try:
            with urllib.request.urlopen(request, timeout=limit) as resp:
                body: bytes = resp.read()
                return body
        except urllib.error.HTTPError as exc:
            with exc:
                body = exc.read()
            pause = next(pauses, None) if exc.code in _BUSY else None
            if pause is not None:
                time.sleep(pause)
                continue
            try:
                _answer(body, router)
            except ValueError:
                raise ValueError(f"GEO_{router}_HTTP_{exc.code}") from exc
            return body


def _answer(body: bytes, router: str) -> Mapping[str, Any]:
    """The JSON object a router answered with."""
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise ValueError(f"GEO_{router}_ANSWER") from exc
    if not isinstance(data, Mapping):
        raise ValueError(f"GEO_{router}_ANSWER")
    return data


def _refusal(router: str, code: object, text: object) -> ValueError:
    return ValueError(f"GEO_{router}_{code}" + (f":{text}" if text else ""))


def _no_route(router: str, a: tuple[float, float], b: tuple[float, float]) -> ValueError:
    """Names the two places the way they stand in the order, to be looked up there."""
    return ValueError(f"GEO_{router}_NO_ROUTE:{a[0]},{a[1]}->{b[0]},{b[1]}")


def osrm_source(
    base_url: str,
    *,
    osrm_profile: str = "driving",
    block: int = 100,
    timeout: float = 30.0,
    opener: Callable[[str, float], bytes] | None = None,
) -> Router:
    """Matrices from an OSRM ``table`` service, requested in blocks.

    ``block`` is the most points per request side (OSRM's default
    ``--max-table-size`` is 100). ``opener`` replaces the HTTP call in tests.
    """

    if urllib.parse.urlsplit(base_url).scheme not in {"http", "https"}:
        raise ValueError("GEO_OSRM_URL_INVALID")
    get = opener or (lambda url, limit: _fetch(url, limit, "OSRM"))

    def table(
        origins: Points, destinations: Points, profile: Mapping[str, Any]
    ) -> tuple[Matrix, Matrix]:
        factor = _finite(profile.get("osrm_time_factor", 1.0), "GEO_PROFILE_INVALID", strict=True)
        secs = [[0.0] * len(destinations) for _ in origins]
        metres = [[0.0] * len(destinations) for _ in origins]
        for src in _blocks(len(origins), block):
            for dst in _blocks(len(destinations), block):
                # Only this block's points go into the URL: with every point of
                # the day in each request, a thousand stops make a URL of about
                # 22 kB that proxies and OSRM's own server cut off.
                ends = [origins[k] for k in src], [destinations[k] for k in dst]
                local = {p: x for x, p in enumerate(dict.fromkeys([*ends[0], *ends[1]]))}
                coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in local)
                query = urllib.parse.urlencode(
                    {
                        "sources": ";".join(str(local[p]) for p in ends[0]),
                        "destinations": ";".join(str(local[p]) for p in ends[1]),
                        "annotations": "duration,distance",
                    }
                )
                url = f"{base_url.rstrip('/')}/table/v1/{osrm_profile}/{coords}?{query}"
                data = _answer(get(url, timeout), "OSRM")
                if data.get("code") != "Ok":
                    raise _refusal("OSRM", data.get("code", "ERROR"), data.get("message"))
                # A drive without a length would cost nothing, so a missing
                # distance is an error like a missing duration. Servers older
                # than 5.18 leave the whole table of distances out.
                for key, out in (("durations", secs), ("distances", metres)):
                    if key not in data:
                        raise ValueError(f"GEO_OSRM_ANSWER:{key}")
                    for a, row in zip(src, data[key], strict=True):
                        for b, value in zip(dst, row, strict=True):
                            if value is None:
                                raise _no_route("OSRM", origins[a], destinations[b])
                            out[a][b] = float(value)
        mins = tuple(tuple(factor * v / 60.0 for v in row) for row in secs)
        km = tuple(tuple(v / 1000.0 for v in row) for row in metres)
        return mins, km

    return Router(table)


def _blocks(n: int, block: int) -> list[range]:
    return [range(k, min(n, k + block)) for k in range(0, n, block)]


@dataclass(frozen=True, slots=True)
class Zone:
    """An area some vehicles may not serve: a polygon or a circle with limits.

    The limits read like road signs: gross weight (3.11), axle load (3.12),
    height (3.13), or listed vehicle types (3.4, a pass regime). A stop inside
    the zone requires the zone's skill; a vehicle type gets it when it keeps
    every limit. Through traffic is the router's business (a truck-aware
    matrix such as :func:`valhalla_source`).
    """

    id: str
    polygon: tuple[tuple[float, float], ...] = ()
    center: tuple[float, float] | None = None
    radius_km: float = 0.0
    max_gross_weight_t: float | None = None
    max_axle_load_t: float | None = None
    max_height_m: float | None = None
    banned_types: frozenset[str] = frozenset()

    @property
    def skill(self) -> str:
        return f"zone:{self.id}"

    @classmethod
    def parse(cls, raw: Mapping[str, Any]) -> Zone:
        zid = str(raw.get("id", ""))
        if not zid:
            raise ValueError("GEO_ZONE_INVALID:id")
        point = f"GEO_ZONE_INVALID:{zid}:polygon"
        polygon = tuple(
            (_finite(a, point, low=-180.0), _finite(b, point, low=-180.0))
            for a, b in raw.get("polygon", ())
        )
        center = raw.get("center")
        if (len(polygon) < 3) == (center is None):
            raise ValueError(f"GEO_ZONE_INVALID:{zid}:polygon_or_circle")

        def limit(key: str) -> float | None:
            value = raw.get(key)
            return None if value is None else _finite(value, f"GEO_ZONE_INVALID:{zid}:{key}")

        return cls(
            id=zid,
            polygon=polygon,
            center=None
            if center is None
            else (
                _finite(center[0], f"GEO_ZONE_INVALID:{zid}:center", low=-180.0),
                _finite(center[1], f"GEO_ZONE_INVALID:{zid}:center", low=-180.0),
            ),
            radius_km=_finite(raw.get("radius_km", 0.0), f"GEO_ZONE_INVALID:{zid}:radius_km"),
            max_gross_weight_t=limit("max_gross_weight_t"),
            max_axle_load_t=limit("max_axle_load_t"),
            max_height_m=limit("max_height_m"),
            banned_types=require_names(
                raw.get("banned_types", []), f"GEO_ZONE_INVALID:{zid}:banned_types"
            ),
        )

    def contains(self, lat: float, lon: float) -> bool:
        if self.center is not None:
            return haversine_km((lat, lon), self.center) <= self.radius_km
        inside = False  # ray casting on (lon, lat), fine at city scale
        pts = self.polygon
        for (lat1, lon1), (lat2, lon2) in zip(pts, pts[1:] + pts[:1], strict=True):
            if (lat1 > lat) != (lat2 > lat):
                cross = lon1 + (lat - lat1) * (lon2 - lon1) / (lat2 - lat1)
                if lon < cross:
                    inside = not inside
        return inside

    def admits(self, type_id: str, vt: Mapping[str, Any]) -> bool:
        """Whether a vehicle type keeps every limit of the zone."""
        if type_id in self.banned_types:
            return False
        for key, limit in (
            ("gross_weight_t", self.max_gross_weight_t),
            ("axle_load_t", self.max_axle_load_t),
            ("height_m", self.max_height_m),
        ):
            if limit is None:
                continue
            value = vt.get(key)
            if value is None:
                raise ValueError(f"GEO_VEHICLE_ATTRIBUTE_MISSING:{type_id}:{key}:{self.id}")
            if _finite(value, f"GEO_VEHICLE_ATTRIBUTE_INVALID:{type_id}:{key}") > limit:
                return False
        return True


def valhalla_source(
    base_url: str,
    *,
    block: int = 50,
    timeout: float = 60.0,
    opener: Callable[[str, bytes, float], bytes] | None = None,
) -> Router:
    """Matrices from Valhalla's ``sources_to_targets``, with truck costing.

    A profile's ``valhalla`` entry picks the costing (``auto``, ``truck``,
    ...) and its options; for trucks those are the vehicle's weight, axle
    load, height, width, length and hazmat flag, so the router avoids roads
    the truck may not use (Valhalla's truck costing). Requests go in blocks
    of ``block`` points; ``opener`` replaces the HTTP call in tests.
    """
    if urllib.parse.urlsplit(base_url).scheme not in {"http", "https"}:
        raise ValueError("GEO_VALHALLA_URL_INVALID")

    def post(url: str, body: bytes, limit: float) -> bytes:
        head = {"Content-Type": "application/json"}
        return _fetch(urllib.request.Request(url, data=body, headers=head), limit, "VALHALLA")

    send = opener or post
    url = f"{base_url.rstrip('/')}/sources_to_targets"

    def table(
        origins: Points, destinations: Points, profile: Mapping[str, Any]
    ) -> tuple[Matrix, Matrix]:
        opts = profile.get("valhalla", {})
        costing = str(opts.get("costing", "auto"))
        mins = [[0.0] * len(destinations) for _ in origins]
        km = [[0.0] * len(destinations) for _ in origins]
        starts, ends = (
            [{"lat": lat, "lon": lon} for lat, lon in side] for side in (origins, destinations)
        )
        for src in _blocks(len(origins), block):
            for dst in _blocks(len(destinations), block):
                body = {
                    "sources": [starts[i] for i in src],
                    "targets": [ends[j] for j in dst],
                    "costing": costing,
                    "costing_options": {costing: dict(opts.get("options", {}))},
                    "units": "kilometers",
                }
                data = _answer(send(url, json.dumps(body).encode(), timeout), "VALHALLA")
                if "error" in data or "error_code" in data:
                    raise _refusal("VALHALLA", data.get("error_code", "ERROR"), data.get("error"))
                for a, row in zip(src, _valhalla_rows(data, len(src), len(dst)), strict=True):
                    for b, (seconds, dist) in zip(dst, row, strict=True):
                        if seconds is None or dist is None:
                            raise _no_route("VALHALLA", origins[a], destinations[b])
                        mins[a][b] = float(seconds) / 60.0
                        km[a][b] = float(dist)
        return tuple(map(tuple, mins)), tuple(map(tuple, km))

    return Router(table)


def _valhalla_rows(data: Mapping[str, Any], rows: int, cols: int) -> list[list[tuple[Any, Any]]]:
    """Both answer shapes: verbose cells, or flat ``durations`` / ``distances``."""
    if "sources_to_targets" in data:
        table = data["sources_to_targets"]
        if isinstance(table, Mapping):  # concise answer (verbose=false)
            durations, distances = table["durations"], table["distances"]
            return [list(zip(durations[i], distances[i], strict=True)) for i in range(rows)]
        return [[(cell.get("time"), cell.get("distance")) for cell in row] for row in table]
    raise ValueError("GEO_VALHALLA_ANSWER")


def _stop(raw: Mapping[str, Any], where: str) -> tuple[float, float, float, float, float, str]:
    if any(isinstance(raw.get(key), bool) for key in ("lat", "lon")):
        raise ValueError(f"GEO_STOP_INVALID:{where}")
    try:
        lat, lon = float(raw["lat"]), float(raw["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"GEO_STOP_INVALID:{where}") from exc
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"GEO_COORDINATES_INVALID:{where}")
    lo = minutes(raw["from"]) if raw.get("from") else 0.0
    hi = minutes(raw["to"]) if raw.get("to") else math.inf
    service = require_number(raw.get("service_min", 0.0), f"GEO_STOP_INVALID:{where}")
    return lat, lon, lo, hi, service, str(raw.get("name", ""))


_FIELDS = {
    "document": frozenset(
        {
            "format",
            "name",
            "currency",
            "dimensions",
            "depots",
            "orders",
            "zones",
            "vehicle_types",
            "profiles",
            "traffic",
            "time_cost",
        }
    ),
    "depot": frozenset({"id", "lat", "lon", "open", "close", "load_min", "name"}),
    "order": frozenset({"id", "pickup", "delivery", "demand", "skills", "penalty", "max_ride_min"}),
    "stop": frozenset({"lat", "lon", "from", "to", "service_min", "name"}),
    "zone": frozenset(
        {
            "id",
            "polygon",
            "center",
            "radius_km",
            "max_gross_weight_t",
            "max_axle_load_t",
            "max_height_m",
            "banned_types",
        }
    ),
    "vehicle_type": frozenset(
        {
            "id",
            "count",
            "capacity",
            "gross_weight_t",
            "axle_load_t",
            "height_m",
            "depot",
            "end_depot",
            "shift",
            "max_duration_min",
            "fixed_cost",
            "cost_per_km",
            "cost_per_hour",
            "skills",
            "profile",
            "hired",
            "rests",
            "trips",
        }
    ),
    "rests": frozenset({"max_driving_min", "duration_min", "split_min"}),
    "trips": frozenset({"max", "reload_min"}),
    "profile": frozenset({"speed_kmh", "detour", "osrm_time_factor", "valhalla"}),
    # ``options`` goes to the Valhalla server as it is: its keys are Valhalla's.
    "valhalla": frozenset({"costing", "options"}),
    "traffic": frozenset({"starts", "factors"}),
}


def _check_fields(data: Mapping[str, Any]) -> None:
    """``GEO_UNKNOWN_FIELD:<path>`` for a key the format does not define.

    ``rest`` for ``rests`` would otherwise load the day without the rest rule.
    """
    code = "GEO_UNKNOWN_FIELD"
    refuse_unknown(data, _FIELDS["document"], code, "")
    for label, dep in items_of(data.get("depots")):
        refuse_unknown(dep, _FIELDS["depot"], code, f"depots.{label}")
    for label, order in items_of(data.get("orders")):
        refuse_unknown(order, _FIELDS["order"], code, f"orders.{label}")
        if isinstance(order, Mapping):
            for role in ("pickup", "delivery"):
                refuse_unknown(order.get(role), _FIELDS["stop"], code, f"orders.{label}.{role}")
    for label, zone in items_of(data.get("zones")):
        refuse_unknown(zone, _FIELDS["zone"], code, f"zones.{label}")
    for label, vt in items_of(data.get("vehicle_types")):
        refuse_unknown(vt, _FIELDS["vehicle_type"], code, f"vehicle_types.{label}")
        if isinstance(vt, Mapping):
            for part in ("rests", "trips"):
                refuse_unknown(vt.get(part), _FIELDS[part], code, f"vehicle_types.{label}.{part}")
    profiles = data.get("profiles")
    if isinstance(profiles, Mapping):
        for name, prof in profiles.items():
            refuse_unknown(prof, _FIELDS["profile"], code, f"profiles.{name}")
            if isinstance(prof, Mapping):
                refuse_unknown(
                    prof.get("valhalla"), _FIELDS["valhalla"], code, f"profiles.{name}.valhalla"
                )
    refuse_unknown(data.get("traffic"), _FIELDS["traffic"], code, "traffic")


def build(
    data: Mapping[str, Any],
    *,
    source: MatrixSource = haversine_matrices,
) -> GeoInstance:
    """Instance and places from a ``mobiroute.vrp.geo.v1`` document.

    Every malformed document ends in a ``ValueError`` whose message starts
    with a code: a missing field is ``GEO_FIELD_MISSING:<name>``, a field of
    the wrong shape ``GEO_FIELD_INVALID:<detail>``, a key the format does
    not define ``GEO_UNKNOWN_FIELD:<path>``; the model's own checks follow
    (``VRP_...``).
    """
    if not isinstance(data, Mapping) or data.get("format") != FORMAT:
        raise ValueError("GEO_FORMAT")
    try:
        _check_fields(data)
        return _build(data, source)
    except KeyError as exc:
        raise ValueError(f"GEO_FIELD_MISSING:{exc.args[0]}") from exc
    except (TypeError, IndexError, AttributeError, OverflowError, ZeroDivisionError) as exc:
        raise ValueError(f"GEO_FIELD_INVALID:{exc}") from exc
    except ValueError as exc:
        if has_code(exc):
            raise
        raise ValueError(f"GEO_FIELD_INVALID:{exc}") from exc


def _spread(matrix: Matrix, seat: Sequence[int]) -> Matrix:
    """The matrix of the stops from that of their places; stops of a place share a row."""
    if len(seat) == len(matrix):
        return matrix
    rows = [tuple(row[k] for k in seat) for row in matrix]
    return tuple(rows[k] for k in seat)


def _build(data: Mapping[str, Any], source: MatrixSource) -> GeoInstance:
    zones = [Zone.parse(raw) for raw in data.get("zones", ())]
    dims = tuple(str(d) for d in data.get("dimensions", ("load",)))
    points: list[tuple[float, float]] = []
    places: list[Place] = []
    raw_nodes: list[tuple[float, float, float, str]] = []  # earliest, latest, service, name
    depot_index: dict[str, int] = {}
    for dep in data["depots"]:
        did = str(dep["id"])
        if did in depot_index:
            raise ValueError(f"GEO_DUPLICATE_DEPOT:{did}")
        lat, lon, _lo, _hi, _svc, name = _stop(dep, did)
        depot_index[did] = len(points)
        points.append((lat, lon))
        places.append(Place(lat, lon, name or did, None, "depot"))
        open_at = minutes(dep["open"]) if dep.get("open") else 0.0
        close_at = minutes(dep["close"]) if dep.get("close") else math.inf
        # Loading before the first departure counts in the shift and the windows.
        load_min = require_number(dep.get("load_min", 0.0), f"GEO_FIELD_INVALID:{did}.load_min")
        raw_nodes.append((open_at, close_at, load_min, name or did))
    requests: list[Request] = []
    seen: set[str] = set()
    for order in data["orders"]:
        oid = str(order["id"])
        if oid in seen:
            raise ValueError(f"GEO_DUPLICATE_ORDER:{oid}")
        seen.add(oid)
        ids: dict[str, int | None] = {"pickup": None, "delivery": None}
        in_zones: set[str] = set()
        for role in ("pickup", "delivery"):
            if order.get(role) is None:
                continue
            lat, lon, lo, hi, svc, name = _stop(order[role], f"{oid}.{role}")
            in_zones |= {z.skill for z in zones if z.contains(lat, lon)}
            ids[role] = len(points)
            points.append((lat, lon))
            places.append(Place(lat, lon, name or f"{oid} {role}", oid, role))
            raw_nodes.append((lo, hi, svc, name))
        demand = tuple(
            require_number(q, f"GEO_FIELD_INVALID:{oid}.demand")
            for q in order.get("demand", (0.0,) * len(dims))
        )
        if len(demand) != len(dims):
            raise ValueError(f"GEO_DEMAND_DIMENSIONS:{oid}")
        ride = order.get("max_ride_min")
        penalty = order.get("penalty")
        requests.append(
            Request(
                oid,
                ids["pickup"],
                ids["delivery"],
                demand,
                require_names(order.get("skills", []), f"GEO_FIELD_INVALID:{oid}.skills")
                | in_zones,
                None if ride is None else require_number(ride, f"GEO_FIELD_INVALID:{oid}.ride"),
                None
                if penalty is None
                else require_number(penalty, f"GEO_FIELD_INVALID:{oid}.penalty"),
            )
        )
    if not points:
        raise ValueError("GEO_NO_PLACES")
    # Plane coordinates for maps: equirectangular around the mean latitude.
    lat0 = math.radians(sum(p[0] for p in points) / len(points))
    lon_ref = min(p[1] for p in points)
    lat_ref = min(p[0] for p in points)
    nodes = tuple(
        Node(
            k,
            lo,
            hi,
            svc,
            EARTH_KM * math.radians(lon - lon_ref) * math.cos(lat0),
            EARTH_KM * math.radians(lat - lat_ref),
            name,
        )
        for k, ((lat, lon), (lo, hi, svc, name)) in enumerate(zip(points, raw_nodes, strict=True))
    )
    traffic = data.get("traffic")
    speed = (
        None
        if traffic is None
        else SpeedProfile(
            tuple(minutes(x) for x in traffic["starts"]),
            tuple(require_number(f, "GEO_FIELD_INVALID:traffic") for f in traffic["factors"]),
        )
    )
    # A supplier or a dock comes up in many orders: the router is asked for
    # every place once, however many stops it has.
    places_once = {place: k for k, place in enumerate(dict.fromkeys(points))}
    seat = [places_once[place] for place in points]
    profiles: dict[str, Profile] = {}
    for pname, prof in data["profiles"].items():
        mins, km = source(tuple(places_once), prof)
        profiles[str(pname)] = Profile(str(pname), _spread(mins, seat), _spread(km, seat), speed)
    if not profiles:
        raise ValueError("GEO_PROFILES_MISSING")
    types: list[VehicleType] = []
    trips: list[tuple[str, int, float]] = []
    for vt in data["vehicle_types"]:
        vid = str(vt["id"])
        start = depot_index.get(str(vt["depot"]))
        end = depot_index.get(str(vt.get("end_depot", vt["depot"])))
        if start is None or end is None:
            raise ValueError(f"GEO_UNKNOWN_DEPOT:{vid}")
        shift = vt.get("shift", ["00:00", "24:00"])
        rests = vt.get("rests")

        def num(value: object, field: str, vid: str = vid) -> float:
            return require_number(value, f"GEO_FIELD_INVALID:{vid}.{field}")

        types.append(
            VehicleType(
                id=vid,
                capacity=tuple(num(q, "capacity") for q in vt["capacity"]),
                count=require_count(vt.get("count", 1), vid),
                start_depot=start,
                end_depot=end,
                shift_start=minutes(shift[0]),
                shift_end=minutes(shift[1]),
                fixed_cost=num(vt.get("fixed_cost", 0.0), "fixed_cost"),
                cost_per_distance=num(vt.get("cost_per_km", 1.0), "cost_per_km"),
                cost_per_time=num(vt.get("cost_per_hour", 0.0), "cost_per_hour") / 60.0,
                max_duration=None
                if vt.get("max_duration_min") is None
                else num(vt["max_duration_min"], "max_duration_min"),
                skills=require_names(vt.get("skills", []), f"GEO_FIELD_INVALID:{vid}.skills")
                | {z.skill for z in zones if z.admits(vid, vt)},
                profile=str(vt.get("profile", next(iter(profiles)))),
                hired=require_flag(vt.get("hired", False), f"GEO_FIELD_INVALID:{vid}.hired"),
                breaks=None
                if rests is None
                else BreakRule(
                    num(rests["max_driving_min"], "rests"),
                    num(rests["duration_min"], "rests"),
                    None
                    if rests.get("split_min") is None
                    else (num(rests["split_min"][0], "rests"), num(rests["split_min"][1], "rests")),
                ),
            )
        )
        if vt.get("trips"):
            max_trips = require_whole(vt["trips"]["max"], f"VRP_TRIPS_INVALID:{vid}", minimum=1)
            if max_trips > 1:
                trips.append((vid, max_trips, num(vt["trips"].get("reload_min", 0), "trips")))
    inst = Instance(
        name=str(data.get("name", "geo")),
        nodes=nodes,
        requests=tuple(requests),
        vehicle_types=tuple(types),
        profiles=profiles,
        dimensions=dims,
        source="geo input",
        time_cost=str(data.get("time_cost", "operating")),
    )
    for vid, count, reload in trips:
        before = inst.n_nodes
        inst = add_reload_stops(inst, vid, count, reload)
        depot = next(vt for vt in inst.vehicle_types if vt.id == vid).start_depot
        home = replace(places[depot], role="reload")
        places += [home] * (inst.n_nodes - before)
    return GeoInstance(inst, tuple(places), str(data.get("currency", "")))


def load(
    path: str,
    *,
    osrm: str | None = None,
    osrm_profile: str = "driving",
    valhalla: str | None = None,
) -> GeoInstance:
    """Read a geo file; road matrices from Valhalla or OSRM if given, else offline."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    source = roads(osrm=osrm, osrm_profile=osrm_profile, valhalla=valhalla)
    return build(data, source=source)


def roads(
    *, osrm: str | None = None, osrm_profile: str = "driving", valhalla: str | None = None
) -> MatrixSource:
    """The matrix source for these addresses of a router, or the offline one."""
    if valhalla is not None and osrm is not None:
        raise ValueError("GEO_ONE_ROUTER")
    if valhalla is not None:
        return valhalla_source(valhalla)
    return haversine_matrices if osrm is None else osrm_source(osrm, osrm_profile=osrm_profile)
