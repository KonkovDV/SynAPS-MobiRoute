"""Rich vehicle routing model.

One instance format covers the problem classes the engine is tested on:

* VRPTW (Solomon): every order is a delivery loaded at the depot;
* PDPTW (Li & Lim, Sartori & Buriol): paired pickup and delivery;
* DARP (Cordeau): PDPTW with a ride-time limit per request;
* cargo days: several vehicle types with a capacity vector (kg, m3, pallets),
  fixed and variable costs, own and hired units, skills (tail lift,
  refrigeration, ADR), shift windows and a maximum shift length, and separate
  travel profiles for vans and trucks.

Times are minutes from the planning origin and distances are in the unit of
the travel matrices. Nothing here depends on a solver: the model is plain
frozen data with validation, so a plan can be checked against it independently.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

INF = math.inf

Matrix = tuple[tuple[float, ...], ...]


@dataclass(frozen=True, slots=True)
class Node:
    """A place a vehicle visits: service-start window and service duration."""

    id: int
    earliest: float = 0.0
    latest: float = INF
    service: float = 0.0
    x: float = 0.0
    y: float = 0.0
    name: str = ""


@dataclass(frozen=True, slots=True)
class Request:
    """A transport order.

    A pickup-and-delivery pair sets both nodes. A VRPTW customer sets only
    ``delivery``: the goods are loaded at the start depot. A collection sets
    only ``pickup``: the goods stay on board until the end depot.
    """

    id: str
    pickup: int | None
    delivery: int | None
    demand: tuple[float, ...]
    skills: frozenset[str] = frozenset()
    #: Limit on time on board: end of pickup service to start of delivery service.
    max_ride: float | None = None
    #: Cost of leaving the order unserved. ``None`` means it must be served.
    penalty: float | None = None
    #: When the order becomes known (dynamic dispatch). Static solvers ignore it.
    release: float = 0.0

    @property
    def is_pair(self) -> bool:
        return self.pickup is not None and self.delivery is not None

    @property
    def nodes(self) -> tuple[int, ...]:
        return tuple(n for n in (self.pickup, self.delivery) if n is not None)


@dataclass(frozen=True, slots=True)
class BreakRule:
    """Driver rest rule: at most ``max_driving`` minutes of driving between rests.

    The 4.5 h / 45 min norm (EU Regulation 561/2006, art. 7; Russian
    Ministry of Transport Order No. 160 of 14.04.2026, points 8 and 11, sets
    the same limits) with a daily driving limit of ``2 * max_driving``: a
    route that drives more than ``max_driving`` minutes needs one rest of
    ``duration`` minutes, taken between two services so that neither side
    drives more than ``max_driving``. A rest is not work: it is not priced,
    and idle time in its gap can hold it.

    The model allows one rest per route. Legs of 200, 200 and 140 minutes
    with ``max_driving = 270`` are legal with two rests, but no single cut
    leaves both sides within 270, so the route gets a ``DRIVING``
    certificate (70 minutes over, at the best cut).

    ``split`` allows the break in two parts, the first of at least
    ``split[0]`` and the second of at least ``split[1]`` minutes, in this
    order (15 + 30 under the same article and points); the second part may
    not be the shorter one. The driving counter resets only after it.
    """

    max_driving: float = 270.0
    duration: float = 45.0
    split: tuple[float, float] | None = None


def require_whole(value: object, code: str, *, minimum: int = 0) -> int:
    """A whole number read from a file, or ``ValueError(code)``.

    ``True``, ``2.7`` and ``"6"`` are refused rather than converted: ``int()``
    would turn them into 1, 2 and 6 and change what the file says. ``2.0`` is
    refused too, so that every reader applies one rule: whole numbers are
    written without a fraction.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(code)
    return value


def refuse_unknown(raw: object, allowed: frozenset[str], code: str, where: str) -> None:
    """Refuse a key that a file format does not define.

    Optional rules are read with defaults, so a misspelt key (``rest`` for
    ``rests``) would load the file without the rule and say nothing. The
    first unknown key in sorted order becomes ``ValueError("<code>:<where>.<key>")``.
    A value that is not a mapping is left to the reader's own shape checks.
    """
    if isinstance(raw, Mapping):
        extra = sorted(str(key) for key in raw if key not in allowed)
        if extra:
            raise ValueError(f"{code}:{where}.{extra[0]}" if where else f"{code}:{extra[0]}")


def items_of(value: object) -> list[tuple[str, object]]:
    """``(label, item)`` pairs of a list read from a file, labelled by ``id`` where given."""
    if not isinstance(value, list | tuple):
        return []
    return [
        (str(item.get("id", k)) if isinstance(item, Mapping) else str(k), item)
        for k, item in enumerate(value)
    ]


def has_code(exc: Exception) -> bool:
    """Whether an error message starts with a code such as ``VRP_COUNT_INVALID``.

    ``float("abc")`` raises a ``ValueError`` too, with a message meant for a
    programmer; the readers give such errors a code of their own.
    """
    head = str(exc).split(":", 1)[0]
    return bool(head) and head.replace("_", "").isalnum() and head.isupper()


def require_number(value: object, code: str) -> float:
    """A number read from a file, or ``ValueError(code)``.

    ``True`` would become 1.0 and ``"6"`` 6.0 through ``float()``; both are
    refused, so that a file says what the plan uses. ``NaN`` and infinities
    pass here: the model's own checks decide where they are allowed.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(code)
    return float(value)


def require_flag(value: object, code: str) -> bool:
    """A JSON ``true`` or ``false``; ``"false"`` would be true through ``bool()``."""
    if not isinstance(value, bool):
        raise ValueError(code)
    return value


def require_names(value: object, code: str) -> frozenset[str]:
    """A list of strings; a bare string would split into letters (``"cold"``)."""
    if isinstance(value, str | bytes) or not isinstance(value, list | tuple):
        raise ValueError(code)
    if not all(isinstance(v, str) for v in value):
        raise ValueError(code)
    return frozenset(value)


def require_count(value: object, who: str) -> int:
    """A fleet size: a whole number. ``True`` and ``2.7`` are refused, not rounded."""
    return require_whole(value, f"VRP_COUNT_INVALID:{who}")


@dataclass(frozen=True, slots=True)
class VehicleType:
    """A class of identical vehicles.

    ``cost_per_time`` is charged on operating time (driving plus service),
    not on idle waiting, so an insertion changes it by a closed-form amount.
    ``max_duration`` caps the time from the start of service at the start
    depot (loading included) to arriving at the end depot (a shift length);
    the departure time is free within the shift, so the cap is checked
    against the shortest feasible duration.

    Multi-trip vehicles list ``reload_nodes``: stops at a depot where the
    vehicle unloads what it collected and loads the deliveries of its next
    trip (the node's service time is the reload time). A route may visit at
    most ``max_trips - 1`` of them; capacity holds per trip, while windows,
    the shift cap and the rest rule hold for the whole day.
    """

    id: str
    capacity: tuple[float, ...]
    count: int = 1
    start_depot: int = 0
    end_depot: int = 0
    shift_start: float = 0.0
    shift_end: float = INF
    fixed_cost: float = 0.0
    cost_per_distance: float = 1.0
    cost_per_time: float = 0.0
    max_duration: float | None = None
    skills: frozenset[str] = frozenset()
    profile: str = "default"
    hired: bool = False
    breaks: BreakRule | None = None
    #: Driving already done that still counts toward the current stint, and
    #: whether the route's one final break is already behind the driver.
    #: Both stay at zero on a route that leaves the depot. A live snapshot
    #: sets them, so the ordinary rest check of the open stops is Lemma 1c:
    #: the counter starts at this offset, and a break already taken is not
    #: inserted again.
    prior_driving: float = 0.0
    break_taken: bool = False
    reload_nodes: tuple[int, ...] = ()
    max_trips: int = 1


@dataclass(frozen=True, slots=True)
class SpeedProfile:
    """Speed by time of day (Ichoua, Gendreau & Potvin 2003).

    ``factors[k]`` is the speed, relative to free flow, from ``starts[k]``
    until the next start; the first factor also covers everything before
    ``starts[0]`` and the last one everything after. A trip that would take
    ``t`` minutes in free flow covers ``factor`` free-flow minutes per minute,
    so travel time depends on the departure time and never lets a later
    departure arrive earlier (FIFO).
    """

    starts: tuple[float, ...]
    factors: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Profile:
    """Travel time and distance matrices of one road profile (car, truck, ...).

    ``time`` holds free-flow minutes; with ``speed`` set, the minutes of a
    trip depend on when it starts (:mod:`mobiroute.vrp.traffic`).
    """

    name: str
    time: Matrix
    distance: Matrix
    speed: SpeedProfile | None = None


@dataclass(frozen=True)
class Instance:
    """A complete routing problem.

    ``vehicle_penalty`` is added to the search objective for every used
    vehicle on top of the type's fixed cost. Benchmarks with the hierarchical
    objective (fewest vehicles, then distance) set it far above any routing
    cost; cargo instances leave it at zero and price vehicles through
    ``fixed_cost``.
    """

    name: str
    nodes: tuple[Node, ...]
    requests: tuple[Request, ...]
    vehicle_types: tuple[VehicleType, ...]
    profiles: Mapping[str, Profile]
    dimensions: tuple[str, ...] = ("load",)
    vehicle_penalty: float = 0.0
    source: str = ""
    #: What ``cost_per_time`` pays for: ``"operating"`` (driving and service,
    #: the default) or ``"duty"`` (the whole shift from departure to return,
    #: waiting included: the shortest feasible duration of the route).
    time_cost: str = "operating"
    _owner: tuple[int, ...] = field(init=False, repr=False, compare=False)

    _reload_owner: tuple[int, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        owner, reload_owner = _validate(self)
        object.__setattr__(self, "_owner", owner)
        object.__setattr__(self, "_reload_owner", reload_owner)

    @property
    def n_nodes(self) -> int:
        return len(self.nodes)

    def reload_type_of(self, node: int) -> int:
        """Vehicle type that reloads at ``node``, or ``-1`` if it is no reload stop."""
        return self._reload_owner[node]

    @property
    def has_rest_rules(self) -> bool:
        return any(vt.breaks is not None for vt in self.vehicle_types)

    @property
    def has_reloads(self) -> bool:
        return any(vt.reload_nodes for vt in self.vehicle_types)

    @property
    def has_traffic(self) -> bool:
        return any(p.speed is not None for p in self.profiles.values())

    def require_core_model(self, who: str) -> None:
        """Reject rules a solver does not model (rests, multi-trip days)."""
        if self.has_rest_rules:
            raise ValueError(f"{who}_REST_RULES_UNSUPPORTED")
        if self.has_reloads:
            raise ValueError(f"{who}_MULTI_TRIP_UNSUPPORTED")
        if self.has_traffic:
            raise ValueError(f"{who}_TIME_DEPENDENT_TRAVEL_UNSUPPORTED")

    @property
    def n_requests(self) -> int:
        return len(self.requests)

    def request_of(self, node: int) -> int:
        """Index of the request served at ``node``, or ``-1`` for a depot."""
        return self._owner[node]

    def profile_of(self, vehicle_type: int) -> Profile:
        return self.profiles[self.vehicle_types[vehicle_type].profile]

    def total_units(self) -> int:
        return sum(vt.count for vt in self.vehicle_types)


def _check_matrix(name: str, matrix: Matrix, n: int) -> None:
    if len(matrix) != n or any(len(row) != n for row in matrix):
        raise ValueError(f"VRP_MATRIX_SHAPE:{name}")
    for row in matrix:
        for value in row:
            if not 0.0 <= value <= MAX_MINUTES:
                raise ValueError(f"VRP_MATRIX_VALUE:{name}")


#: Largest magnitude of a time in minutes (about 1,900 years). Bellman-Ford
#: adds arc weights; with values near the float limit (1e308) the sums
#: overflow to -inf, every comparison turns false and a negative cycle goes
#: unseen, so the verifier would pass an impossible plan.
MAX_MINUTES = 1e9


def _amount(value: float) -> bool:
    """A finite number that is not negative (``NaN`` fails every comparison)."""
    return 0.0 <= value < INF


def _minutes(value: float, *, no_limit: bool = False) -> bool:
    """A time within ``MAX_MINUTES``; ``+inf`` only where it means "no limit"."""
    return -MAX_MINUTES <= value <= MAX_MINUTES or (no_limit and value == INF)


def _duration(value: float) -> bool:
    """A length of time: not negative and within ``MAX_MINUTES``."""
    return 0.0 <= value <= MAX_MINUTES


def _validate(inst: Instance) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Check the instance and index its nodes.

    JSON readers accept ``NaN`` and ``Infinity``, and ``NaN`` passes any test
    written as ``value < 0``: such a value would make every comparison of
    the verifier false, so a plan could pass with a cost of ``nan``. Every
    number is therefore checked for what it may be: finite and not negative
    for amounts, finite for clock times, and ``+inf`` only where it means "no
    limit" (a window that never closes, a shift without an end).
    """
    n = len(inst.nodes)
    dims = len(inst.dimensions)
    if n == 0:
        raise ValueError("VRP_NO_NODES")
    if inst.time_cost not in ("operating", "duty"):
        raise ValueError(f"VRP_TIME_COST_INVALID:{inst.time_cost}")
    if dims == 0 or len(set(inst.dimensions)) != dims:
        raise ValueError("VRP_DIMENSIONS_INVALID")
    for k, node in enumerate(inst.nodes):
        if node.id != k:
            raise ValueError("VRP_NODE_IDS_MUST_BE_SEQUENTIAL")
        if (
            not _duration(node.service)
            or not _minutes(node.earliest)
            or not _minutes(node.latest, no_limit=True)
            or node.earliest > node.latest
        ):
            raise ValueError(f"VRP_NODE_WINDOW_INVALID:{k}")
        if not (math.isfinite(node.x) and math.isfinite(node.y)):
            raise ValueError(f"VRP_NODE_COORDINATES_INVALID:{k}")
    if not inst.profiles:
        raise ValueError("VRP_NO_PROFILES")
    for name, profile in inst.profiles.items():
        if profile.name != name:
            raise ValueError(f"VRP_PROFILE_NAME_MISMATCH:{name}")
        _check_matrix(f"{name}.time", profile.time, n)
        _check_matrix(f"{name}.distance", profile.distance, n)
        sp = profile.speed
        if sp is not None and (
            not sp.factors
            or len(sp.starts) != len(sp.factors)
            or any(not (f > 0 and math.isfinite(f)) for f in sp.factors)
            or any(not _minutes(x) for x in sp.starts)
            or any(not b > a for a, b in zip(sp.starts, sp.starts[1:], strict=False))
        ):
            raise ValueError(f"VRP_SPEED_PROFILE_INVALID:{name}")
    if not inst.vehicle_types:
        raise ValueError("VRP_NO_VEHICLE_TYPES")
    depots: set[int] = set()
    type_ids: set[str] = set()
    for vt in inst.vehicle_types:
        if vt.id in type_ids:
            raise ValueError(f"VRP_DUPLICATE_VEHICLE_TYPE:{vt.id}")
        type_ids.add(vt.id)
        if len(vt.capacity) != dims or not all(_amount(c) for c in vt.capacity):
            raise ValueError(f"VRP_CAPACITY_INVALID:{vt.id}")
        if isinstance(vt.count, bool) or not isinstance(vt.count, int) or vt.count < 0:
            raise ValueError(f"VRP_COUNT_INVALID:{vt.id}")
        if not (0 <= vt.start_depot < n and 0 <= vt.end_depot < n):
            raise ValueError(f"VRP_DEPOT_OUT_OF_RANGE:{vt.id}")
        if vt.profile not in inst.profiles:
            raise ValueError(f"VRP_UNKNOWN_PROFILE:{vt.id}:{vt.profile}")
        if (
            not _minutes(vt.shift_start)
            or not _minutes(vt.shift_end, no_limit=True)
            or vt.shift_start > vt.shift_end
        ):
            raise ValueError(f"VRP_SHIFT_INVALID:{vt.id}")
        if vt.max_duration is not None and not _duration(vt.max_duration):
            raise ValueError(f"VRP_MAX_DURATION_INVALID:{vt.id}")
        for value in (vt.fixed_cost, vt.cost_per_distance, vt.cost_per_time):
            if not _amount(value):
                raise ValueError(f"VRP_COST_INVALID:{vt.id}")
        if vt.breaks is not None and not (
            0.0 < vt.breaks.max_driving <= MAX_MINUTES and _duration(vt.breaks.duration)
        ):
            raise ValueError(f"VRP_BREAK_RULE_INVALID:{vt.id}")
        if not _duration(vt.prior_driving):
            raise ValueError(f"VRP_PRIOR_DRIVING_INVALID:{vt.id}")
        if (vt.prior_driving > 0.0 or vt.break_taken) and vt.breaks is None:
            raise ValueError(f"VRP_PRIOR_DRIVING_NEEDS_A_BREAK_RULE:{vt.id}")
        if vt.breaks is not None and vt.breaks.split is not None:
            first, second = vt.breaks.split
            # The part that resets the driving counter comes last and is the
            # longer one (15 then 30): (30, 15) would let 15 minutes reset it.
            if not (
                0.0 < first <= second <= MAX_MINUTES and first + second >= vt.breaks.duration - 1e-9
            ):
                raise ValueError(f"VRP_BREAK_SPLIT_INVALID:{vt.id}")
        if vt.max_trips < 1 or (vt.max_trips > 1) != bool(vt.reload_nodes):
            raise ValueError(f"VRP_TRIPS_INVALID:{vt.id}")
        depots.update((vt.start_depot, vt.end_depot))
    if not _amount(inst.vehicle_penalty):
        raise ValueError("VRP_VEHICLE_PENALTY_INVALID")
    if any(p.speed is not None for p in inst.profiles.values()) and (
        any(r.max_ride is not None for r in inst.requests)
        or any(vt.breaks is not None for vt in inst.vehicle_types)
    ):
        raise ValueError("VRP_TRAFFIC_WITH_RIDE_LIMITS_OR_RESTS_UNSUPPORTED")
    reload_owner = [-1] * n
    for t, vt in enumerate(inst.vehicle_types):
        for nid in vt.reload_nodes:
            if not 0 <= nid < n or nid in depots or reload_owner[nid] != -1:
                raise ValueError(f"VRP_RELOAD_NODE_INVALID:{vt.id}:{nid}")
            reload_owner[nid] = t
    owner = [-1] * n
    ids: set[str] = set()
    for r, req in enumerate(inst.requests):
        if req.id in ids:
            raise ValueError(f"VRP_DUPLICATE_REQUEST:{req.id}")
        ids.add(req.id)
        if not req.nodes:
            raise ValueError(f"VRP_REQUEST_WITHOUT_NODES:{req.id}")
        if len(req.demand) != dims or not all(_amount(q) for q in req.demand):
            raise ValueError(f"VRP_DEMAND_INVALID:{req.id}")
        if req.max_ride is not None and (not req.is_pair or not _duration(req.max_ride)):
            raise ValueError(f"VRP_MAX_RIDE_NEEDS_A_PAIR:{req.id}")
        if req.penalty is not None and not _amount(req.penalty):
            raise ValueError(f"VRP_PENALTY_INVALID:{req.id}")
        if not _minutes(req.release):
            raise ValueError(f"VRP_RELEASE_INVALID:{req.id}")
        for nid in req.nodes:
            if isinstance(nid, bool) or not isinstance(nid, int) or not 0 <= nid < n:
                raise ValueError(f"VRP_REQUEST_NODE_OUT_OF_RANGE:{req.id}")
            if nid in depots or reload_owner[nid] != -1:
                raise ValueError(f"VRP_REQUEST_AT_DEPOT:{req.id}")
            if owner[nid] != -1:
                raise ValueError(f"VRP_NODE_SHARED:{nid}")
            owner[nid] = r
        if req.pickup is not None and req.pickup == req.delivery:
            raise ValueError(f"VRP_PICKUP_EQUALS_DELIVERY:{req.id}")
    return tuple(owner), tuple(reload_owner)


def add_reload_stops(inst: Instance, type_id: str, max_trips: int, reload_time: float) -> Instance:
    """Copy of ``inst`` whose vehicle type ``type_id`` may run ``max_trips`` trips.

    Appends ``count * (max_trips - 1)`` reload stops, at most one per order:
    copies of the type's start depot (same place, same opening hours) whose
    service time is the reload time. Every profile matrix gains the depot's
    rows and columns. A plan never needs more reloads than orders (a trip
    without an order is not worth its reload), so the cap changes no plan,
    and a fleet of thousands with a high trip limit cannot make the matrices
    grow with the square of the fleet.
    """
    from dataclasses import replace

    t = next(k for k, vt in enumerate(inst.vehicle_types) if vt.id == type_id)
    vt = inst.vehicle_types[t]
    if max_trips < 2:
        raise ValueError("VRP_TRIPS_INVALID")
    depot = vt.start_depot
    n = inst.n_nodes
    extra = min(vt.count * (max_trips - 1), inst.n_requests)
    if extra == 0:
        # No unit or no order: a second trip has nothing to carry, and a type
        # with a trip limit but no reload stop would not be a valid model.
        return inst
    new_ids = tuple(range(n, n + extra))
    base = inst.nodes[depot]
    nodes = list(inst.nodes)
    for k, nid in enumerate(new_ids):
        nodes.append(
            Node(
                nid,
                max(base.earliest, vt.shift_start),
                min(base.latest, vt.shift_end),
                reload_time,
                base.x,
                base.y,
                f"reload {vt.id} #{k + 1}",
            )
        )
    src = [*range(n), *([depot] * extra)]

    def grow(matrix: Matrix) -> Matrix:
        return tuple(tuple(matrix[a][b] for b in src) for a in src)

    # ``replace`` keeps every other field of the profile: a rush-hour speed
    # profile must survive, or the day would be planned on free-flow times.
    profiles = {
        name: replace(p, time=grow(p.time), distance=grow(p.distance))
        for name, p in inst.profiles.items()
    }
    types = list(inst.vehicle_types)
    types[t] = replace(vt, reload_nodes=vt.reload_nodes + new_ids, max_trips=max_trips)
    return replace(inst, nodes=tuple(nodes), vehicle_types=tuple(types), profiles=profiles)


def euclidean_matrix(points: Sequence[tuple[float, float]]) -> Matrix:
    """Euclidean distances in double precision (the Solomon / Li & Lim convention)."""
    return tuple(tuple(math.hypot(ax - bx, ay - by) for bx, by in points) for ax, ay in points)


def scaled_matrix(matrix: Matrix, factor: float) -> Matrix:
    """A slower or faster copy of a matrix (truck profile from a car profile)."""
    return tuple(tuple(value * factor for value in row) for row in matrix)


def single_profile(time: Matrix, distance: Matrix | None = None) -> dict[str, Profile]:
    """The common case: one road profile named ``default``."""
    return {"default": Profile("default", time, time if distance is None else distance)}


def skills_ok(request: Request, vehicle: VehicleType) -> bool:
    return request.skills <= vehicle.skills


def as_frozenset(values: Iterable[str] | None) -> frozenset[str]:
    return frozenset(values or ())
