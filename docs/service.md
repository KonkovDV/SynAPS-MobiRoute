# HTTP service

[Русская версия](service.ru.md)

`mobiroute serve` runs the engine as an HTTP JSON service: a container
behind a gateway answers health probes, plans days and checks plans for
other systems. It needs only the standard library (`http.server`), so the
image holds the package, its dependencies and the Rust kernel, and nothing
else.

| Request | What it does |
| --- | --- |
| `GET /healthz` | liveness and readiness: version and whether the Rust kernel loaded |
| `POST /v1/solve` | plans a day and returns the verified plan, as `vrp-solve` writes it |
| `POST /v1/verify` | checks a plan from this engine or any other system, as `vrp-verify --out-dir` writes `verdict.json` |

A day is a coordinate document (`mobiroute.vrp.geo.v1`, see
[cargo-vrp.md](cargo-vrp.md) and the docstring of `mobiroute.vrp.geo`) or
the engine's own JSON (`mobiroute.vrp.v1`, what `vrp-solve --instance`
reads). The service answers in JSON, refusals included.

## Running the service

```sh
mobiroute serve                                  # http://127.0.0.1:8080
mobiroute serve --host 0.0.0.0 --port 9000 --max-body 8000000 --max-time-limit 30
```

| Flag | Default | Meaning |
| --- | --- | --- |
| `--host` | `127.0.0.1` | address to bind; the container image binds `0.0.0.0` |
| `--port` | `8080` | TCP port |
| `--max-body` | `4000000` | largest request body in bytes |
| `--max-time-limit` | `60` | most seconds a solve may run; larger requests are clipped |
| `--max-solves` | `4` | solves that run at once, best set to the container's CPU limit; one more is answered `503 BUSY` |

From Python, `serve()` takes the same arguments. `make_server()` returns a
bound server that is not yet serving, which is how the tests run it:

```python
import threading
from mobiroute.service import make_server

server = make_server(port=0)  # a free port
threading.Thread(target=server.serve_forever, daemon=True).start()
print(server.server_port)
...
server.shutdown()
server.server_close()
```

Each request writes one line to stderr: method, path without the query
string, status and milliseconds. Bodies are never logged: they hold
addresses and names.

```text
mobiroute 0.7.1 serving on http://127.0.0.1:8080 (max body 4000000 bytes, max time limit 60 s, native kernel on)
GET /healthz 200 0.5 ms
POST /v1/solve 200 248.5 ms
POST /v1/solve 400 0.3 ms
stopping: requests in progress finish first
POST /v1/solve 200 4005.1 ms
```

Every connection gets its own thread, so a probe is answered while a day is
being planned (within 20 ms during a solve on the test machine). Ctrl-C and
SIGTERM (what `docker stop` and Kubernetes send) close the port within half
a second and let the requests in progress finish; the process then exits
with status 0. A second Ctrl-C leaves without waiting.

## Endpoints

### GET /healthz

```sh
curl -s http://127.0.0.1:8080/healthz
```

```json
{"status": "ok", "version": "0.7.1", "native": true}
```

`native: false` means the Rust kernel did not load: the engine then runs its
Python reference, which gives the same plans, only slower. `HEAD /healthz`
answers the same headers without a body.

### POST /v1/solve

| Field | Default | Meaning |
| --- | --- | --- |
| `instance` | required | the day: a `mobiroute.vrp.geo.v1` document or `mobiroute.vrp.v1` JSON |
| `solver` | `"alns"` | `"alns"`, `"exact"` or `"auto"` |
| `time_limit` | see below | seconds; clipped to `--max-time-limit` |
| `iterations` | see below | ALNS iterations; clipped to 200 000 |
| `seed` | `7` | whole number from 0 to 2⁶⁴ − 1 |

`null` means "not given". A field the endpoint does not define is refused
(`UNKNOWN_FIELD:time_limt`), so a misspelt limit never falls back to a
default without notice.

The solvers are those of `vrp-solve`:

* `alns` runs 5000 iterations. A `time_limit` alone means "use the
  budget": the search runs until the limit, at most 200 000 iterations.
  When no `time_limit` is given, the service still stops the search at
  `--max-time-limit`, so no request runs unbounded.
* `exact` starts from the best of four ALNS plans (2000 iterations each, or
  `iterations`) and hands it to CP-SAT as a warm start; a cold CP-SAT run
  follows when the warm one proves nothing. Each run gets half of
  `time_limit` (60 s, or `--max-time-limit` if lower), and the cheapest
  verified plan is kept. It is meant for small days: a model of more than
  200 000 arcs is refused
  with `TOO_LARGE:exact`, and so are driver rests, several trips and
  traffic by time of day (`EXACT_REST_RULES_UNSUPPORTED`,
  `EXACT_MULTI_TRIP_UNSUPPORTED`, `EXACT_TIME_DEPENDENT_TRAVEL_UNSUPPORTED`).
* `auto` takes the decision of `vrp-solve --solver auto`
  (`mobiroute.vrp.method`): `exact` for a day of at most 16 orders when the
  time limit leaves at least 10 s and the day has no rule the exact model
  leaves out (driver rests, several trips per shift, traffic by time of
  day, a shift paid from departure to return); `alns` otherwise. The answer
  carries the method chosen and the reason for it.
  The field `choice` holds it: `method`, `reason` (`rules`, `size`, `budget`
  or `fits`), `rules`, `orders`, `budget_s`, the two thresholds and `why`, one
  line for a log; `parameters.solver` stays `"auto"`.

A geo document gets offline matrices: great-circle distance times the
profile's `detour`, time from its `speed_kmh`. The service makes no
outbound calls, so the OSRM and Valhalla options of `vrp-solve` are not
offered; a profile's `osrm_time_factor` or `valhalla` block is accepted and
not used.

Request, a coordinate day with two orders:

```json
{
  "instance": {
    "format": "mobiroute.vrp.geo.v1",
    "name": "two-stops",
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
                    "service_min": 10}}
    ],
    "vehicle_types": [
      {"id": "van", "count": 2, "capacity": [1000], "depot": "D",
       "shift": ["07:00", "19:00"], "cost_per_km": 20, "cost_per_hour": 600,
       "profile": "road"}
    ],
    "profiles": {"road": {"speed_kmh": 30, "detour": 1.3}}
  }
}
```

Answer (the `kpi` block shortened):

```json
{
  "solution": {
    "instance": "two-stops",
    "routes": [{"vehicle_type": "van", "nodes": [2, 3, 1]}],
    "unassigned": []
  },
  "verdict": {
    "feasible": true,
    "complete": true,
    "served": ["A", "B"],
    "unassigned": [],
    "violations": [],
    "cost": {"total": 1052.5856, "distance": 17.5646, "vehicles": 1}
  },
  "kpi": {"vehicles": 1, "served": 2, "distance_km": 17.565, "empty_km": 3.783,
          "duty_min": 70.129, "cost": 1052.586, "routes": ["..."]},
  "method": "ALNS 5000 it, native",
  "seconds": 0.095,
  "parameters": {"solver": "alns", "time_limit": 60.0, "iterations": 5000, "seed": 7},
  "clipped": []
}
```

| Field | Meaning |
| --- | --- |
| `solution` | the plan as `solution.json` of `vrp-solve`; `POST /v1/verify` reads it back |
| `verdict` | the independent verifier on that plan: rules, served and unassigned orders, cost |
| `kpi` | fleet indicators, as the `kpi` block of `verdict.json`; `null` when the plan breaks a rule or has no routes |
| `method` | the method and how it ended |
| `seconds` | the solver's time; reading the day and building matrices come on top |
| `parameters` | the solver, time limit, iterations and seed used, defaults and caps applied |
| `clipped` | the parameters cut down to a cap, e.g. `["time_limit"]` |

Route `nodes` are indices of the day's places. For a geo document the depots
come first, then the pickup and the delivery of each order in the order of
the document, then the reload stops of vehicles with several trips. Above,
`1` is the delivery of A, `2` and `3` the pickup and delivery of B.

To send a file as the day:

```sh
jq '{instance: .}' examples/chelny-day.geo.json \
  | curl -s --data-binary @- -H 'Content-Type: application/json' \
      http://127.0.0.1:8080/v1/solve
```

The same request gives the same plan as long as the search ends well
within its time limit: the seeds are fixed, and the CP-SAT runs of `exact`
stop on deterministic time. A time limit that is reached, or nearly
reached, makes the plan depend on the machine and its load. For answers
that repeat, give `iterations` and a `time_limit` well above what they
need.

### POST /v1/verify

| Field | Default | Meaning |
| --- | --- | --- |
| `instance` | required | the day, as for `/v1/solve` |
| `plan` | required | a plan in the shape of `solution.json` |
| `lang` | `"ru"` | language of the summary and of the reasons: `"ru"` or `"en"` |

The answer is what `vrp-verify --out-dir` writes to `verdict.json`, plus
the summary line. A route that no schedule can save carries its
certificate: the route number (from 1), the vehicle type, the minutes it is
short by, the conflicting constraints, and the same constraints in words.

```sh
jq -n --slurpfile day examples/transfer.json --slurpfile plan examples/transfer-plan.json \
    '{instance: $day[0], plan: $plan[0], lang: "en"}' \
  | curl -s --data-binary @- -H 'Content-Type: application/json' \
      http://127.0.0.1:8080/v1/verify
```

```json
{
  "instance": "transfer",
  "summary": "INFEASIBLE (1 violation); served 1/1; vehicles 1; distance 282.80; cost 282.80",
  "feasible": false,
  "complete": true,
  "violations": ["SCHEDULE:0:short_by=8.80:EARLIEST:1|LATEST:2|TRAVEL:1->2"],
  "certificates": [
    {
      "route": 1,
      "vehicle_type": "truck",
      "short_by": 8.8,
      "labels": ["LATEST:2", "EARLIEST:1", "TRAVEL:1->2"],
      "reasons": [
        "Клиент must start by 12:00",
        "Поставщик cannot start before 09:00",
        "Поставщик → Клиент: 26 min service, 162.8 min drive"
      ]
    }
  ],
  "served": ["T1"],
  "unassigned": [],
  "vehicles": 1,
  "distance": 282.8,
  "cost": 282.8
}
```

The example files are [examples/transfer.json](../examples/transfer.json)
and [examples/transfer-plan.json](../examples/transfer-plan.json). A plan
that breaks rules is still an answer with status 200: `feasible` says
whether it holds. A request is refused when the day or the plan cannot be
read (`PLAN_UNKNOWN_ORDER:X`, `PLAN_UNKNOWN_VEHICLE_TYPE:X`, ...).

## Errors

A refusal is `{"error": "<CODE>"}`. When the model refuses the input, the
code is the library's own, the one the CLI prints
([errors are codes](architecture.md#errors-are-codes)).

| Status | Code | When |
| --- | --- | --- |
| 400 | `BAD_JSON` | the body is not UTF-8 JSON, not an object, holds `NaN` or `Infinity`, nests too deep, or ends before `Content-Length` |
| 400 | `MISSING_FIELD:instance`, `MISSING_FIELD:plan` | a required field is missing or `null` |
| 400 | `UNKNOWN_FIELD:<name>` | a field the endpoint does not define |
| 400 | `BAD_PARAMETER:<name>` | `solver`, `time_limit`, `iterations`, `seed`, `lang` or `instance` has a wrong value or type |
| 400 | library code | the day or the plan is refused: `VRP_JSON_FORMAT`, `GEO_FIELD_MISSING:depots`, `PLAN_UNKNOWN_ORDER:X`, `EXACT_REST_RULES_UNSUPPORTED`, ... |
| 400 | `BAD_REQUEST` | `Content-Length` is not a number, two of them differ, or the request line is malformed |
| 404 | `NOT_FOUND` | unknown path |
| 405 | `METHOD_NOT_ALLOWED` | known path, other method; the `Allow` header lists the right ones |
| 408 | `TIMEOUT` | the body stopped arriving for 30 s |
| 411 | `LENGTH_REQUIRED` | no `Content-Length`; chunked bodies are refused, as their size is unknown in advance |
| 413 | `TOO_LARGE` | body over `--max-body` (refused before it is read), more than 5000 orders, matrices over the cell limit, or a plan with more stops than the day has places |
| 413 | `TOO_LARGE:exact` | the exact model would have more than 200 000 arcs |
| 500 | `INTERNAL` | a bug; the traceback goes to stderr, never into the answer |
| 503 | `BUSY` | `--max-solves` solves are running already; `Retry-After: 1` says when to try again, and a gateway can send the request to another replica |
| 501 | `NOT_IMPLEMENTED` | an HTTP method the server does not know |

## Limits

| Limit | Value | When exceeded |
| --- | --- | --- |
| request body | `--max-body`, 4 000 000 bytes | `413 TOO_LARGE`, from the header alone |
| orders in a day | 5000 | `413 TOO_LARGE`, before anything is built |
| matrix cells (places² × road profiles) | 204 020 000: 5000 pickup-and-delivery orders and 100 depots on two profiles | `413 TOO_LARGE`, before anything is built |
| `time_limit` | `--max-time-limit`, 60 s | clipped, named in `clipped` |
| `iterations` | 200 000 | clipped, named in `clipped` |
| solves at once | `--max-solves`, 4 | `503 BUSY` with `Retry-After: 1`; the body is read first, so the client gets the answer, not a reset |
| arcs of the exact model | 200 000 (CP-SAT took about 4 KB per arc) | `413 TOO_LARGE:exact` |
| stops in a plan to verify | the places of the day | `413 TOO_LARGE` |
| silent connection | 30 s | the connection is closed |
| body still arriving after the answer | 2 s, 1 MiB | read and dropped before the connection closes, so a client still sending a refused body (chunked, or over `--max-body`) reads the answer, not a reset |

### Time and memory

`time_limit` bounds the search. Reading the day, building its matrices and
the first plan come on top and grow with the day. `exact` runs two CP-SAT
passes, each stopped on deterministic time with a wall-clock safety, so on
a slow or busy machine a request can take up to twice its `time_limit`,
plus the ALNS start. CP-SAT uses 8 worker threads; ALNS uses one core.

On geo days the matrices and the first plan took about 170 bytes per matrix
cell. Measured on the 4-core test machine (Xeon, 2.1 GHz):

| Day | Places × profiles | Matrices | First plan | Peak memory |
| --- | --- | --- | --- | --- |
| geo, 1000 drops | 1001 × 1 | 0.8 s | 1.8 s | 0.2 GB |
| geo, 2000 drops | 2001 × 1 | 3.0 s | 7.2 s | 0.75 GB |
| geo, 2000 drops | 2001 × 2 | 5.6 s | 8.5 s | 1.3 GB |
| generated cargo day, 2000 orders | 2716 × 2 | – | 16 s | 4.8 GB |

The limits admit days far larger than one container of a few gigabytes can
hold: the largest day within the cell limit needs tens of gigabytes. Size
the memory limit of the container to the days you send, and let the
gateway refuse larger ones. Requests in one process share the interpreter
lock in the Python parts of the search, so two solves at once each take
longer than one alone: for throughput, run more replicas and let the
gateway cap the solves in flight per replica.

## Security

* The server binds to 127.0.0.1 unless told otherwise. The container image
  binds 0.0.0.0, because the container's network is the boundary there.
* There is no authentication and no TLS. Both belong to the gateway or
  ingress in front of the service (mTLS, OIDC or API keys); a Kubernetes
  NetworkPolicy can admit traffic from the gateway alone.
* The service makes no outbound calls: matrices are computed in the
  process. It reads no file named in a request, runs no shell and evaluates
  no input. The [network section of the security policy](../SECURITY.md#network)
  names the two calls the library makes when asked (OSRM and Valhalla
  matrices); the service makes neither.
* Log lines carry the method, the path without its query string, the
  status and the time. Bodies are never logged; a traceback goes to stderr
  with phone numbers and e-mail addresses masked.
* Answers carry place names, so they are sent with `Cache-Control: no-store`.
* Input is checked like any other input of the engine: numbers must be
  finite, whole numbers are not rounded, unknown fields are refused
  ([hostile input is ordinary input](architecture.md#hostile-input-is-ordinary-input)).
* The image runs as UID 10001 and works with a read-only root filesystem
  and no Linux capabilities.

## Docker

```sh
docker build -t mobiroute .
docker run --rm -p 8080:8080 mobiroute
docker run --rm -p 8080:8080 --read-only --cap-drop ALL --stop-timeout 150 \
    mobiroute --max-time-limit 60
```

Arguments after the image name are appended to
`mobiroute serve --host 0.0.0.0 --port 8080`. The build has two stages: the
first installs a minimal Rust toolchain and maturin, builds the wheel of
the kernel (`native/mobiroute_native`) and collects the wheels of the
package and its dependencies; the second, `python:3.12-slim` again,
installs those wheels and nothing else, so the image holds no compiler. It
is about 370 MB.

* `HEALTHCHECK` asks `/healthz` every 30 s with Python's `urllib`, as the
  slim image has no curl.
* `--stop-timeout` (or `docker stop -t`) gives requests in progress time to
  finish after SIGTERM; Docker's default of 10 s cuts long solves short.
* `--build-arg PYTHON_IMAGE=python:3.12-slim@sha256:...` pins the base
  image, `--build-arg RUST_TOOLCHAIN=<version>` the Rust version.
* The builder downloads from the Debian mirror, rustup, crates.io and PyPI.
  Behind a proxy that re-signs TLS, give it a base image that trusts the
  proxy's CA through `PYTHON_IMAGE`.

## Kubernetes

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: mobiroute
spec:
  replicas: 2
  selector:
    matchLabels: {app: mobiroute}
  template:
    metadata:
      labels: {app: mobiroute}
    spec:
      # Longer than the longest solve (exact can take 2 x time_limit), plus preStop.
      terminationGracePeriodSeconds: 150
      containers:
        - name: mobiroute
          image: registry.example.com/mobiroute:0.7.1
          args: ["--max-time-limit", "60"]
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet: {path: /healthz, port: 8080}
            periodSeconds: 5
            timeoutSeconds: 2
          livenessProbe:
            httpGet: {path: /healthz, port: 8080}
            initialDelaySeconds: 10
            periodSeconds: 20
            timeoutSeconds: 5
            failureThreshold: 3
          lifecycle:
            # The port closes on SIGTERM; the pause lets the Service stop
            # sending new requests to this pod first.
            preStop:
              exec: {command: ["sleep", "5"]}
          resources:
            requests: {cpu: "1", memory: 1Gi}
            limits: {memory: 2Gi}
          securityContext:
            runAsNonRoot: true
            runAsUser: 10001
            runAsGroup: 10001
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities: {drop: ["ALL"]}
```

`args` is appended to the image's entrypoint. Both probes can use
`/healthz`: it answers while solves run, so a busy pod is not restarted. A
pod that serves `exact` requests needs more CPU than one core, as CP-SAT
runs 8 threads. Size the memory limit with the table in
[Time and memory](#time-and-memory).
