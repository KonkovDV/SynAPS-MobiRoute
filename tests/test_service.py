"""The HTTP service over a real socket: health, solve, verify and the refusals.

A server from ``make_server`` runs in a thread of the test process on a free
port, and requests go through ``urllib`` as any client's would. Answers are
compared with what the CLI writes for the same input, so the service and
``vrp-solve``/``vrp-verify`` cannot drift apart. The last tests start
``serve`` in a child process and stop it with Ctrl-C and SIGTERM.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from mobiroute import __version__, service
from mobiroute.cli import main
from mobiroute.vrp import geo, native
from mobiroute.vrp.exact import solve_exact
from mobiroute.vrp.generators import cargo_day
from mobiroute.vrp.io import instance_from_dict, instance_to_json
from mobiroute.vrp.model import Instance
from mobiroute.vrp.solution import Solution
from mobiroute.vrp.verify import verify

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
# Proxy settings of the machine must not send requests for 127.0.0.1 elsewhere.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class _Log:
    """The in-process server's log lines, kept here instead of written to stderr.

    A request's line is written after its answer, so it could otherwise land
    on the terminal between two tests. The child-process tests read the real
    stderr.
    """

    def __init__(self) -> None:
        self._lines: list[str] = []
        self._lock = threading.Lock()

    def write(self, text: str) -> None:
        with self._lock:
            self._lines += text.splitlines()

    def clear(self) -> None:
        with self._lock:
            self._lines.clear()

    def until(self, *patterns: str) -> list[str]:
        """The lines so far, once each pattern matches one of them (or after 10 s)."""
        deadline = time.monotonic() + 10
        while True:
            with self._lock:
                lines = list(self._lines)
            found = all(any(re.fullmatch(p, line) for line in lines) for p in patterns)
            if found or time.monotonic() > deadline:
                return lines
            time.sleep(0.01)


@pytest.fixture(scope="module")
def log() -> Iterator[_Log]:
    kept = _Log()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(service, "_log", kept.write)
        yield kept


@pytest.fixture(scope="module")
def url(log: _Log) -> Iterator[str]:
    server = service.make_server(port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=10)


def _call(
    url: str,
    body: object = None,
    *,
    method: str | None = None,
    data: bytes | Iterable[bytes] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, Message, Any]:
    """Status, headers and parsed answer (``None`` for no body), refusals included."""
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with OPENER.open(request, timeout=60) as response:
            status, head, raw = response.status, response.headers, response.read()
    except urllib.error.HTTPError as err:
        with err:
            status, head, raw = err.code, err.headers, err.read()
    return status, head, json.loads(raw) if raw else None


def _example(name: str) -> Any:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def _day(seed: int = 5, n_orders: int = 8) -> dict[str, Any]:
    """A generated cargo day in the engine's JSON."""
    return json.loads(instance_to_json(cargo_day(seed, n_orders=n_orders)))


def _geo_day() -> dict[str, Any]:
    """A drop, a pair and a collection around one depot; the profile names road services."""
    return {
        "format": geo.FORMAT,
        "name": "tiny",
        "dimensions": ["kg"],
        "depots": [{"id": "D", "lat": 55.75, "lon": 52.40, "open": "06:00", "close": "22:00"}],
        "orders": [
            {"id": "A", "demand": [400],
             "delivery": {"lat": 55.77, "lon": 52.43, "from": "08:00", "to": "12:00",
                          "service_min": 10}},
            {"id": "B", "demand": [300],
             "pickup": {"lat": 55.73, "lon": 52.37, "from": "07:30", "to": "11:00",
                        "service_min": 15},
             "delivery": {"lat": 55.76, "lon": 52.45, "from": "09:00", "to": "16:00",
                          "service_min": 10}},
            {"id": "C", "demand": [100], "pickup": {"lat": 55.74, "lon": 52.47, "service_min": 5}},
        ],
        "vehicle_types": [
            {"id": "van", "count": 2, "capacity": [1000], "depot": "D",
             "shift": ["07:00", "19:00"], "cost_per_km": 20, "cost_per_hour": 600,
             "profile": "road"}
        ],
        "profiles": {"road": {"speed_kmh": 30, "detour": 1.3, "osrm_time_factor": 1.25,
                              "valhalla": {"costing": "truck"}}},
    }  # fmt: skip


def _pairs(n: int, vans: int = 1) -> dict[str, Any]:
    """A geo day of ``n`` pickup and delivery orders for ``vans`` vans."""
    doc = _geo_day()
    doc["orders"] = [
        {
            "id": f"o{i}",
            "demand": [1],
            "pickup": {"lat": 55.70 + i * 1e-4, "lon": 52.40},
            "delivery": {"lat": 55.80, "lon": 52.40 + i * 1e-4},
        }
        for i in range(n)
    ]
    doc["vehicle_types"][0]["count"] = vans
    return doc


def _readme_block(path: Path) -> str:
    """The ``vrp-verify`` example of a README, without its command line."""
    text = path.read_text(encoding="utf-8")
    match = re.search(
        r"<!-- vrp-verify:begin -->\n```text\n(.*?)```\n<!-- vrp-verify:end -->", text, re.S
    )
    assert match, f"{path.name}: the vrp-verify example block is missing"
    return match.group(1).split("\n", 1)[1]


# -- answers ----------------------------------------------------------------------


def test_health_names_the_version_and_the_kernel(url: str) -> None:
    status, headers, answer = _call(url + "/healthz")
    assert status == 200
    assert answer == {"status": "ok", "version": __version__, "native": native.available()}
    assert headers["Content-Type"] == "application/json; charset=utf-8"
    assert headers["Cache-Control"] == "no-store"
    # A probe may use HEAD: the same headers, no body.
    status, head, answer = _call(url + "/healthz", method="HEAD")
    assert status == 200 and answer is None
    assert head["Content-Length"] == headers["Content-Length"]


def test_solve_answers_the_plan_vrp_solve_writes(url: str, tmp_path: Path) -> None:
    inst = cargo_day(5, n_orders=8)
    status, _, answer = _call(url + "/v1/solve", {"instance": json.loads(instance_to_json(inst))})
    assert status == 200
    verdict = answer["verdict"]
    assert verdict["feasible"] and verdict["complete"] and verdict["violations"] == []
    assert len(verdict["served"]) == 8 and verdict["unassigned"] == []
    assert answer["method"].startswith("ALNS 5000 it, ")
    assert answer["parameters"] == {
        "solver": "alns",
        "time_limit": 60.0,
        "iterations": 5000,
        "seed": 7,
    }
    assert answer["clipped"] == [] and answer["seconds"] >= 0
    assert answer["kpi"]["served"] == 8

    # The plan stands on its own: the verifier passes it again here.
    again = verify(inst, Solution.from_json(json.dumps(answer["solution"]), inst))
    assert again.feasible and again.complete
    assert round(again.cost.total, 4) == verdict["cost"]["total"]
    assert again.cost.vehicles == verdict["cost"]["vehicles"]

    # The same day through the CLI: the same plan, the same indicators.
    day = tmp_path / "day.json"
    day.write_text(instance_to_json(inst), encoding="utf-8")
    out = tmp_path / "cli"
    assert main(["vrp-solve", "--instance", str(day), "--out-dir", str(out)]) == 0
    assert answer["solution"] == json.loads((out / "solution.json").read_text(encoding="utf-8"))
    report = json.loads((out / "verdict.json").read_text(encoding="utf-8"))
    assert answer["kpi"] == report["kpi"]
    assert verdict["cost"]["total"] == report["cost"]


def test_a_geo_day_is_planned_offline(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The profile names OSRM and Valhalla options; no request leaves the process."""

    def outbound(*args: object, **kwargs: object) -> None:
        raise AssertionError("the service made an outbound call")

    monkeypatch.setattr(urllib.request, "urlopen", outbound)
    status, _, answer = _call(url + "/v1/solve", {"instance": _geo_day(), "seed": 3})
    assert status == 200
    assert answer["verdict"]["feasible"] and answer["verdict"]["complete"]
    assert answer["parameters"]["seed"] == 3
    inst = geo.build(_geo_day(), source=geo.haversine_matrices).instance
    again = verify(inst, Solution.from_json(json.dumps(answer["solution"]), inst))
    assert again.feasible
    assert round(again.cost.total, 4) == answer["verdict"]["cost"]["total"]


def test_exact_proves_the_small_day(url: str) -> None:
    body = {"instance": _geo_day(), "solver": "exact", "time_limit": 2}
    status, _, answer = _call(url + "/v1/solve", body)
    assert status == 200
    assert answer["verdict"]["feasible"] and answer["verdict"]["complete"]
    assert answer["method"] == "CP-SAT OPTIMAL, warm start"
    assert answer["parameters"] == {
        "solver": "exact",
        "time_limit": 2.0,
        "iterations": 2000,
        "seed": 7,
    }


@pytest.mark.parametrize(("readme", "lang"), [("README.md", "ru"), ("README.en.md", "en")])
def test_verify_explains_the_transfer_example_as_vrp_verify_does(
    url: str, tmp_path: Path, readme: str, lang: str
) -> None:
    body = {"instance": _example("transfer.json"), "plan": _example("transfer-plan.json")}
    if lang == "en":  # Russian is the default, as in vrp-verify
        body["lang"] = "en"
    status, _, answer = _call(url + "/v1/verify", body)
    assert status == 200
    assert answer["feasible"] is False and answer["served"] == ["T1"]
    (cert,) = answer["certificates"]
    assert (cert["route"], cert["vehicle_type"]) == (1, "truck")
    assert cert["short_by"] == pytest.approx(8.8)
    if lang == "ru":
        assert cert["reasons"] == [
            "Клиент: начало не позже 12:00",
            "Поставщик: начало не раньше 09:00",
            "Поставщик → Клиент: обслуживание 26 мин, переезд 162,8 мин",
        ]

    # Line for line what the README shows the command printing.
    printed = "".join(line + "\n" for line in service.report_lines(answer, lang))
    assert printed == _readme_block(ROOT / readme)

    # And what `vrp-verify --out-dir` writes, plus the summary line.
    plan = EXAMPLES / "transfer-plan.json"
    args = ["--instance", str(EXAMPLES / "transfer.json"), "--plan", str(plan), "--lang", lang]
    assert main(["vrp-verify", *args, "--out-dir", str(tmp_path)]) == 2
    written = json.loads((tmp_path / "verdict.json").read_text(encoding="utf-8"))
    assert {key: value for key, value in answer.items() if key != "summary"} == written


# -- limits -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("time_limit", "iterations", "used", "clipped"),
    [
        (1e6, 200, (60.0, 200), ["time_limit"]),
        (10**400, 200, (60.0, 200), ["time_limit"]),
        (0.2, 10**9, (0.2, 200_000), ["iterations"]),
        # A budget alone means "use the budget", up to the iteration cap.
        (0.2, None, (0.2, 200_000), []),
    ],
    ids=["time-limit", "huge-integer", "iterations", "budget-alone"],
)
def test_caps_are_applied_and_reported(
    url: str,
    time_limit: float,
    iterations: int | None,
    used: tuple[float, int],
    clipped: list[str],
) -> None:
    body = {"instance": _day(), "time_limit": time_limit, "iterations": iterations}
    status, _, answer = _call(url + "/v1/solve", body)
    assert status == 200
    assert answer["verdict"]["feasible"]
    parameters = answer["parameters"]
    assert (parameters["time_limit"], parameters["iterations"]) == used
    assert answer["clipped"] == clipped
    assert answer["seconds"] < 30


@pytest.mark.parametrize(
    ("path", "body", "code"),
    [
        ("/v1/solve", lambda: {"instance": _pairs(service.MAX_ORDERS + 1)}, "TOO_LARGE"),
        ("/v1/solve", lambda: {"instance": {"format": "mobiroute.vrp.v1",
                                            "requests": [{}] * (service.MAX_ORDERS + 1)}},
         "TOO_LARGE"),
        # Few orders, but a matrix of 15 000 places squared.
        ("/v1/solve", lambda: {"instance": {"format": "mobiroute.vrp.v1", "nodes": [{}] * 15_000}},
         "TOO_LARGE"),
        ("/v1/solve", lambda: {"instance": _pairs(40, vans=40), "solver": "exact"},
         "TOO_LARGE:exact"),
        # A plan longer than the day has places repeats stops.
        ("/v1/verify", lambda: {"instance": _example("transfer.json"),
                                "plan": {"routes": [{"vehicle_type": "truck",
                                                     "nodes": [1, 2, 1, 2]}]}},
         "TOO_LARGE"),
    ],
    ids=["orders", "requests", "matrix", "exact-model", "plan"],
)  # fmt: skip
def test_large_input_is_refused_before_the_work(
    url: str, path: str, body: Callable[[], dict[str, Any]], code: str
) -> None:
    status, _, answer = _call(url + path, body())
    assert (status, answer) == (413, {"error": code})


def test_instance_size_counts_the_cells_of_the_built_day() -> None:
    multi_trip = _geo_day()
    multi_trip["vehicle_types"][0]["trips"] = {"max": 3, "reload_min": 20}
    days: list[tuple[dict[str, Any], Instance]] = [
        (doc, geo.build(doc, source=geo.haversine_matrices).instance)
        for doc in (_geo_day(), multi_trip, _example("chelny-day.geo.json"))
    ]
    days.append((_example("transfer.json"), instance_from_dict(_example("transfer.json"))))
    for doc, inst in days:
        assert service.instance_size(doc) == (
            inst.n_requests,
            inst.n_nodes**2 * len(inst.profiles),
        ), inst.name
    # Two vans with three trips add min(2 * 2, 3 orders) reload stops.
    assert days[1][1].n_nodes == days[0][1].n_nodes + 3


@pytest.mark.parametrize(
    "inst",
    [cargo_day(3, n_orders=8), geo.build(_geo_day(), source=geo.haversine_matrices).instance],
    ids=["cargo", "geo"],
)
def test_exact_arcs_is_the_size_of_the_exact_model(inst: Instance) -> None:
    assert service.exact_arcs(inst) == solve_exact(inst, time_limit=0.1).arcs


# -- refusals ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "body", "code"),
    [
        ("/v1/solve", b"{", "BAD_JSON"),
        ("/v1/solve", b"[]", "BAD_JSON"),
        ("/v1/solve", b"\xff", "BAD_JSON"),
        ("/v1/solve", b'{"instance": NaN}', "BAD_JSON"),
        ("/v1/solve", b"[" * 100_000, "BAD_JSON"),
        ("/v1/solve", lambda: {}, "MISSING_FIELD:instance"),
        ("/v1/verify", lambda: {"instance": None, "plan": {}}, "MISSING_FIELD:instance"),
        ("/v1/verify", lambda: {"instance": _example("transfer.json")}, "MISSING_FIELD:plan"),
        ("/v1/solve", lambda: {"instance": _day(), "time_limt": 5}, "UNKNOWN_FIELD:time_limt"),
        ("/v1/solve", lambda: {"instance": _day(), "solver": "ortools"}, "BAD_PARAMETER:solver"),
        ("/v1/solve", lambda: {"instance": _day(), "time_limit": 0}, "BAD_PARAMETER:time_limit"),
        ("/v1/solve", lambda: {"instance": _day(), "time_limit": "5"}, "BAD_PARAMETER:time_limit"),
        ("/v1/solve", lambda: {"instance": _day(), "time_limit": True}, "BAD_PARAMETER:time_limit"),
        ("/v1/solve", lambda: {"instance": _day(), "iterations": -1}, "BAD_PARAMETER:iterations"),
        ("/v1/solve", lambda: {"instance": _day(), "iterations": 1.5}, "BAD_PARAMETER:iterations"),
        ("/v1/solve", lambda: {"instance": _day(), "seed": -1}, "BAD_PARAMETER:seed"),
        ("/v1/solve", lambda: {"instance": _day(), "seed": 2**64}, "BAD_PARAMETER:seed"),
        ("/v1/solve", lambda: {"instance": "day.json"}, "BAD_PARAMETER:instance"),
        ("/v1/verify", lambda: {"instance": _example("transfer.json"),
                                "plan": _example("transfer-plan.json"), "lang": "de"},
         "BAD_PARAMETER:lang"),
        # The library's own codes, as the CLI prints them.
        ("/v1/solve", lambda: {"instance": {"format": "nope"}}, "VRP_JSON_FORMAT"),
        ("/v1/solve", lambda: {"instance": {"format": geo.FORMAT, "name": "x"}},
         "GEO_FIELD_MISSING:depots"),
        ("/v1/verify", lambda: {"instance": _example("transfer.json"),
                                "plan": {"routes": [], "unassigned": ["nope"]}},
         "PLAN_UNKNOWN_ORDER:nope"),
        ("/v1/solve", lambda: {"instance": _example("chelny-day.geo.json"), "solver": "exact"},
         "EXACT_REST_RULES_UNSUPPORTED"),
    ],
)  # fmt: skip
def test_bad_requests_are_refused_with_a_code(
    url: str, path: str, body: bytes | Callable[[], dict[str, Any]], code: str
) -> None:
    if isinstance(body, bytes):
        status, _, answer = _call(url + path, method="POST", data=body)
    else:
        status, _, answer = _call(url + path, body())
    assert (status, answer) == (400, {"error": code})


@pytest.mark.parametrize(
    ("method", "path", "data", "headers", "status", "code"),
    [
        ("GET", "/nope", None, {}, 404, "NOT_FOUND"),
        ("POST", "/v1/solve/", b"{}", {}, 404, "NOT_FOUND"),
        ("GET", "/v1/solve", None, {}, 405, "METHOD_NOT_ALLOWED"),
        ("POST", "/healthz", b"{}", {}, 405, "METHOD_NOT_ALLOWED"),
        ("BREW", "/healthz", None, {}, 501, "NOT_IMPLEMENTED"),
        # A chunked body has no length to check before reading.
        ("POST", "/v1/solve", (b"{}",), {}, 411, "LENGTH_REQUIRED"),
        ("POST", "/v1/solve", b"{}", {"Content-Length": "two"}, 400, "BAD_REQUEST"),
        # Refused on the header alone: the body is never read.
        ("POST", "/v1/solve", b"{}", {"Content-Length": "4000001"}, 413, "TOO_LARGE"),
    ],
)  # fmt: skip
def test_protocol_errors_answer_in_json(
    url: str,
    method: str,
    path: str,
    data: bytes | tuple[bytes, ...] | None,
    headers: dict[str, str],
    status: int,
    code: str,
) -> None:
    got, head, answer = _call(url + path, method=method, data=data, headers=headers)
    assert (got, answer) == (status, {"error": code})
    assert head["Content-Type"] == "application/json; charset=utf-8"
    if status == 405:
        assert head["Allow"] == ", ".join(service.ROUTES[path])


def test_a_client_still_sending_a_refused_body_reads_the_answer(url: str) -> None:
    """The server answers 411 on the headers alone and then keeps reading.

    A client that is still sending the chunked body after the answer is out
    must not get a reset: the late bytes are read and dropped, and the
    connection ends with an orderly close.
    """
    address = urlsplit(url)
    with socket.create_connection((address.hostname, address.port), timeout=10) as sock:
        sock.sendall(b"POST /v1/solve HTTP/1.1\r\nHost: test\r\nTransfer-Encoding: chunked\r\n\r\n")
        answer = b""
        while b"\r\n\r\n" not in answer:
            answer += sock.recv(65536)
        assert b" 411 " in answer.split(b"\r\n", 1)[0]
        # A socket the server had closed would answer the late body with a
        # reset, and the second write below would fail.
        time.sleep(0.2)
        sock.sendall(b"2\r\n{}\r\n")
        time.sleep(0.2)
        sock.sendall(b"0\r\n\r\n")
        sock.shutdown(socket.SHUT_WR)
        while chunk := sock.recv(65536):
            answer += chunk
    assert json.loads(answer.split(b"\r\n\r\n", 1)[1]) == {"error": "LENGTH_REQUIRED"}


def test_a_bug_answers_internal_and_logs_the_traceback(
    url: str, log: _Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(body: object) -> dict[str, Any]:
        raise RuntimeError("broken on purpose")

    monkeypatch.setattr(service, "verify_request", broken)
    status, _, answer = _call(url + "/v1/verify", {"instance": {}, "plan": {}})
    assert (status, answer) == (500, {"error": "INTERNAL"})
    line = r"POST /v1/verify 500 \d+\.\d ms"
    lines = log.until(line)
    assert any(re.fullmatch(line, text) for text in lines), lines
    assert "RuntimeError: broken on purpose" in lines, lines


def test_one_log_line_per_request_and_no_body_or_query(url: str, log: _Log) -> None:
    secret = "Иванов, +7 917 123-45-67"
    day = _example("transfer.json")
    day["name"] = secret
    log.clear()
    assert _call(url + "/healthz?token=hunter2", method="HEAD")[0] == 200
    status, _, answer = _call(url + "/v1/verify", {"instance": day, "plan": {"routes": []}})
    assert status == 200 and answer["instance"] == secret
    patterns = (r"HEAD /healthz 200 \d+\.\d ms", r"POST /v1/verify 200 \d+\.\d ms")
    lines = log.until(*patterns)
    for pattern in patterns:
        assert sum(re.fullmatch(pattern, text) is not None for text in lines) == 1, lines
    text = "\n".join(lines)
    assert "hunter2" not in text and "Иванов" not in text and "123-45-67" not in text


@pytest.mark.parametrize(
    ("limits", "code"),
    [
        ({"max_body": 0}, "SERVICE_MAX_BODY_INVALID"),
        ({"max_time_limit": 0.0}, "SERVICE_MAX_TIME_LIMIT_INVALID"),
        ({"max_time_limit": math.inf}, "SERVICE_MAX_TIME_LIMIT_INVALID"),
    ],
)
def test_make_server_refuses_bad_limits(limits: dict[str, Any], code: str) -> None:
    with pytest.raises(ValueError, match=f"^{code}$"):
        service.make_server(port=0, **limits)


# -- serve: Ctrl-C and SIGTERM ----------------------------------------------------


class _Child:
    """``serve`` on a free port in a child process, its stderr read line by line."""

    def __init__(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT / "src"), env.get("PYTHONPATH")) if part
        )
        self.proc = subprocess.Popen(
            [sys.executable, "-c", "from mobiroute.service import serve; serve(port=0)"],
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self.lines: queue.Queue[str] = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self.lines.put(line.rstrip("\n"))

    def url(self) -> str:
        """The address from the first line, written once connections are accepted."""
        first = self.lines.get(timeout=60)
        found = re.search(r"serving on (http://\S+) ", first)
        assert found, first
        return found.group(1)

    def finish(self) -> tuple[int, list[str]]:
        """Wait for the exit; the exit code and the rest of stderr."""
        code = self.proc.wait(timeout=60)
        self.reader.join(timeout=10)
        rest = []
        while not self.lines.empty():
            rest.append(self.lines.get())
        return code, rest


@pytest.fixture
def child() -> Iterator[_Child]:
    running = _Child()
    yield running
    if running.proc.poll() is None:
        running.proc.kill()
        running.proc.wait(timeout=10)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_ctrl_c_stops_the_server_cleanly(child: _Child) -> None:
    assert _call(child.url() + "/healthz")[0] == 200
    child.proc.send_signal(signal.SIGINT)
    code, log = child.finish()
    assert code == 0, log
    assert any(line.startswith("stopping") for line in log), log
    assert not any("Traceback" in line for line in log), log


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_sigterm_lets_the_solve_in_progress_finish(child: _Child) -> None:
    base = child.url()
    parts = urlsplit(base)
    assert parts.hostname is not None and parts.port is not None
    conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=60)
    try:
        body = {"instance": _day(3, 12), "time_limit": 1.5, "iterations": 200_000}
        conn.request("POST", "/v1/solve", body=json.dumps(body).encode("utf-8"))
        # Connections are accepted in order: once a later one is answered,
        # the solve is in progress.
        assert _call(base + "/healthz")[0] == 200
        child.proc.send_signal(signal.SIGTERM)
        response = conn.getresponse()
        answer = json.loads(response.read())
    finally:
        conn.close()
    assert response.status == 200 and answer["verdict"]["feasible"]
    code, log = child.finish()
    assert code == 0, log
    stopping = next(i for i, line in enumerate(log) if line.startswith("stopping"))
    solved = next(i for i, line in enumerate(log) if line.startswith("POST /v1/solve 200"))
    assert stopping < solved, log
    assert not any("Traceback" in line for line in log), log


def test_auto_takes_the_exact_mode_on_a_small_day_and_says_why() -> None:
    body = {"instance": _day(n_orders=8), "solver": "auto", "time_limit": 10}
    answer = service.solve_request(body)
    assert answer["parameters"]["solver"] == "auto"
    assert answer["choice"]["method"] == "exact"
    assert answer["choice"]["reason"] == "fits"
    assert answer["choice"]["why"].startswith("method: exact")
    assert answer["method"].startswith(("CP-SAT", "ALNS plan"))
    assert answer["verdict"]["feasible"]


def test_auto_takes_alns_when_the_budget_is_short() -> None:
    body = {"instance": _day(n_orders=8), "solver": "auto", "time_limit": 2}
    answer = service.solve_request(body)
    assert answer["choice"]["method"] == "alns"
    assert answer["choice"]["reason"] == "budget"
    assert answer["method"].startswith("ALNS")


def test_a_named_solver_carries_no_choice() -> None:
    answer = service.solve_request({"instance": _day(n_orders=6), "iterations": 50})
    assert answer["choice"] is None


def test_a_solve_over_the_limit_is_answered_busy_with_retry_after() -> None:
    server = service.make_server(port=0, max_solves=1)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    held = server.solves.acquire(blocking=False)  # type: ignore[attr-defined]
    assert held
    try:
        body = json.dumps({"instance": _day(n_orders=4)}).encode()
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        conn.request("POST", "/v1/solve", body, {"Content-Type": "application/json"})
        res = conn.getresponse()
        assert res.status == 503
        assert res.getheader("Retry-After") == "1"
        assert json.loads(res.read()) == {"error": "BUSY"}
        conn.close()
    finally:
        server.solves.release()  # type: ignore[attr-defined]
        server.shutdown()
        server.server_close()


def test_limits_of_the_server_are_checked() -> None:
    with pytest.raises(ValueError, match="SERVICE_MAX_SOLVES_INVALID"):
        service.make_server(port=0, max_solves=0)
    with pytest.raises(SystemExit):
        main(["serve", "--port", "70000"])
