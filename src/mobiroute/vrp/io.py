"""Readers for the public benchmark formats and a JSON format for cargo days.

Every reader is strict: a malformed file fails with a code instead of being
guessed at. Benchmarks with a hierarchical objective (fewest vehicles, then
distance) get a ``vehicle_penalty`` far above any route cost, so one scalar
objective ranks plans the way the published tables do.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from mobiroute.vrp.model import (
    INF,
    BreakRule,
    Instance,
    Node,
    Profile,
    Request,
    SpeedProfile,
    VehicleType,
    euclidean_matrix,
    has_code,
    items_of,
    refuse_unknown,
    require_count,
    require_flag,
    require_names,
    require_number,
    require_whole,
    single_profile,
)

#: Vehicle penalty for hierarchical benchmarks; route costs there stay below 1e4.
HIERARCHICAL_PENALTY = 1e5


def _numbers(line: str) -> list[float]:
    return [float(tok) for tok in line.split()]


def _whole_number(value: float | str, code: str) -> int:
    """A count or an id in a text format: ``2.7`` is an error, not 2."""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(code) from exc
    if not number.is_integer() or number < 0:
        raise ValueError(code)
    return int(number)


def parse_solomon(text: str, *, name: str | None = None) -> Instance:
    """Solomon (1987) VRPTW: every customer is a delivery from the depot."""
    lines = [ln.strip() for ln in text.splitlines()]
    nonempty = [ln for ln in lines if ln]
    if not nonempty:
        raise ValueError("SOLOMON_EMPTY")
    title = name or nonempty[0]
    try:
        k_idx = next(i for i, ln in enumerate(nonempty) if ln.upper().startswith("NUMBER"))
        fleet = _numbers(nonempty[k_idx + 1])
        c_idx = next(i for i, ln in enumerate(nonempty) if ln.upper().startswith("CUST"))
    except (StopIteration, IndexError, ValueError) as exc:
        raise ValueError("SOLOMON_HEADER") from exc
    if len(fleet) != 2:
        raise ValueError("SOLOMON_FLEET_LINE")
    rows = [_numbers(ln) for ln in nonempty[c_idx + 1 :] if ln[0].isdigit()]
    if not rows or any(len(row) != 7 for row in rows):
        raise ValueError("SOLOMON_CUSTOMER_LINE_MUST_HAVE_7_FIELDS")
    nodes: list[Node] = []
    points: list[tuple[float, float]] = []
    for k, (cid, x, y, _dem, ready, due, service) in enumerate(rows):
        if int(cid) != k:
            raise ValueError("SOLOMON_IDS_MUST_BE_SEQUENTIAL")
        nodes.append(Node(k, ready, due, service, x, y, name=str(k) if k else "depot"))
        points.append((x, y))
    requests = tuple(
        Request(str(k), None, k, (rows[k][3],)) for k in range(1, len(rows)) if rows[k][3] >= 0
    )
    if len(requests) != len(rows) - 1:
        raise ValueError("SOLOMON_NEGATIVE_DEMAND")
    matrix = euclidean_matrix(points)
    vtype = VehicleType(
        id="vehicle",
        capacity=(fleet[1],),
        count=_whole_number(fleet[0], "SOLOMON_FLEET_INVALID"),
        shift_start=nodes[0].earliest,
        shift_end=nodes[0].latest,
    )
    return Instance(
        name=title,
        nodes=tuple(nodes),
        requests=requests,
        vehicle_types=(vtype,),
        profiles=single_profile(matrix),
        vehicle_penalty=HIERARCHICAL_PENALTY,
        source="solomon",
    )


def parse_lilim(text: str, *, name: str) -> Instance:
    """Li & Lim (2001) PDPTW: ``K Q S`` then ``id x y demand e l s pickup delivery``."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ValueError("LILIM_EMPTY")
    head = _numbers(lines[0])
    if len(head) != 3:
        raise ValueError("LILIM_HEADER_MUST_BE_K_Q_S")
    rows = [_numbers(ln) for ln in lines[1:]]
    if any(len(row) != 9 for row in rows):
        raise ValueError("LILIM_LINE_MUST_HAVE_9_FIELDS")
    nodes: list[Node] = []
    points: list[tuple[float, float]] = []
    for k, (tid, x, y, _dem, ready, due, service, _p, _d) in enumerate(rows):
        if int(tid) != k:
            raise ValueError("LILIM_IDS_MUST_BE_SEQUENTIAL")
        nodes.append(Node(k, ready, due, service, x, y, name=str(k) if k else "depot"))
        points.append((x, y))
    requests: list[Request] = []
    for k, row in enumerate(rows[1:], start=1):
        demand, partner_pick, partner_deliv = row[3], int(row[7]), int(row[8])
        if demand > 0:
            if partner_pick != 0 or not 0 < partner_deliv < len(rows):
                raise ValueError("LILIM_PAIR_INVALID")
            back = rows[partner_deliv]
            if int(back[7]) != k or back[3] != -demand:
                raise ValueError("LILIM_PAIR_INVALID")
            requests.append(Request(str(k), k, partner_deliv, (demand,)))
        elif demand == 0 or partner_pick == 0:
            raise ValueError("LILIM_PAIR_INVALID")
    vtype = VehicleType(
        id="vehicle",
        capacity=(head[1],),
        count=_whole_number(head[0], "LILIM_FLEET_INVALID"),
        shift_start=nodes[0].earliest,
        shift_end=nodes[0].latest,
    )
    return Instance(
        name=name,
        nodes=tuple(nodes),
        requests=tuple(requests),
        vehicle_types=(vtype,),
        profiles=single_profile(euclidean_matrix(points)),
        vehicle_penalty=HIERARCHICAL_PENALTY,
        source="li-lim",
    )


def parse_sartori_buriol(text: str) -> Instance:
    """Sartori & Buriol (2020) PDPTW on real road travel times (OSRM, minutes)."""
    lines = text.splitlines()
    header: dict[str, str] = {}
    idx = 0
    while idx < len(lines) and lines[idx].strip() != "NODES":
        key, _, value = lines[idx].partition(":")
        if key.strip():
            header[key.strip().upper()] = value.strip()
        idx += 1
    try:
        size = int(header["SIZE"])
        capacity = float(header["CAPACITY"])
        horizon = float(header["ROUTE-TIME"])
        name = header["NAME"]
    except (KeyError, ValueError) as exc:
        raise ValueError("SB_HEADER") from exc
    node_rows = [ln.split() for ln in lines[idx + 1 : idx + 1 + size]]
    if len(node_rows) != size or any(len(row) != 9 for row in node_rows):
        raise ValueError("SB_NODE_LINE_MUST_HAVE_9_FIELDS")
    edge_at = idx + 1 + size
    if edge_at >= len(lines) or lines[edge_at].strip() != "EDGES":
        raise ValueError("SB_EDGES_MISSING")
    matrix_rows = [lines[edge_at + 1 + k].split() for k in range(size)]
    if any(len(row) != size for row in matrix_rows):
        raise ValueError("SB_MATRIX_SHAPE")
    matrix = tuple(tuple(float(v) for v in row) for row in matrix_rows)
    nodes: list[Node] = []
    requests: list[Request] = []
    for k, row in enumerate(node_rows):
        nid, lat, lon, dem, etw, ltw, dur, pick, deliv = row
        if int(nid) != k:
            raise ValueError("SB_IDS_MUST_BE_SEQUENTIAL")
        nodes.append(
            Node(
                k,
                float(etw),
                float(ltw),
                float(dur),
                float(lon),
                float(lat),
                "depot" if k == 0 else str(k),
            )
        )
        if int(dem) > 0:
            if int(pick) != 0 or not 0 < int(deliv) < size:
                raise ValueError("SB_PAIR_INVALID")
            requests.append(Request(str(k), k, int(deliv), (float(dem),)))
    vtype = VehicleType(
        id="vehicle",
        capacity=(capacity,),
        count=len(requests),
        shift_start=0.0,
        shift_end=horizon,
    )
    return Instance(
        name=name,
        nodes=tuple(nodes),
        requests=tuple(requests),
        vehicle_types=(vtype,),
        profiles=single_profile(matrix),
        vehicle_penalty=HIERARCHICAL_PENALTY,
        source="sartori-buriol",
    )


def parse_cordeau_vrp(text: str, *, name: str) -> Instance:
    """Cordeau (2006) DARP as a rich VRP: pairs, ride limit ``L``, duration ``T``."""
    from mobiroute.benchmarks.cordeau_exact import parse_cordeau_instance

    darp = parse_cordeau_instance(text, instance_id=name)
    n = darp.n_requests
    end = darp.end_depot
    nodes = tuple(
        Node(
            k,
            float(nd.earliest),
            float(nd.latest),
            float(nd.service),
            nd.x,
            nd.y,
            "depot" if k in (0, end) else (f"+{k}" if k <= n else f"-{k - n}"),
        )
        for k, nd in enumerate(darp.nodes)
    )
    points = [(nd.x, nd.y) for nd in darp.nodes]
    requests = tuple(
        Request(str(i), i, i + n, (float(darp.nodes[i].load),), max_ride=float(darp.max_ride_time))
        for i in range(1, n + 1)
    )
    vtype = VehicleType(
        id="vehicle",
        capacity=(float(darp.capacity),),
        count=darp.n_vehicles,
        start_depot=0,
        end_depot=end,
        shift_start=nodes[0].earliest,
        shift_end=nodes[end].latest,
        max_duration=float(darp.max_route_duration),
    )
    return Instance(
        name=name,
        nodes=nodes,
        requests=requests,
        vehicle_types=(vtype,),
        profiles=single_profile(euclidean_matrix(points)),
        source="cordeau",
    )


#: Distance conventions of the VRPLIB literature: exact Euclidean, the DIMACS
#: VRPTW challenge (truncated to one decimal) and TSPLIB's nearest integer
#: (CVRPLIB, the X instances of Uchoa et al. 2017).
VRPLIB_ROUNDING = ("exact", "dimacs", "round")


def parse_vrplib(text: str, *, name: str | None = None, rounding: str = "exact") -> Instance:
    """CVRP or VRPTW in the VRPLIB format (CVRPLIB, PyVRP's Gehring-Homberger set).

    Sections: ``NODE_COORD_SECTION``, ``DEMAND_SECTION``, ``DEPOT_SECTION``
    and, for VRPTW, ``TIME_WINDOW_SECTION`` and a global ``SERVICE_TIME`` or a
    ``SERVICE_TIME_SECTION``. Travel times equal distances. The objective is
    distance, as in CVRPLIB and the DIMACS challenge, so there is no vehicle
    penalty; ``VEHICLES`` caps the fleet when given.
    """
    if rounding not in VRPLIB_ROUNDING:
        raise ValueError(f"VRPLIB_ROUNDING:{rounding}")
    head: dict[str, str] = {}
    sections: dict[str, list[list[float]]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line == "EOF":
            continue
        if line.endswith("SECTION"):
            current = line
            sections[current] = []
            continue
        if ":" in line and not (line[0].isdigit() or line[0] == "-"):
            key, _, value = line.partition(":")
            head[key.strip().upper()] = value.strip()
            current = None
            continue
        if current is None:
            raise ValueError(f"VRPLIB_LINE_OUTSIDE_SECTION:{line[:30]}")
        sections[current].append(_numbers(line))
    if head.get("EDGE_WEIGHT_TYPE", "EUC_2D") != "EUC_2D":
        raise ValueError("VRPLIB_ONLY_EUC_2D")

    def node_id(value: float) -> int:
        return _whole_number(value, "VRPLIB_NODE_ID_INVALID")

    try:
        coords = sections["NODE_COORD_SECTION"]
        demands = {node_id(row[0]): row[1] for row in sections["DEMAND_SECTION"]}
        depots = [node_id(row[0]) for row in sections["DEPOT_SECTION"] if row[0] > 0]
        capacity = float(head["CAPACITY"])
        default_service = float(head.get("SERVICE_TIME", 0.0))
    except (KeyError, IndexError) as exc:
        raise ValueError(f"VRPLIB_MISSING:{exc}") from exc
    except ValueError as exc:
        if str(exc).startswith("VRPLIB_"):
            raise
        raise ValueError("VRPLIB_NUMBER_INVALID") from exc
    size = _whole_number(head.get("DIMENSION", len(coords)), "VRPLIB_DIMENSION_INVALID")
    if not coords or depots != [node_id(coords[0][0])] or len(coords) != size:
        raise ValueError("VRPLIB_ONE_DEPOT_FIRST")
    try:
        windows = {
            node_id(row[0]): (row[1], row[2]) for row in sections.get("TIME_WINDOW_SECTION", [])
        }
        services = {node_id(row[0]): row[1] for row in sections.get("SERVICE_TIME_SECTION", [])}
    except IndexError as exc:
        raise ValueError("VRPLIB_ROW_INVALID") from exc
    missing = [node_id(row[0]) for row in coords[1:] if node_id(row[0]) not in demands]
    if missing:
        raise ValueError(f"VRPLIB_DEMAND_MISSING:{missing[0]}")
    nodes: list[Node] = []
    points: list[tuple[float, float]] = []
    for k, (nid, x, y) in enumerate(row[:3] for row in coords):
        lo, hi = windows.get(node_id(nid), (0.0, math.inf))
        service = 0.0 if k == 0 else services.get(node_id(nid), default_service)
        nodes.append(Node(k, lo, hi, service, x, y, name=str(k) if k else "depot"))
        points.append((x, y))
    exact = euclidean_matrix(points)
    if rounding == "dimacs":
        matrix = tuple(tuple(math.floor(d * 10.0) / 10.0 for d in row) for row in exact)
    elif rounding == "round":
        matrix = tuple(tuple(float(math.floor(d + 0.5)) for d in row) for row in exact)
    else:
        matrix = exact
    requests = tuple(
        Request(str(k), None, k, (demands[node_id(coords[k][0])],)) for k in range(1, len(coords))
    )
    fleet = _whole_number(head.get("VEHICLES", len(requests)), "VRPLIB_VEHICLES_INVALID")
    vtype = VehicleType(
        id="vehicle",
        capacity=(capacity,),
        count=fleet,
        shift_start=nodes[0].earliest,
        shift_end=nodes[0].latest,
    )
    return Instance(
        name=name or head.get("NAME", "vrplib"),
        nodes=tuple(nodes),
        requests=requests,
        vehicle_types=(vtype,),
        profiles=single_profile(matrix),
        vehicle_penalty=0.0,
        source=f"vrplib:{rounding}",
    )


def load_benchmark(path: str | Path) -> tuple[Instance, str]:
    """Read any vendored benchmark file; return the instance and its SHA-256."""
    path = Path(path)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8")
    family = path.parent.name.lower()
    stem = path.stem
    if family == "solomon":
        return parse_solomon(text, name=stem), digest
    if family == "lilim":
        return parse_lilim(text, name=stem), digest
    if family == "n100" or "sartori" in str(path).lower():
        return parse_sartori_buriol(text), digest
    if family == "cordeau":
        return parse_cordeau_vrp(text, name=stem), digest
    if path.suffix == ".vrp":
        rounding = {"gehring-homberger": "dimacs", "uchoa-x": "round"}.get(family, "exact")
        return parse_vrplib(text, name=stem, rounding=rounding), digest
    if path.suffix == ".json":
        return instance_from_json(text), digest
    raise ValueError(f"UNKNOWN_BENCHMARK_FAMILY:{family}")


def _finite(value: float) -> float | None:
    return None if value == INF else value


def instance_to_dict(inst: Instance) -> dict[str, Any]:
    """Self-contained JSON form (matrices included)."""
    return {
        "format": "mobiroute.vrp.v1",
        "name": inst.name,
        "source": inst.source,
        "dimensions": list(inst.dimensions),
        "vehicle_penalty": inst.vehicle_penalty,
        "time_cost": inst.time_cost,
        "nodes": [
            {
                "id": nd.id,
                "name": nd.name,
                "x": nd.x,
                "y": nd.y,
                "earliest": nd.earliest,
                "latest": _finite(nd.latest),
                "service": nd.service,
            }
            for nd in inst.nodes
        ],
        "requests": [
            {
                "id": r.id,
                "pickup": r.pickup,
                "delivery": r.delivery,
                "demand": list(r.demand),
                "skills": sorted(r.skills),
                "max_ride": r.max_ride,
                "penalty": r.penalty,
                "release": r.release,
            }
            for r in inst.requests
        ],
        "vehicle_types": [
            {
                "id": vt.id,
                "capacity": list(vt.capacity),
                "count": vt.count,
                "start_depot": vt.start_depot,
                "end_depot": vt.end_depot,
                "shift_start": vt.shift_start,
                "shift_end": _finite(vt.shift_end),
                "fixed_cost": vt.fixed_cost,
                "cost_per_distance": vt.cost_per_distance,
                "cost_per_time": vt.cost_per_time,
                "max_duration": vt.max_duration,
                "skills": sorted(vt.skills),
                "profile": vt.profile,
                "hired": vt.hired,
                "breaks": None
                if vt.breaks is None
                else {
                    "max_driving": vt.breaks.max_driving,
                    "duration": vt.breaks.duration,
                    "split": None if vt.breaks.split is None else list(vt.breaks.split),
                },
                **({"prior_driving": vt.prior_driving} if vt.prior_driving else {}),
                **({"break_taken": True} if vt.break_taken else {}),
                "reload_nodes": list(vt.reload_nodes),
                "max_trips": vt.max_trips,
            }
            for vt in inst.vehicle_types
        ],
        "profiles": {
            name: {
                "time": [list(r) for r in p.time],
                "distance": [list(r) for r in p.distance],
                "speed": None
                if p.speed is None
                else {"starts": list(p.speed.starts), "factors": list(p.speed.factors)},
            }
            for name, p in inst.profiles.items()
        },
    }


def _inf(value: object) -> float:
    """A bound written as ``null`` for "no limit", else a number."""
    return INF if value is None else require_number(value, "VRP_JSON_FIELD_INVALID:bound")


_FIELDS = {
    "document": frozenset(
        {
            "format",
            "name",
            "source",
            "dimensions",
            "vehicle_penalty",
            "time_cost",
            "nodes",
            "requests",
            "vehicle_types",
            "profiles",
        }
    ),
    "node": frozenset({"id", "name", "x", "y", "earliest", "latest", "service"}),
    "request": frozenset(
        {"id", "pickup", "delivery", "demand", "skills", "max_ride", "penalty", "release"}
    ),
    "vehicle_type": frozenset(
        {
            "id",
            "capacity",
            "count",
            "start_depot",
            "end_depot",
            "shift_start",
            "shift_end",
            "fixed_cost",
            "cost_per_distance",
            "cost_per_time",
            "max_duration",
            "skills",
            "profile",
            "hired",
            "breaks",
            "prior_driving",
            "break_taken",
            "reload_nodes",
            "max_trips",
        }
    ),
    "breaks": frozenset({"max_driving", "duration", "split"}),
    "profile": frozenset({"time", "distance", "speed"}),
    "speed": frozenset({"starts", "factors"}),
}


def _check_fields(data: Mapping[str, Any]) -> None:
    """``VRP_JSON_UNKNOWN_FIELD:<path>`` for a key the format does not define."""
    code = "VRP_JSON_UNKNOWN_FIELD"
    refuse_unknown(data, _FIELDS["document"], code, "")
    for list_name, kind in (("nodes", "node"), ("requests", "request")):
        for label, item in items_of(data.get(list_name)):
            refuse_unknown(item, _FIELDS[kind], code, f"{list_name}.{label}")
    for label, vt in items_of(data.get("vehicle_types")):
        refuse_unknown(vt, _FIELDS["vehicle_type"], code, f"vehicle_types.{label}")
        if isinstance(vt, Mapping):
            refuse_unknown(
                vt.get("breaks"), _FIELDS["breaks"], code, f"vehicle_types.{label}.breaks"
            )
    profiles = data.get("profiles")
    if isinstance(profiles, Mapping):
        for name, prof in profiles.items():
            refuse_unknown(prof, _FIELDS["profile"], code, f"profiles.{name}")
            if isinstance(prof, Mapping):
                refuse_unknown(prof.get("speed"), _FIELDS["speed"], code, f"profiles.{name}.speed")


def instance_from_dict(data: Mapping[str, Any]) -> Instance:
    """Instance from its ``mobiroute.vrp.v1`` JSON form.

    Every malformed document ends in a ``ValueError`` with a code, as in
    :func:`mobiroute.vrp.geo.build`: a missing field is
    ``VRP_JSON_FIELD_MISSING:<name>``, a field of the wrong shape or type
    ``VRP_JSON_FIELD_INVALID:<detail>``, a key the format does not define
    ``VRP_JSON_UNKNOWN_FIELD:<path>``; the model's own checks follow.
    """
    if not isinstance(data, Mapping) or data.get("format") != "mobiroute.vrp.v1":
        raise ValueError("VRP_JSON_FORMAT")
    try:
        _check_fields(data)
        return _instance_from_dict(data)
    except KeyError as exc:
        raise ValueError(f"VRP_JSON_FIELD_MISSING:{exc.args[0]}") from exc
    except (TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"VRP_JSON_FIELD_INVALID:{exc}") from exc
    except ValueError as exc:
        if has_code(exc):
            raise
        raise ValueError(f"VRP_JSON_FIELD_INVALID:{exc}") from exc


def _node_index(value: Any, field: str) -> int | None:
    """A node reference: ``None`` or a whole number (see :func:`require_whole`)."""
    if value is None:
        return None
    return require_whole(value, f"VRP_JSON_FIELD_INVALID:{field}")


def _whole_list(values: Any, code: str) -> tuple[int, ...]:
    if isinstance(values, str | bytes) or not isinstance(values, list | tuple):
        raise ValueError(code)
    return tuple(require_whole(v, code) for v in values)


def _optional_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"number {value!r}")
    return float(value)


def _num(value: Any, field: str) -> float:
    """A JSON number; ``true`` and ``"6"`` are refused (``float()`` takes both)."""
    return require_number(value, f"VRP_JSON_FIELD_INVALID:{field}")


def _pair(value: Any, field: str) -> tuple[float, float]:
    if isinstance(value, str | bytes) or not isinstance(value, list | tuple) or len(value) != 2:
        raise ValueError(f"VRP_JSON_FIELD_INVALID:{field}")
    return _num(value[0], field), _num(value[1], field)


def _instance_from_dict(data: Mapping[str, Any]) -> Instance:
    profiles = {
        name: Profile(
            name,
            tuple(tuple(_num(v, f"{name}.time") for v in row) for row in p["time"]),
            tuple(tuple(_num(v, f"{name}.distance") for v in row) for row in p["distance"]),
            None
            if p.get("speed") is None
            else SpeedProfile(
                tuple(_num(x, "speed.starts") for x in p["speed"]["starts"]),
                tuple(_num(x, "speed.factors") for x in p["speed"]["factors"]),
            ),
        )
        for name, p in data["profiles"].items()
    }
    return Instance(
        name=str(data["name"]),
        source=str(data.get("source", "")),
        dimensions=tuple(str(d) for d in data["dimensions"]),
        vehicle_penalty=_num(data.get("vehicle_penalty", 0.0), "vehicle_penalty"),
        time_cost=str(data.get("time_cost", "operating")),
        nodes=tuple(
            Node(
                require_whole(nd["id"], "VRP_JSON_FIELD_INVALID:nodes.id"),
                _num(nd["earliest"], "nodes.earliest"),
                _inf(nd["latest"]),
                _num(nd["service"], "nodes.service"),
                _num(nd.get("x", 0.0), "nodes.x"),
                _num(nd.get("y", 0.0), "nodes.y"),
                str(nd.get("name", "")),
            )
            for nd in data["nodes"]
        ),
        requests=tuple(
            Request(
                str(r["id"]),
                _node_index(r["pickup"], "pickup"),
                _node_index(r["delivery"], "delivery"),
                tuple(_num(q, "requests.demand") for q in r["demand"]),
                require_names(r.get("skills", []), "VRP_JSON_FIELD_INVALID:requests.skills"),
                _optional_number(r.get("max_ride")),
                _optional_number(r.get("penalty")),
                _num(r.get("release", 0.0), "requests.release"),
            )
            for r in data["requests"]
        ),
        vehicle_types=tuple(
            VehicleType(
                id=str(vt["id"]),
                capacity=tuple(_num(c, "vehicle_types.capacity") for c in vt["capacity"]),
                count=require_count(vt["count"], str(vt.get("id", "?"))),
                start_depot=require_whole(
                    vt["start_depot"], f"VRP_JSON_FIELD_INVALID:{vt.get('id', '?')}.start_depot"
                ),
                end_depot=require_whole(
                    vt["end_depot"], f"VRP_JSON_FIELD_INVALID:{vt.get('id', '?')}.end_depot"
                ),
                shift_start=_num(vt["shift_start"], "vehicle_types.shift_start"),
                shift_end=_inf(vt["shift_end"]),
                fixed_cost=_num(vt["fixed_cost"], "vehicle_types.fixed_cost"),
                cost_per_distance=_num(vt["cost_per_distance"], "vehicle_types.cost_per_distance"),
                cost_per_time=_num(vt["cost_per_time"], "vehicle_types.cost_per_time"),
                max_duration=_optional_number(vt.get("max_duration")),
                skills=require_names(
                    vt.get("skills", []), "VRP_JSON_FIELD_INVALID:vehicle_types.skills"
                ),
                profile=str(vt.get("profile", "default")),
                hired=require_flag(vt.get("hired", False), "VRP_JSON_FIELD_INVALID:hired"),
                breaks=None
                if vt.get("breaks") is None
                else BreakRule(
                    _num(vt["breaks"]["max_driving"], "breaks.max_driving"),
                    _num(vt["breaks"]["duration"], "breaks.duration"),
                    None
                    if vt["breaks"].get("split") is None
                    else _pair(vt["breaks"]["split"], "breaks.split"),
                ),
                prior_driving=_num(vt.get("prior_driving", 0.0), "prior_driving"),
                break_taken=require_flag(
                    vt.get("break_taken", False), "VRP_JSON_FIELD_INVALID:break_taken"
                ),
                reload_nodes=_whole_list(
                    vt.get("reload_nodes", []),
                    f"VRP_JSON_FIELD_INVALID:{vt.get('id', '?')}.reload_nodes",
                ),
                max_trips=require_whole(
                    vt.get("max_trips", 1), f"VRP_TRIPS_INVALID:{vt.get('id', '?')}", minimum=1
                ),
            )
            for vt in data["vehicle_types"]
        ),
        profiles=profiles,
    )


def instance_to_json(inst: Instance) -> str:
    return json.dumps(instance_to_dict(inst), separators=(",", ":"))


def instance_from_json(text: str) -> Instance:
    return instance_from_dict(json.loads(text))
