"""HTTP JSON service: plan a day, verify any plan, answer health probes.

The engine runs as a small service next to others (a container on
Kubernetes, behind a gateway). It is built on the standard library only
(``http.server``), so the image needs nothing beyond the package and its
Rust kernel.

* ``GET /healthz`` answers ``{"status": "ok", "version": ..., "native": ...}``
  for liveness and readiness probes. Every request runs in its own thread,
  so a probe is answered while a day is being planned.
* ``POST /v1/solve`` takes a day and returns a verified plan, solved with
  ``alns``, ``exact`` or ``auto`` as ``mobiroute vrp-solve`` solves it.
  ``auto`` takes the decision of :mod:`mobiroute.vrp.method` and returns it
  with its reason. At most ``max_solves`` solves run at once; one more is
  answered 503 ``BUSY`` with ``Retry-After``, so a gateway can send it to
  another replica instead of letting every solve slow down.
* ``POST /v1/verify`` checks a plan from this engine or any other system
  and answers what ``vrp-verify --out-dir`` writes to ``verdict.json``.

A day is a ``mobiroute.vrp.geo.v1`` document or the engine's own JSON
(``mobiroute.vrp.v1``). Geo documents get the offline great-circle matrices:
the service makes no outbound calls, so no request can make it fetch a URL
(the OSRM and Valhalla options of the CLI are not offered here).

A refusal is JSON ``{"error": "<CODE>"}``: the library's own code when the
model refuses the input (``PLAN_UNKNOWN_ORDER:X``), else a code of the
service (``BAD_JSON``, ``TOO_LARGE``, ...). A bug answers ``INTERNAL``; its
traceback goes to stderr, never into the answer. Each request writes one
line to stderr (method, path, status, milliseconds). Bodies are never
logged: they carry the client's addresses.

The endpoint logic is plain functions (:func:`solve_request`,
:func:`verify_request`), so another transport, a queue consumer for
example, can serve the same JSON. The server binds to 127.0.0.1 unless told
otherwise and has no authentication: in a cluster that is the job of the
gateway in front of it.
"""

from __future__ import annotations

import contextlib
import json
import math
import signal
import socket
import socketserver
import sys
import threading
import time
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import FrameType
from typing import Any
from urllib.parse import urlsplit

from mobiroute import __version__
from mobiroute.validation.privacy import log_safe
from mobiroute.vrp import geo, native
from mobiroute.vrp.alns import AlnsConfig, Backend, solve
from mobiroute.vrp.exact import solve_exact_mode
from mobiroute.vrp.io import instance_from_dict
from mobiroute.vrp.kpi import plan_kpi
from mobiroute.vrp.method import choose_for, explain
from mobiroute.vrp.model import Instance, has_code
from mobiroute.vrp.schedule import describe
from mobiroute.vrp.solution import Solution
from mobiroute.vrp.verify import Verdict, verify

#: Most orders in one day. Larger days are refused before anything is built.
MAX_ORDERS = 5000
#: Most cells of a day's travel matrices: places squared times road profiles.
#: A geo document computes every cell before the solver starts, outside the
#: time limit, so this bounds memory and time where the order count cannot
#: (fifty thousand depots fit in a small body). A day of 5000 pickup and
#: delivery orders with 100 depots on two profiles fits.
MAX_MATRIX_CELLS = 2 * (2 * MAX_ORDERS + 100) ** 2
#: Most ALNS iterations a request may ask for.
MAX_ITERATIONS = 200_000
#: Most arcs of the exact model: one circuit per vehicle over the stops it
#: may serve. CP-SAT took about 4 KB of memory per arc on generated cargo
#: days, so this keeps one request under a gigabyte.
EXACT_MAX_ARCS = 200_000
#: The defaults of ``vrp-solve``: the seed, the ALNS iterations of a run
#: without a time limit, the budget of ``exact`` and the iterations of each
#: ALNS search it starts from.
DEFAULT_SEED = 7
ALNS_ITERATIONS = 5000
EXACT_TIME_LIMIT = 60.0
EXACT_START_ITERATIONS = 2000
#: Seconds a connection may stay silent (no bytes in or out) before it is
#: dropped, so idle clients cannot hold threads.
IDLE_TIMEOUT = 30.0
#: Longest error code sent back; a code can quote the input.
CODE_LENGTH = 500
#: Solves that run at once by default. A solve keeps a core busy for its
#: whole time limit, so set it to the CPU limit of the container.
MAX_SOLVES = 4
#: Seconds a client told ``BUSY`` is asked to wait before trying again.
RETRY_AFTER = 1
#: After its answer the server reads for up to this many seconds and bytes
#: before it closes the connection (a lingering close, RFC 9112, section
#: 9.6): a client still sending a body the answer refused, chunked or over
#: the size limit, then reads the answer instead of a reset.
LINGER_SECONDS = 2.0
LINGER_BYTES = 1 << 20

SOLVE_FIELDS = frozenset({"instance", "solver", "time_limit", "iterations", "seed"})
VERIFY_FIELDS = frozenset({"instance", "plan", "lang"})
ROUTES: Mapping[str, tuple[str, ...]] = {
    "/healthz": ("GET", "HEAD"),
    "/v1/solve": ("POST",),
    "/v1/verify": ("POST",),
}


class RequestError(Exception):
    """A refused request: the HTTP status and the code the client gets."""

    def __init__(self, status: HTTPStatus, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def _bad(name: str) -> RequestError:
    return RequestError(HTTPStatus.BAD_REQUEST, f"BAD_PARAMETER:{name}")


def _too_large(code: str = "TOO_LARGE") -> RequestError:
    return RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, code)


# -- shared with the CLI ----------------------------------------------------------


def _plural_ru(n: int, one: str, few: str, many: str) -> str:
    """The Russian noun form after a count: 1 нарушение, 2 нарушения, 5 нарушений."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def verdict_summary(verdict: Verdict, lang: str = "en") -> str:
    """The verdict in one line, as ``vrp-solve`` and ``vrp-verify`` print it.

    English is :meth:`Verdict.summary`; Russian writes decimals with a comma.
    """
    if lang != "ru":
        return verdict.summary()
    if verdict.feasible and verdict.complete:
        state = "план выполним"
    elif verdict.feasible:
        state = "план выполним, но взяты не все обязательные заказы"
    else:
        n = len(verdict.violations)
        state = f"план невыполним ({n} {_plural_ru(n, 'нарушение', 'нарушения', 'нарушений')})"
    total = len(verdict.served) + len(verdict.unassigned)
    distance = f"{verdict.cost.distance:.2f}".replace(".", ",")
    cost = f"{verdict.cost.total:.2f}".replace(".", ",")
    return (
        f"{state}; обслужено {len(verdict.served)} из {total}; "
        f"машин {verdict.cost.vehicles}; расстояние {distance}; стоимость {cost}"
    )


def verdict_report(
    inst: Instance, plan: Solution, *, lang: str = "ru", clock: bool = True
) -> dict[str, Any]:
    """What ``vrp-verify --out-dir`` writes to ``verdict.json``, with the summary line.

    A route with no schedule carries its certificate: the route number
    (from 1), the vehicle type, the minutes it is short by, the conflicting
    constraints, and the same constraints in words from :func:`describe`.
    ``clock`` writes window bounds as ``HH:MM``, which is right for geo input,
    generated days and the engine's JSON (minutes from midnight) and wrong
    for the literature formats.
    """
    verdict = verify(inst, plan)
    certificates = []
    for r_idx, cert in verdict.certificates:
        route = plan.routes[r_idx]
        certificates.append(
            {
                "route": r_idx + 1,
                "vehicle_type": inst.vehicle_types[route.vehicle_type].id,
                "short_by": cert.short_by,
                "labels": list(cert.labels),
                "reasons": describe(
                    inst, cert.labels, lang=lang, vehicle_type=route.vehicle_type, clock=clock
                ),
            }
        )
    return {
        "instance": inst.name,
        "summary": verdict_summary(verdict, lang),
        "feasible": verdict.feasible,
        "complete": verdict.complete,
        "violations": list(verdict.violations),
        "certificates": certificates,
        "served": list(verdict.served),
        "unassigned": list(verdict.unassigned),
        "vehicles": verdict.cost.vehicles,
        "distance": round(verdict.cost.distance, 4),
        "cost": round(verdict.cost.total, 4),
    }


def report_lines(report: Mapping[str, Any], lang: str = "ru") -> list[str]:
    """The lines ``vrp-verify`` prints for a report from :func:`verdict_report`.

    The summary, then each certificate with its reasons indented, then the
    violations that are not about a schedule.
    """
    ru = lang == "ru"
    lines = [f"{report['instance']}: {report['summary']}"]
    for cert in report["certificates"]:
        short = f"{cert['short_by']:.1f}"
        route, kind = cert["route"], cert["vehicle_type"]
        if ru:
            short = short.replace(".", ",")
            head = f"маршрут {route} ({kind}): расписания нет, не хватает {short} мин"
        else:
            head = f"route {route} ({kind}): no schedule exists, {short} min short"
        lines += [head, *(f"  {reason}" for reason in cert["reasons"])]
    prefix = "нарушение: " if ru else "violation: "
    lines += [prefix + v for v in report["violations"] if not v.startswith("SCHEDULE:")]
    return lines


def solve_instance(
    inst: Instance,
    *,
    solver: str = "alns",
    time_limit: float | None = None,
    iterations: int | None = None,
    seed: int = DEFAULT_SEED,
    backend: Backend = "auto",
    lang: str = "en",
) -> tuple[Solution, Verdict, str]:
    """Plan a day as ``vrp-solve`` does; return the plan, its verdict and a label.

    ``alns`` runs ``iterations`` (5000 by default, no cap when only
    ``time_limit`` is given) within ``time_limit``. A time limit that is
    reached, or nearly reached, also cools the search faster, so the plan
    then depends on the machine's speed; well within it, the same input
    gives the same plan.

    ``exact`` is :func:`~mobiroute.vrp.exact.solve_exact_mode`, the mode
    ``vrp-solve --solver exact`` runs: CP-SAT starts from the best of four
    ALNS plans (``iterations`` each, 2000 by default), and a cold run follows
    when the warm one does not prove the optimum. Each run gets half of ``time_limit``
    (60 s by default) in the deterministic mode of CP-SAT, so it repeats on
    any machine; its wall-clock safety is the run's whole share times two,
    so a slow machine can take twice ``time_limit``. The cheapest verified
    plan is kept. The ALNS start stops at ``time_limit`` too, as a safety:
    on the small days ``exact`` is for, it takes a second or two.
    The label names the method in ``lang``.
    """
    ru = lang == "ru"
    if solver == "alns":
        if iterations is None:
            # A time budget alone means "use the budget": no iteration cap.
            iterations = ALNS_ITERATIONS if time_limit is None else 10**9
        config = AlnsConfig(
            iterations=iterations, time_limit=time_limit, seed=seed, backend=backend
        )
        res = solve(inst, config)
        if ru:
            its = _plural_ru(res.iterations, "итерация", "итерации", "итераций")
            label = f"ALNS, {res.iterations} {its}, {res.backend}"
        else:
            label = f"ALNS {res.iterations} it, {res.backend}"
        return res.solution, res.verdict, label
    if solver != "exact":
        raise ValueError(f"SOLVER_UNKNOWN:{solver}")
    # Rests, trips, traffic and a duty-time cost are refused before the ALNS
    # start, not after it.
    mode = solve_exact_mode(
        inst,
        time_limit=EXACT_TIME_LIMIT if time_limit is None else time_limit,
        iterations=EXACT_START_ITERATIONS if iterations is None else iterations,
        seed=seed,
        start_time_limit=time_limit,
    )
    return mode.solution, mode.verdict, mode.label(lang)


# -- limits -----------------------------------------------------------------------


def _whole(value: object) -> int:
    """A whole number from a document, else 0: the builder refuses it later."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(value, 0)


def instance_size(document: Mapping[str, Any]) -> tuple[int, int]:
    """Orders and matrix cells of a day, counted before it is built.

    Cells are places squared times road profiles (at least one profile).
    For a geo document the places are the depots, the pickup and delivery
    stops and the reload stops that a multi-trip vehicle type adds (at most
    one per order and type); for the engine's JSON they are its nodes.
    Parts of the wrong shape count as nothing: the builder refuses them with
    its own code afterwards.
    """

    def length(value: object) -> int:
        return len(value) if isinstance(value, list) else 0

    if document.get("format") == geo.FORMAT:
        orders = document.get("orders")
        n_orders = length(orders)
        places = length(document.get("depots"))
        for order in orders if isinstance(orders, list) else ():
            if isinstance(order, Mapping):
                places += sum(order.get(role) is not None for role in ("pickup", "delivery"))
        types = document.get("vehicle_types")
        for vt in types if isinstance(types, list) else ():
            trips = vt.get("trips") if isinstance(vt, Mapping) else None
            if isinstance(trips, Mapping) and _whole(trips.get("max")) > 1:
                extra = _whole(vt.get("count", 1)) * (_whole(trips.get("max")) - 1)
                places += min(extra, n_orders)
    else:
        n_orders = length(document.get("requests"))
        places = length(document.get("nodes"))
    profiles = document.get("profiles")
    n_profiles = len(profiles) if isinstance(profiles, Mapping) else 0
    return n_orders, places * places * max(1, n_profiles)


def exact_arcs(inst: Instance) -> int:
    """Arcs of the exact CP-SAT model of a day, as :func:`solve_exact` builds it.

    Every vehicle (at most as many per type as there are orders) gets one
    circuit over the depot and the stops it may serve: those of the orders
    whose skills and size it covers. A circuit over ``k`` stops has
    ``(k + 1) ** 2`` arcs, self-loops included.
    """
    total = 0
    for vt in inst.vehicle_types:
        units = min(vt.count, max(1, inst.n_requests))
        stops = sum(
            len(req.nodes)
            for req in inst.requests
            if req.skills <= vt.skills
            and all(q <= c + 1e-9 for q, c in zip(req.demand, vt.capacity, strict=True))
        )
        total += units * (stops + 1) ** 2
    return total


def _load_instance(document: object) -> Instance:
    """The day of a request: a geo document (offline matrices) or the engine's JSON."""
    if not isinstance(document, Mapping):
        raise _bad("instance")
    orders, cells = instance_size(document)
    if orders > MAX_ORDERS or cells > MAX_MATRIX_CELLS:
        raise _too_large()
    if document.get("format") == geo.FORMAT:
        # Whatever the profiles say (an OSRM time factor, Valhalla costing),
        # the matrices are great-circle ones computed here.
        return geo.build(document, source=geo.haversine_matrices).instance
    return instance_from_dict(document)


def _read_plan(plan: object, inst: Instance) -> Solution:
    """A plan in the shape of ``solution.json``, read as ``vrp-verify`` reads a file.

    A plan listing more stops than the day has places must repeat stops. It
    is refused rather than timed: the verifier's timing of a route grows
    with the square of its length.
    """
    solution = Solution.from_json(json.dumps(plan), inst)
    if sum(len(route.nodes) for route in solution.routes) > inst.n_nodes:
        raise _too_large()
    return solution


def _check_body(body: Mapping[str, Any], allowed: frozenset[str]) -> None:
    """Refuse unknown fields (a misspelt ``time_limt`` must not fall back to a default)."""
    extra = sorted(str(key) for key in body if key not in allowed)
    if extra:
        raise RequestError(HTTPStatus.BAD_REQUEST, f"UNKNOWN_FIELD:{extra[0]}")
    if body.get("instance") is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "MISSING_FIELD:instance")


@dataclass(frozen=True, slots=True)
class _Parameters:
    solver: str
    time_limit: float
    iterations: int
    seed: int
    clipped: tuple[str, ...]


def _parameters(body: Mapping[str, Any], max_time_limit: float) -> _Parameters:
    """Solver, time limit, iterations and seed of a solve request, caps applied.

    The defaults are those of ``vrp-solve`` with one difference: a request
    always has a time limit (``max_time_limit`` when it names none), so no
    request runs unbounded. Small days finish their iterations far inside
    it and get the plan ``vrp-solve`` prints. ``null`` means "not given".
    For ``auto`` the time limit is the budget the exact mode would get; the
    request is read again once the day has picked its method.
    """
    solver = body.get("solver")
    solver = "alns" if solver is None else solver
    if solver not in ("alns", "exact", "auto"):
        raise _bad("solver")
    clipped: list[str] = []
    asked = body.get("time_limit")
    if asked is None:
        exact_budget = solver in ("exact", "auto")
        time_limit = min(EXACT_TIME_LIMIT if exact_budget else max_time_limit, max_time_limit)
    else:
        # A JSON integer can exceed any float, so compare before converting.
        if isinstance(asked, bool) or not isinstance(asked, int | float) or not asked > 0:
            raise _bad("time_limit")
        if isinstance(asked, float) and not math.isfinite(asked):
            raise _bad("time_limit")
        if asked > max_time_limit:
            time_limit = max_time_limit
            clipped.append("time_limit")
        else:
            time_limit = float(asked)
    count = body.get("iterations")
    if count is None:
        if solver == "exact":
            iterations = EXACT_START_ITERATIONS
        else:
            iterations = ALNS_ITERATIONS if asked is None else MAX_ITERATIONS
    elif isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise _bad("iterations")
    elif count > MAX_ITERATIONS:
        iterations = MAX_ITERATIONS
        clipped.append("iterations")
    else:
        iterations = count
    seed = body.get("seed")
    seed = DEFAULT_SEED if seed is None else seed
    # The Rust kernel takes the seed as an unsigned 64-bit integer.
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**64:
        raise _bad("seed")
    return _Parameters(solver, time_limit, iterations, seed, tuple(clipped))


# -- endpoints --------------------------------------------------------------------


def health() -> dict[str, Any]:
    """The answer of ``GET /healthz``: the package version and whether the Rust kernel loads."""
    return {"status": "ok", "version": __version__, "native": native.available()}


def solve_request(body: Mapping[str, Any], *, max_time_limit: float = 60.0) -> dict[str, Any]:
    """The answer of ``POST /v1/solve`` to a parsed body.

    Raises :class:`RequestError`, or ``ValueError`` with the library's code
    when the model refuses the day. ``seconds`` is the solver's time; reading
    the day and building its matrices come on top.
    """
    _check_body(body, SOLVE_FIELDS)
    params = _parameters(body, max_time_limit)
    inst = _load_instance(body["instance"])
    asked = params.solver
    choice = None
    if asked == "auto":
        # The decision of ``vrp-solve --solver auto``; the defaults of the
        # method it picks then apply, as if the request had named it.
        choice = choose_for(inst, params.time_limit)
        params = _parameters({**body, "solver": choice.method}, max_time_limit)
    if params.solver == "exact" and exact_arcs(inst) > EXACT_MAX_ARCS:
        raise _too_large("TOO_LARGE:exact")
    started = time.perf_counter()
    solution, verdict, method = solve_instance(
        inst,
        solver=params.solver,
        time_limit=params.time_limit,
        iterations=params.iterations,
        seed=params.seed,
    )
    seconds = time.perf_counter() - started
    kpi = None
    if verdict.feasible and verdict.routes:
        # Indicators come from the route sheets' schedule: only a legal plan has one.
        kpi = plan_kpi(inst, solution, verdict).as_dict()
    return {
        "solution": json.loads(solution.to_json(inst)),
        "verdict": {
            "feasible": verdict.feasible,
            "complete": verdict.complete,
            "served": list(verdict.served),
            "unassigned": list(verdict.unassigned),
            "violations": list(verdict.violations),
            "cost": {
                "total": round(verdict.cost.total, 4),
                "distance": round(verdict.cost.distance, 4),
                "vehicles": verdict.cost.vehicles,
            },
        },
        "kpi": kpi,
        "method": method,
        "choice": None if choice is None else {**choice.to_dict(), "why": explain(choice, "en")},
        "seconds": round(seconds, 3),
        "parameters": {
            "solver": asked,
            "time_limit": params.time_limit,
            "iterations": params.iterations,
            "seed": params.seed,
        },
        "clipped": list(params.clipped),
    }


def verify_request(body: Mapping[str, Any]) -> dict[str, Any]:
    """The answer of ``POST /v1/verify`` to a parsed body: :func:`verdict_report`.

    Raises :class:`RequestError`, or ``ValueError`` with the library's code
    when the day or the plan is refused (``PLAN_UNKNOWN_ORDER:X``).
    """
    _check_body(body, VERIFY_FIELDS)
    if body.get("plan") is None:
        raise RequestError(HTTPStatus.BAD_REQUEST, "MISSING_FIELD:plan")
    lang = body.get("lang")
    lang = "ru" if lang is None else lang
    if lang not in ("ru", "en"):
        raise _bad("lang")
    inst = _load_instance(body["instance"])
    return verdict_report(inst, _read_plan(body["plan"], inst), lang=lang)


# -- HTTP -------------------------------------------------------------------------


def _log(line: str) -> None:
    """One line to stderr, written at once so that threads do not interleave."""
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


def _printable(text: str, limit: int = 200) -> str:
    """Request text for a log line: visible ASCII only, so it cannot forge lines."""
    return "".join(ch if " " < ch <= "~" else "?" for ch in text[:limit])


def _path(target: str) -> str:
    """The path of a request target, without the query (it may carry data)."""
    try:
        return urlsplit(target).path
    except ValueError:  # a malformed absolute URL
        return ""


def _encode(answer: Mapping[str, Any]) -> bytes:
    # NaN and Infinity are not JSON; such a value would be a bug, not an answer.
    return json.dumps(answer, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _no_constant(name: str) -> None:
    raise ValueError(f"not JSON: {name}")


class _Server(ThreadingHTTPServer):
    """The server, with the limits its handlers read and a count of requests in progress.

    Request threads are daemon threads, so the process can always leave;
    :meth:`wait_idle` lets requests in progress finish first, so that a
    rolling update does not cut a solve short.
    """

    # A burst of clients waits in the accept queue instead of being refused.
    request_queue_size = 64

    def __init__(
        self, host: str, port: int, *, max_body: int, max_time_limit: float, max_solves: int
    ) -> None:
        self.host = host
        self.max_body = max_body
        self.max_time_limit = max_time_limit
        # Taken without waiting: a request over the limit is answered at once.
        self.solves = threading.BoundedSemaphore(max_solves)
        self._busy = 0
        self._idle = threading.Condition()
        super().__init__((host, port), _Handler)

    def server_bind(self) -> None:
        # HTTPServer looks up the host's domain name here, a DNS query whose
        # answer only CGI uses. The service makes no outbound calls.
        socketserver.TCPServer.server_bind(self)
        self.server_name = self.host
        self.server_port = int(self.server_address[1])

    def process_request(self, request: Any, client_address: Any) -> None:
        # Counted in the accepting thread: a request accepted just before a
        # shutdown is waited for even if its thread has not started yet.
        with self._idle:
            self._busy += 1
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._done()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._done()

    def _done(self) -> None:
        with self._idle:
            self._busy -= 1
            self._idle.notify_all()

    def wait_idle(self) -> None:
        """Return once no request is in progress; Ctrl-C interrupts the wait."""
        with self._idle:
            while self._busy > 0:
                self._idle.wait()

    def shutdown_request(self, request: Any) -> None:
        # The answer is out: stop writing, then read and drop what the client
        # still sends before closing. Closing with unread bytes would send a
        # reset, and the client would lose the answer it had not read yet.
        with contextlib.suppress(OSError):
            request.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + LINGER_SECONDS
            left = LINGER_BYTES
            while left > 0 and (wait := deadline - time.monotonic()) > 0:
                request.settimeout(wait)
                chunk = request.recv(min(left, 65536))
                if not chunk:
                    break
                left -= len(chunk)
        self.close_request(request)

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Reached when a connection fails before a request is read: a load
        # balancer's TCP check that resets the connection is not a bug, so
        # it gets one line instead of the default traceback.
        exc = sys.exception()
        if isinstance(exc, OSError):
            _log(f"connection dropped ({type(exc).__name__})")
        else:
            _log(log_safe(traceback.format_exc().rstrip()))


class _Handler(BaseHTTPRequestHandler):
    server_version = f"mobiroute/{__version__}"
    sys_version = ""
    # StreamRequestHandler puts this on the socket: a read or a write that
    # waits longer raises TimeoutError.
    timeout = IDLE_TIMEOUT

    _started = 0.0

    def setup(self) -> None:
        super().setup()
        self._started = time.perf_counter()

    def version_string(self) -> str:
        return self.server_version

    def do_GET(self) -> None:
        status, body, headers = self._answer()
        self._finish(status, body, headers)

    do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_GET

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        # Protocol errors that http.server finds itself (a malformed request
        # line, an unknown method, a header line too long) answer in JSON too.
        status = HTTPStatus(code)
        self._finish(status, _encode({"error": status.name}))

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        # The default line carries the query string; _finish writes its own.
        pass

    def log_message(self, format: str, *args: Any) -> None:
        # Reached on timeouts, when http.server drops the connection.
        _log(_printable(format % args, CODE_LENGTH))

    def _answer(self) -> tuple[HTTPStatus, bytes, dict[str, str]]:
        path = _path(self.path)
        methods = ROUTES.get(path)
        try:
            if methods is None:
                raise RequestError(HTTPStatus.NOT_FOUND, "NOT_FOUND")
            if self.command not in methods:
                raise RequestError(HTTPStatus.METHOD_NOT_ALLOWED, "METHOD_NOT_ALLOWED")
            if path == "/healthz":
                return HTTPStatus.OK, _encode(health()), {}
            server = self.server
            assert isinstance(server, _Server)
            # The body is read first even when the answer is BUSY: a client
            # still sending it would otherwise see a reset, not the answer.
            body = self._json_body(server.max_body)
            if path == "/v1/solve":
                if not server.solves.acquire(blocking=False):
                    raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "BUSY")
                try:
                    answer = solve_request(body, max_time_limit=server.max_time_limit)
                finally:
                    server.solves.release()
            else:
                answer = verify_request(body)
            return HTTPStatus.OK, _encode(answer), {}
        except RequestError as exc:
            headers = {}
            if exc.status == HTTPStatus.METHOD_NOT_ALLOWED and methods is not None:
                headers["Allow"] = ", ".join(methods)
            if exc.status == HTTPStatus.SERVICE_UNAVAILABLE:
                headers["Retry-After"] = str(RETRY_AFTER)
            return exc.status, _encode({"error": exc.code[:CODE_LENGTH]}), headers
        except ValueError as exc:
            # The library's refusals start with a code; any other ValueError
            # is a bug.
            if has_code(exc):
                return HTTPStatus.BAD_REQUEST, _encode({"error": str(exc)[:CODE_LENGTH]}), {}
            return self._internal()
        except Exception:
            return self._internal()

    def _internal(self) -> tuple[HTTPStatus, bytes, dict[str, str]]:
        _log(log_safe(traceback.format_exc().rstrip()))
        return HTTPStatus.INTERNAL_SERVER_ERROR, _encode({"error": "INTERNAL"}), {}

    def _json_body(self, max_body: int) -> dict[str, Any]:
        """The body as a JSON object; its length is checked before a byte is read."""
        if self.headers.get("Transfer-Encoding") is not None:
            # A chunked body has no length to check in advance.
            raise RequestError(HTTPStatus.LENGTH_REQUIRED, "LENGTH_REQUIRED")
        values = {str(v).strip() for v in self.headers.get_all("Content-Length") or ()}
        if not values:
            raise RequestError(HTTPStatus.LENGTH_REQUIRED, "LENGTH_REQUIRED")
        text = values.pop()
        if values or not (text.isascii() and text.isdigit()):
            # Two different lengths, or no number: the body's end is unknown.
            raise RequestError(HTTPStatus.BAD_REQUEST, HTTPStatus.BAD_REQUEST.name)
        # int() refuses strings of more than 4300 digits; any such length is too large.
        length = int(text) if len(text) <= 18 else max_body + 1
        if length > max_body:
            raise _too_large()
        try:
            raw = self.rfile.read(length)
        except TimeoutError:
            raise RequestError(HTTPStatus.REQUEST_TIMEOUT, "TIMEOUT") from None
        except OSError:  # the client went away mid-body
            raw = b""
        if len(raw) < length:
            raise RequestError(HTTPStatus.BAD_REQUEST, "BAD_JSON")
        try:
            data = json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
        except (ValueError, RecursionError):  # bad UTF-8 is a ValueError too
            raise RequestError(HTTPStatus.BAD_REQUEST, "BAD_JSON") from None
        if not isinstance(data, dict):
            raise RequestError(HTTPStatus.BAD_REQUEST, "BAD_JSON")
        return data

    def _finish(
        self, status: HTTPStatus, body: bytes, headers: Mapping[str, str] | None = None
    ) -> None:
        """Send the answer, then write the request's log line."""
        note = ""
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            # Answers carry the client's place names; nothing on the way should keep them.
            self.send_header("Cache-Control", "no-store")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except OSError:
            note = " (client gone)"
        method = _printable(self.command or "-", 20)
        # The path alone is redacted: the pattern for phone numbers would
        # also take a status followed by a five-digit time.
        path = log_safe(_printable(_path(getattr(self, "path", "")))) or "-"
        elapsed = (time.perf_counter() - self._started) * 1000.0
        _log(f"{method} {path} {int(status)} {elapsed:.1f} ms{note}")


def _new_server(
    host: str, port: int, max_body: int, max_time_limit: float, max_solves: int
) -> _Server:
    if isinstance(max_body, bool) or not isinstance(max_body, int) or max_body < 1:
        raise ValueError("SERVICE_MAX_BODY_INVALID")
    if not (math.isfinite(max_time_limit) and max_time_limit > 0):
        raise ValueError("SERVICE_MAX_TIME_LIMIT_INVALID")
    if isinstance(max_solves, bool) or not isinstance(max_solves, int) or max_solves < 1:
        raise ValueError("SERVICE_MAX_SOLVES_INVALID")
    return _Server(
        host,
        port,
        max_body=max_body,
        max_time_limit=float(max_time_limit),
        max_solves=max_solves,
    )


def make_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    *,
    max_body: int = 4_000_000,
    max_time_limit: float = 60.0,
    max_solves: int = MAX_SOLVES,
) -> ThreadingHTTPServer:
    """A bound server, not yet serving: call ``serve_forever`` on it.

    Port 0 takes a free port (``server_address`` tells which). ``max_body``
    is the largest request body in bytes, ``max_time_limit`` the most
    seconds a solve may ask for, ``max_solves`` the solves that run at once.
    """
    return _new_server(host, port, max_body, max_time_limit, max_solves)


def _stop(signum: int, frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def serve(
    host: str = "127.0.0.1",
    port: int = 8080,
    *,
    max_body: int = 4_000_000,
    max_time_limit: float = 60.0,
    max_solves: int = MAX_SOLVES,
) -> None:
    """Serve until Ctrl-C or SIGTERM.

    SIGTERM is what Docker and Kubernetes send to stop a container, so it
    stops the server the way Ctrl-C does: the port closes, then the requests
    in progress finish. A second Ctrl-C leaves without waiting.
    """
    server = _new_server(host, port, max_body, max_time_limit, max_solves)
    # Connections are accepted in a thread of their own. A signal raises in
    # the main thread, so it interrupts only the wait below, never a
    # connection that is half accepted.
    accept = threading.Thread(target=server.serve_forever, name="accept", daemon=True)
    # Only the main thread receives signals and may set their handlers.
    on_main = threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGTERM, _stop) if on_main else None
    try:
        accept.start()
        with contextlib.suppress(KeyboardInterrupt):
            _log(
                f"mobiroute {__version__} serving on http://{host}:{server.server_port} "
                f"(max body {max_body} bytes, max time limit {max_time_limit:g} s, "
                f"{max_solves} solves at once, "
                f"native kernel {'on' if native.available() else 'off'})"
            )
            while accept.is_alive():
                accept.join(1.0)  # a timed wait lets the signal handlers run
        _log("stopping: requests in progress finish first")
        with contextlib.suppress(KeyboardInterrupt):  # the second Ctrl-C
            server.shutdown()
            server.server_close()
            server.wait_idle()
    finally:
        server.server_close()
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


__all__ = [
    "EXACT_MAX_ARCS",
    "MAX_ITERATIONS",
    "MAX_MATRIX_CELLS",
    "MAX_ORDERS",
    "MAX_SOLVES",
    "RequestError",
    "exact_arcs",
    "health",
    "instance_size",
    "make_server",
    "report_lines",
    "serve",
    "solve_instance",
    "solve_request",
    "verdict_report",
    "verdict_summary",
    "verify_request",
]
