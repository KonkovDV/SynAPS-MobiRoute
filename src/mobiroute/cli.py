"""MobiRoute CLI."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from mobiroute.adapters.synthetic_data import MODES, generate_day
from mobiroute.dispatch.online_insertion import online_insert, recover_disruption
from mobiroute.domain.models import ServicePriority, WheelchairType
from mobiroute.domain.requests import DayProblem, PlanningResult, TripRequest
from mobiroute.reporting.json_report import write_csv_metrics, write_json, write_markdown
from mobiroute.solvers.alns import solve_alns
from mobiroute.solvers.beam import solve_beam
from mobiroute.solvers.cpsat import solve_cpsat
from mobiroute.solvers.greedy import solve_fifo, solve_greedy
from mobiroute.solvers.native_accel import NATIVE_REQUIRED
from mobiroute.solvers.nearest import solve_nearest
from mobiroute.solvers.rolling_horizon import solve_rolling_horizon
from mobiroute.validation.privacy import log_safe
from mobiroute.vrp.method import EXACT_MAX_ORDERS, EXACT_MIN_SECONDS

#: ``vrp-solve`` exit statuses. 0: the plan is verified and serves every
#: mandatory order. 2: the input was refused or the plan breaks a rule.
#: 3: the plan is verified and written, but mandatory orders have no vehicle.
EXIT_OK = 0
EXIT_ERROR = 2
EXIT_INCOMPLETE = 3

VRP_SOLVE_EXITS = (
    "exit status: 0 the plan is verified and serves every mandatory order; "
    "2 the input was refused or the plan breaks a rule; "
    "3 the plan is verified and written, but mandatory orders are left without a vehicle"
)

VRP_VERIFY_EXITS = (
    "exit status: 0 the plan keeps every rule and serves every mandatory order; "
    "2 the input was refused or the plan breaks a rule (the report names which); "
    "3 the plan keeps every rule, but mandatory orders are left without a vehicle"
)


def _seed(text: str) -> int:
    """A search seed: a whole number from 0, as the Rust kernel takes it unsigned."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if not 0 <= value < 2**64:
        raise argparse.ArgumentTypeError(f"must be from 0 to 2**64 - 1, got {value}")
    return value


def _port(text: str) -> int:
    """A TCP port: 0 (any free port) to 65535."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if not 0 <= value <= 65535:
        raise argparse.ArgumentTypeError(f"must be from 0 to 65535, got {value}")
    return value


def _add_vrp_source(parser: argparse.ArgumentParser) -> None:
    """Where a rich-VRP day comes from: a file, a generator or coordinates."""
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--instance", type=Path, help="Solomon, Li & Lim, Sartori-Buriol, Cordeau or JSON file"
    )
    src.add_argument(
        "--generate", choices=["cargo", "shuttle", "plant"], help="synthetic operating day"
    )
    src.add_argument(
        "--geo", type=Path, help="orders and fleet with coordinates (mobiroute.vrp.geo.v1 JSON)"
    )
    parser.add_argument(
        "--osrm", default=None, help="OSRM server URL for road matrices of --geo (else offline)"
    )
    parser.add_argument("--osrm-profile", default="driving")
    parser.add_argument(
        "--valhalla",
        default=None,
        help="Valhalla server URL for --geo: truck-aware matrices (weight, height, axle load)",
    )
    parser.add_argument("--seed", type=_seed, default=7)
    parser.add_argument("--orders", type=int, default=None, help="size of a generated day")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mobiroute", description="Accessible DARP planning kernel")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="Generate synthetic Moscow-zone day")
    g.add_argument("--mode", default="tiny")
    g.add_argument("--seed", type=int, default=42)
    g.add_argument("--out", type=Path, required=True)

    s = sub.add_parser("solve", help="Solve a problem JSON")
    s.add_argument("--problem", type=Path, required=True)
    s.add_argument(
        "--solver",
        choices=["fifo", "greedy", "nearest", "cpsat", "beam", "alns", "rhc"],
        default="greedy",
    )
    s.add_argument("--out-dir", type=Path, required=True)
    s.add_argument("--time-limit", type=float, default=10.0)

    d = sub.add_parser("demo", help="Morning plan → medical insert → cancel → breakdown")
    d.add_argument("--out-dir", type=Path, required=True)
    d.add_argument("--seed", type=int, default=42)

    o = sub.add_parser(
        "ops-benchmark",
        help="Synthetic Moscow-policy ops suite (not real MAST trips)",
    )
    o.add_argument("--out-dir", type=Path, required=True)
    o.add_argument("--seed", type=int, default=42)

    a = sub.add_parser(
        "academic-benchmark",
        help="Open-data instance through the operator kernel, with claim gating and a stamp",
    )
    a.add_argument("--instance", type=Path, required=True)
    a.add_argument(
        "--solver",
        choices=["fifo", "greedy", "nearest", "beam", "alns", "rhc", "cpsat"],
        default="greedy",
    )
    a.add_argument(
        "--profile",
        choices=["literature", "operator"],
        default="literature",
        help=(
            "declared intent label only: the operator-kernel adapter always applies its "
            "own rules (integer minutes, 5-min curb wait, 30-min lobby slack), so no "
            "kernel run publishes a literature gap; use literature-benchmark for that"
        ),
    )
    a.add_argument("--time-limit", type=float, default=10.0, help="CP-SAT only")
    a.add_argument("--out-dir", type=Path, required=True)

    lit = sub.add_parser(
        "literature-benchmark",
        help="Exact CP-SAT or MIP on the published Cordeau (2006) model, independently verified",
    )
    lit.add_argument("--instance", type=Path, required=True)
    lit.add_argument("--solver", choices=["cpsat", "mip"], default="cpsat")
    lit.add_argument(
        "--backend",
        choices=["SCIP", "HIGHS", "CBC"],
        default="SCIP",
        help="MIP backend (only with --solver mip)",
    )
    lit.add_argument("--time-limit", type=float, default=60.0)
    lit.add_argument("--workers", type=int, default=1, help="CP-SAT workers; 1 is deterministic")
    lit.add_argument("--out-dir", type=Path, required=True)
    lit.add_argument("--svg", action="store_true", help="also write routes.svg and timeline.svg")

    v = sub.add_parser(
        "vrp-solve",
        help="Rich VRP: heterogeneous fleet, capacity vector, windows, pickup and delivery",
        epilog=VRP_SOLVE_EXITS,
    )
    _add_vrp_source(v)
    v.add_argument(
        "--sheets",
        action="store_true",
        help="also write route sheets: route-sheets.csv, .md and a Gantt chart .svg",
    )
    v.add_argument(
        "--prices",
        action="store_true",
        help="also write prices.json and prices.md: what each order costs and what one more "
        "vehicle of a type would save (LP duals over the ALNS route pool)",
    )
    v.add_argument(
        "--lang",
        choices=["ru", "en"],
        default="ru",
        help="language of the printed summary, route sheets and prices",
    )
    v.add_argument(
        "--solver",
        choices=["alns", "ortools", "exact", "auto"],
        default="alns",
        help="auto: exact CP-SAT with an ALNS warm start up to "
        f"{EXACT_MAX_ORDERS} orders and {EXACT_MIN_SECONDS:g} s of budget on a day "
        "without rests, reloads or traffic, ALNS otherwise; the choice and its "
        "reason are printed",
    )
    v.add_argument(
        "--iterations",
        type=int,
        default=None,
        help="ALNS iterations; default 5000, or no cap when --time-limit is given",
    )
    v.add_argument(
        "--time-limit", type=float, default=None, help="seconds; the run stops at this budget"
    )
    v.add_argument("--backend", choices=["auto", "python", "native"], default="auto")
    v.add_argument("--out-dir", type=Path, required=True)
    v.add_argument("--svg", action="store_true", help="also write routes.svg")

    vv = sub.add_parser(
        "vrp-verify",
        help="Check a plan from this engine or any other system; name the rules it breaks",
        epilog=VRP_VERIFY_EXITS,
    )
    _add_vrp_source(vv)
    vv.add_argument(
        "--plan",
        type=Path,
        required=True,
        help="plan JSON: the solution.json of vrp-solve, or the same shape from another system",
    )
    vv.add_argument("--lang", choices=["ru", "en"], default="ru", help="language of the report")
    vv.add_argument("--out-dir", type=Path, default=None, help="also write verdict.json here")

    im = sub.add_parser(
        "vrp-import",
        help="Orders, vehicle types and depots from CSV tables (1C, Excel) into a geo day",
        epilog="The tables, their Russian or English headers and cell formats are "
        "described in mobiroute.vrp.tabular and shown in examples/csv. "
        "exit status: 0 written; 2 a table or a cell was refused (the code names it)",
    )
    im.add_argument("--orders", type=Path, required=True, help="orders table (CSV)")
    im.add_argument("--vehicles", type=Path, required=True, help="vehicle types table (CSV)")
    im.add_argument("--depots", type=Path, required=True, help="depots table (CSV)")
    im.add_argument("--name", default=None, help="name of the day (default: the orders file name)")
    im.add_argument(
        "--dimensions",
        default=None,
        help="capacity dimensions in order, comma-separated (default: the capacity "
        "columns of the vehicle table)",
    )
    im.add_argument("--currency", default="RUB", help="currency of costs on route sheets")
    im.add_argument("--out", type=Path, required=True, help="the geo JSON to write")
    im.add_argument("--lang", choices=["ru", "en"], default="ru", help="language of the summary")

    cp = sub.add_parser(
        "vrp-compare",
        help="Methods and outside plans on the same days: verified, paired, with statistics",
        epilog="Every plan is re-checked by the verifier. Paired relative differences "
        "against the reference, the sign test, the Wilcoxon signed-rank test and a "
        "bootstrap interval of the mean. exit status: 0 the comparison is written; "
        "2 the input was refused",
    )
    cp.add_argument(
        "--day",
        type=Path,
        action="append",
        required=True,
        help="a day: JSON, a literature file or a .geo.json (offline matrices); a "
        "directory adds every such file in it; repeat for more days",
    )
    cp.add_argument(
        "--methods",
        default="alns,ortools",
        help="comma-separated: alns, ortools, exact; empty to compare outside plans only",
    )
    cp.add_argument(
        "--plans",
        action="append",
        default=[],
        metavar="LABEL=DIR",
        help="plans from another system: DIR holds one plan JSON per day, named after "
        "the day file or the day's name; repeat for more sources",
    )
    cp.add_argument("--reference", default=None, help="method or label the others are paired with")
    cp.add_argument("--time-limit", type=float, default=10.0, help="seconds per method and day")
    cp.add_argument("--iterations", type=int, default=None)
    cp.add_argument("--seed", type=_seed, default=1)
    cp.add_argument("--exact-cap", type=int, default=30, help="the exact method skips larger days")
    cp.add_argument("--lang", choices=["ru", "en"], default="ru", help="language of the report")
    cp.add_argument("--out-dir", type=Path, required=True)

    sv = sub.add_parser(
        "serve",
        help="HTTP JSON service: GET /healthz, POST /v1/solve, POST /v1/verify",
        epilog="Standard library only, no outbound calls, no authentication (the gateway "
        "in front of it authenticates). SIGTERM stops it after the requests in "
        "progress finish. Described in docs/service.md",
    )
    sv.add_argument(
        "--host", default="127.0.0.1", help="address to listen on (0.0.0.0 in a container)"
    )
    sv.add_argument("--port", type=_port, default=8080, help="0 takes any free port")
    sv.add_argument(
        "--max-body", type=int, default=4_000_000, help="largest request body, in bytes"
    )
    sv.add_argument(
        "--max-time-limit",
        type=float,
        default=60.0,
        help="most seconds a solve may ask for; a request without a time limit gets it",
    )
    sv.add_argument(
        "--max-solves",
        type=int,
        default=4,
        help="solves at once, best set to the CPU limit; one more is answered 503 BUSY",
    )

    rt = sub.add_parser(
        "vrp-dispatch", help="Replay a day of live orders through a dispatch policy"
    )
    rt.add_argument("--day", choices=["shuttle", "plant"], default="shuttle")
    rt.add_argument("--seed", type=int, default=11)
    rt.add_argument("--orders", type=int, default=None, help="size of the generated day")
    rt.add_argument(
        "--policy", choices=["insertion", "insertion+alns", "ortools-resolve"], default="insertion"
    )
    rt.add_argument(
        "--rests",
        action="store_true",
        help="drivers' break rule: 45 min after 4.5 h of driving, or 15 + 30 "
        "(Ministry of Transport Order No. 160, point 11). Re-optimisation keeps "
        "a new plan only when the break still fits; OR-Tools refuses the day",
    )
    rt.add_argument("--out-dir", type=Path, required=True)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except (ValueError, OSError) as exc:
        # Validation codes (UNKNOWN_DEPOT_ZONE, ...), schema errors and unreadable
        # files are input problems: report the code on stderr and exit 2, never
        # a traceback.
        print(log_safe(f"error: {type(exc).__name__}: {str(exc)[:500]}"), file=sys.stderr)
        return EXIT_ERROR
    except RuntimeError as exc:
        # A missing Rust build is a setup step, not a bug: one line with the
        # command that fixes it. Any other RuntimeError is a bug and keeps
        # its traceback.
        if not str(exc).startswith(NATIVE_REQUIRED):
            raise
        print(log_safe(f"error: {str(exc)[:500]}"), file=sys.stderr)
        return EXIT_ERROR


def _dispatch(args: argparse.Namespace) -> int:
    if args.cmd == "generate":
        if args.mode not in MODES:
            print(log_safe(f"unknown mode {args.mode}; allowed: {', '.join(MODES)}"))
            return 2
        day = generate_day(mode=args.mode, seed=args.seed)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(day.model_dump(mode="json"), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        print(log_safe(f"wrote {args.out} mode={args.mode} seed={args.seed}"))
        return 0

    if args.cmd == "solve":
        problem = DayProblem.model_validate_json(args.problem.read_text(encoding="utf-8"))
        result = _run_kernel_solver(problem, args.solver, time_limit_s=args.time_limit)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        write_json(result, args.out_dir / "result.json")
        write_markdown(result, args.out_dir / "result.md")
        write_csv_metrics(result, args.out_dir / "metrics.csv")
        print(log_safe(f"status={result.status} feasible={result.verified_feasible}"))
        successful = {"OPTIMAL", "FEASIBLE", "HEURISTIC_FEASIBLE", "PARTIAL"}
        return 0 if result.verified_feasible and result.status in successful else 2

    if args.cmd == "demo":
        out = args.out_dir
        out.mkdir(parents=True, exist_ok=True)
        problem = generate_day("tiny", seed=args.seed)
        baseline = solve_greedy(problem)
        write_json(baseline, out / "01_baseline.json")
        write_markdown(baseline, out / "01_baseline.md")

        # new medical request
        medical = TripRequest(
            id="00000000-0000-4000-8000-00000000med1",
            pseudonymous_passenger_id="00000000-0000-4000-8000-00000000pmed",
            pickup_zone="Z_NORTH",
            dropoff_zone="Z_HOSP_A",
            requested_at=30,
            earliest_pickup=90,
            latest_pickup=130,
            appointment_start=120,
            appointment_end=160,
            max_ride_time=50,
            max_wait_time=25,
            wheelchair_requirement=WheelchairType.MANUAL,
            companion_count=1,
            service_priority=ServicePriority.MEDICAL_URGENT,
            needs_lift=True,
            medical_priority=True,
        )
        problem2, res2, diff2 = online_insert(problem, baseline, medical)
        write_json(res2, out / "02_after_medical.json")
        write_markdown(res2, out / "02_after_medical.md", diff2)
        (out / "02_diff.json").write_text(
            json.dumps(diff2.model_dump(mode="json"), indent=2, sort_keys=True),
            encoding="utf-8",
        )

        # cancel first served if any
        cancel_id = baseline.served_requests[0] if baseline.served_requests else None
        problem3, res3, diff3 = recover_disruption(problem2, res2, cancel_trip_id=cancel_id)
        write_markdown(res3, out / "03_after_cancel.md", diff3)

        # traffic delay
        problem3b, res3b, diff3b = recover_disruption(problem3, res3, traffic_delay_minutes=10)
        write_markdown(res3b, out / "03b_after_traffic.md", diff3b)

        # vehicle breakdown
        vid = problem3b.vehicles[0].id
        _problem4, res4, diff4 = recover_disruption(problem3b, res3b, vehicle_unavailable_id=vid)
        write_markdown(res4, out / "04_after_breakdown.md", diff4)
        write_json(res4, out / "04_after_breakdown.json")
        print(log_safe(f"demo complete -> {out}"))
        return 0

    if args.cmd == "ops-benchmark":
        from mobiroute.reporting.ops_benchmark import run_suite, write_suite

        rows = run_suite(args.seed)
        write_suite(rows, args.out_dir, seed=args.seed)
        print(
            log_safe(
                f"ops-benchmark -> {args.out_dir} rows={len(rows)} claim_level=synthetic_benchmark"
            )
        )
        return 0

    if args.cmd == "academic-benchmark":
        from mobiroute.adapters.cordeau import cordeau_node_routes, parse_cordeau_darp
        from mobiroute.benchmarks.academic import (
            CORDEAU_A2_16_REFERENCE,
            CORDEAU_A2_16_REFERENCE_SOURCE,
            BenchmarkProfile,
            build_academic_report,
            build_evidence,
        )
        from mobiroute.benchmarks.cordeau_exact import (
            CORDEAU_A2_16_SHA256,
            parse_cordeau_instance,
            verify_routes,
        )
        from mobiroute.validation.feasibility import check_plan

        profiles = {
            "literature": BenchmarkProfile.LITERATURE,
            "operator": BenchmarkProfile.OPERATOR,
        }
        # One read: the parsed bytes are the hashed bytes.
        raw = args.instance.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        is_a2_16 = digest == CORDEAU_A2_16_SHA256
        # The a2-16 reference attaches to the vendored bytes, never to a file name.
        instance_id = "cordeau-a2-16" if is_a2_16 else f"cordeau-{args.instance.stem}"
        text = raw.decode("utf-8")
        problem = parse_cordeau_darp(text, instance_id=instance_id)
        started = time.perf_counter()
        result = _run_kernel_solver(problem, args.solver, time_limit_s=args.time_limit)
        elapsed = time.perf_counter() - started
        check = check_plan(problem, result)
        report = build_academic_report(
            problem,
            result,
            profile=profiles[args.profile],
            reference_objective=CORDEAU_A2_16_REFERENCE if is_a2_16 else None,
            reference_source=CORDEAU_A2_16_REFERENCE_SOURCE if is_a2_16 else None,
        )
        evidence = build_evidence(
            result,
            instance_path=str(args.instance),
            instance_sha256=digest,
            solver=args.solver,
            seed=problem.seed,
            wall_clock_seconds=elapsed,
            verifier_feasible=check.feasible,
            verifier_violations=[str(item) for item in check.violations],
            exit_code=0 if check.feasible else 2,
        )
        # Re-time the kernel's sequences under the published model: this is the
        # machine-checked reason behind MODEL_NOT_COMPARABLE, not a literature run.
        literature = parse_cordeau_instance(text, instance_id=instance_id)
        node_routes = cordeau_node_routes(result)
        strict = verify_routes(literature, node_routes)
        lobby = verify_routes(literature, node_routes, alight_slack=30)
        crosscheck = {
            "kernel_routes_literature_feasible": strict.feasible,
            "kernel_routes_literature_violations": strict.violations[:8],
            "kernel_routes_literature_cost": strict.cost,
            "feasible_with_operator_lobby_slack_30": lobby.feasible,
            "note": "diagnostic re-timing of sequences made under the operator rules; never a gap",
        }
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "academic_benchmark.json").write_text(
            json.dumps(
                {
                    "report": report.model_dump(mode="json"),
                    "evidence": evidence.model_dump(mode="json"),
                    "literature_crosscheck": crosscheck,
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        write_json(result, args.out_dir / "result.json")
        print(log_safe(report.allowed_claim))
        return 0 if check.feasible else 2

    if args.cmd == "literature-benchmark":
        import platform

        from mobiroute import SYNAPS_COMMIT, __version__
        from mobiroute.benchmarks.cordeau_exact import (
            build_literature_report,
            load_cordeau_bytes,
            solve_exact_cpsat,
            solve_exact_mip,
            verify_routes,
        )

        raw = args.instance.read_bytes()
        instance, digest = load_cordeau_bytes(raw, instance_id=args.instance.stem)
        if args.solver == "mip":
            run = solve_exact_mip(instance, backend=args.backend, time_limit_s=args.time_limit)
        else:
            run = solve_exact_cpsat(instance, time_limit_s=args.time_limit, workers=args.workers)
        verdict = verify_routes(instance, run.routes)
        lit_report = build_literature_report(instance, digest, run, verdict)
        code = 0 if verdict.feasible and verdict.full_service else 2
        lit_evidence: dict[str, object] = {
            "mobiroute_version": __version__,
            "synaps_commit": SYNAPS_COMMIT,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "ortools_version": run.ortools_version,
            "instance_path": str(args.instance),
            "instance_sha256": digest,
            "time_limit_s": run.time_limit_s,
            "solver": run.solver,
            "backend": run.backend,
            "workers": run.workers,
            "scale": run.scale,
            "wall_clock_seconds": run.wall_clock_seconds,
            "exit_code": code,
        }
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "literature_benchmark.json").write_text(
            json.dumps(
                {
                    "report": lit_report.model_dump(mode="json"),
                    "run": run.model_dump(mode="json"),
                    "verdict": verdict.model_dump(mode="json"),
                    "evidence": lit_evidence,
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        if args.svg and verdict.routes:
            from mobiroute.reporting.svg import route_map_svg, timeline_svg

            name = instance.instance_id
            (args.out_dir / "routes.svg").write_text(
                route_map_svg(
                    instance, verdict, title=f"{name}: verified plan, cost {verdict.cost:.2f}"
                ),
                encoding="utf-8",
            )
            (args.out_dir / "timeline.svg").write_text(
                timeline_svg(instance, verdict, title=f"{name}: when each request is served"),
                encoding="utf-8",
            )
        for cert in verdict.certificates:
            print(log_safe(cert.explanation_en))
        print(log_safe(lit_report.allowed_claim))
        return code

    if args.cmd == "vrp-solve":
        return _vrp_solve(args)

    if args.cmd == "vrp-verify":
        return _vrp_verify(args)

    if args.cmd == "vrp-dispatch":
        return _vrp_dispatch(args)

    if args.cmd == "vrp-import":
        return _vrp_import(args)

    if args.cmd == "vrp-compare":
        return _vrp_compare(args)

    if args.cmd == "serve":
        from mobiroute.service import serve

        serve(
            args.host,
            args.port,
            max_body=args.max_body,
            max_time_limit=args.max_time_limit,
            max_solves=args.max_solves,
        )
        return 0

    return 1


def _vrp_instance(args: argparse.Namespace) -> tuple[object, object]:
    """The instance and, for ``--geo``, the :class:`GeoInstance` it came from."""
    from mobiroute.vrp.generators import cargo_day, plant_day, shuttle_day
    from mobiroute.vrp.io import load_benchmark

    if args.geo is not None:
        from mobiroute.vrp import geo

        built = geo.load(
            str(args.geo),
            osrm=args.osrm,
            osrm_profile=args.osrm_profile,
            valhalla=args.valhalla,
        )
        return built.instance, built
    if args.instance is not None:
        inst, _digest = load_benchmark(args.instance)
        return inst, None
    if args.generate == "cargo":
        return cargo_day(args.seed, n_orders=args.orders or 120), None
    if args.generate == "shuttle":
        return shuttle_day(args.seed, n_orders=args.orders or 160), None
    return plant_day(args.seed, n_moves=args.orders or 140), None


def _vrp_solve(args: argparse.Namespace) -> int:
    from mobiroute.vrp.alns import AlnsConfig, solve
    from mobiroute.vrp.exact import solve_exact_mode
    from mobiroute.vrp.model import Instance
    from mobiroute.vrp.ortools_baseline import solve_ortools
    from mobiroute.vrp.verify import Verdict

    inst, built = _vrp_instance(args)
    assert isinstance(inst, Instance)
    ru = args.lang == "ru"
    solver = args.solver
    if solver == "auto":
        solver, why = _auto_method(inst, args.time_limit, args.prices, ru)
        print(log_safe(why))
    if args.prices and solver != "alns":
        raise ValueError("PRICES_NEED_THE_ALNS_ROUTE_POOL")
    started = time.perf_counter()
    verdict: Verdict
    prices = None
    if solver == "ortools":
        run = solve_ortools(inst, time_limit=args.time_limit or 10.0)
        solution, verdict, label = run.solution, run.verdict, f"OR-Tools {run.status}"
    elif solver == "exact":
        # The best of four ALNS plans, a warm and a cold deterministic CP-SAT
        # run, the cheapest verified plan kept:
        # ``mobiroute.vrp.exact.solve_exact_mode``.
        mode = solve_exact_mode(
            inst, time_limit=args.time_limit or 60.0, iterations=args.iterations, seed=args.seed
        )
        solution, verdict, label = mode.solution, mode.verdict, mode.label("ru" if ru else "en")
    else:
        if args.iterations is not None:
            iterations = args.iterations
        else:
            # A time budget alone means "use the budget": no iteration cap.
            iterations = 5000 if args.time_limit is None else 10**9
        config = AlnsConfig(
            iterations=iterations,
            time_limit=args.time_limit,
            seed=args.seed,
            backend=args.backend,
        )
        if args.prices:
            from mobiroute.vrp.prices import solve_with_prices

            res, prices = solve_with_prices(inst, config)
        else:
            res = solve(inst, config)
        if ru:
            its = _plural_ru(res.iterations, "итерация", "итерации", "итераций")
            label = f"ALNS, {res.iterations} {its}, {res.backend}"
        else:
            label = f"ALNS {res.iterations} it, {res.backend}"
        solution, verdict = res.solution, res.verdict
    elapsed = time.perf_counter() - started
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "solution.json").write_text(solution.to_json(inst), encoding="utf-8")
    from mobiroute.vrp.geo import GeoInstance

    geo_in = built if isinstance(built, GeoInstance) else None
    sheets = None
    kpi = None
    if verdict.feasible and verdict.routes:
        from mobiroute.vrp.kpi import plan_kpi
        from mobiroute.vrp.sheets import route_sheets

        sheets = route_sheets(inst, solution, verdict, geo_in.places if geo_in else None)
        kpi = plan_kpi(inst, solution, verdict, sheets)
    report: dict[str, object] = {
        "instance": inst.name,
        "solver": label,
        "seconds": round(elapsed, 3),
        "feasible": verdict.feasible,
        "complete": verdict.complete,
        "violations": list(verdict.violations),
        "vehicles": verdict.cost.vehicles,
        "vehicles_by_type": verdict.cost.vehicles_by_type,
        "distance": round(verdict.cost.distance, 4),
        "cost": round(verdict.cost.total, 4),
        "unassigned": list(verdict.unassigned),
        "routes": [
            {
                "vehicle_type": r.vehicle_type,
                "stops": list(r.nodes),
                "service_start": [round(x, 3) for x in r.start_times],
                "peak_load": list(r.peak_load),
                "min_duration": round(r.min_duration, 3),
            }
            for r in verdict.routes
        ],
    }
    if kpi is not None:
        from mobiroute.vrp.kpi import kpi_markdown

        report["kpi"] = kpi.as_dict()
        (args.out_dir / "kpi.md").write_text(kpi_markdown(kpi, lang=args.lang), encoding="utf-8")
    (args.out_dir / "verdict.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.svg:
        from mobiroute.vrp.render import routes_svg

        (args.out_dir / "routes.svg").write_text(
            routes_svg(inst, solution, title=f"{inst.name}: {label}"), encoding="utf-8"
        )
    if args.sheets and sheets is not None:
        from mobiroute.vrp.sheets import sheets_csv, sheets_markdown, sheets_svg

        (args.out_dir / "route-sheets.csv").write_text(
            sheets_csv(sheets, inst.dimensions), encoding="utf-8"
        )
        markdown = sheets_markdown(
            sheets, inst.dimensions, lang=args.lang, currency=geo_in.currency if geo_in else ""
        )
        (args.out_dir / "route-sheets.md").write_text(markdown, encoding="utf-8")
        gantt = sheets_svg(
            sheets,
            title=f"{inst.name}: {'route sheets' if args.lang == 'en' else 'маршрутные листы'}",
            lang=args.lang,
            currency=geo_in.currency if geo_in else "",
        )
        (args.out_dir / "route-sheets.svg").write_text(gantt, encoding="utf-8")
    if prices is not None:
        from mobiroute.vrp.prices import prices_dict, prices_markdown

        currency = geo_in.currency if geo_in else ""
        (args.out_dir / "prices.json").write_text(
            json.dumps(prices_dict(prices), indent=2, ensure_ascii=False), encoding="utf-8"
        )
        (args.out_dir / "prices.md").write_text(
            prices_markdown(prices, lang=args.lang, currency=currency), encoding="utf-8"
        )
    if ru:
        took = f"{_num_ru(elapsed)} с"  # noqa: RUF001 (Cyrillic es: seconds)
        print(log_safe(f"{inst.name}: {_verdict_ru(verdict)} [{label}, {took}]"))
    else:
        print(log_safe(f"{inst.name}: {verdict.summary()} [{label}, {elapsed:.1f} s]"))
    if kpi is not None:
        beta = kpi.mileage_utilisation
        if ru:
            line = f"порожний пробег {_num_ru(kpi.empty_distance)} из {_num_ru(kpi.distance)} км"
            if beta is not None:
                line += f" (коэффициент использования пробега {_num_ru(100 * beta)}%)"
            line += f"; в наряде {_num_ru(kpi.duty / 60)} ч, ожидание {_num_ru(kpi.waiting / 60)} ч"
        else:
            line = (
                f"empty km {kpi.empty_distance:.1f} of {kpi.distance:.1f}"
                + ("" if beta is None else f" (mileage utilisation {100 * beta:.1f}%)")
                + f"; on duty {kpi.duty / 60:.1f} h, waiting {kpi.waiting / 60:.1f} h"
            )
        print(log_safe(line))
    if not verdict.feasible:
        return EXIT_ERROR
    if not verdict.complete:
        # The plan is legal and written, but a mandatory order has no vehicle.
        # Say which ones, and which of them no vehicle type can take at all
        # (skills or size), so a dispatcher knows what to change.
        missing = [r for r in sorted(solution.unassigned) if inst.requests[r].penalty is None]
        nobody = [r for r in missing if not _carriable(inst, r)]
        ids = ", ".join(inst.requests[r].id for r in missing)
        line = (
            f"обязательные заказы без машины: {ids}" if ru else f"mandatory orders left out: {ids}"
        )
        if nobody:
            cannot = ", ".join(inst.requests[r].id for r in nobody)
            line += (
                f"; ни один тип машины не возьмёт {cannot}"
                if ru
                else f"; no vehicle type can carry {cannot}"
            )
        print(log_safe(line))
        return EXIT_INCOMPLETE
    return EXIT_OK


def _vrp_import(args: argparse.Namespace) -> int:
    """Three CSV tables to one ``mobiroute.vrp.geo.v1`` day; columns left out are listed."""
    from mobiroute.vrp.tabular import to_geo

    ru = args.lang == "ru"
    dims = None if args.dimensions is None else [d.strip() for d in args.dimensions.split(",")]
    imported = to_geo(
        args.orders,
        args.vehicles,
        args.depots,
        name=args.name or args.orders.stem,
        dimensions=dims,
        currency=args.currency,
    )
    doc = imported.doc
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    counts = (len(doc["orders"]), len(doc["vehicle_types"]), len(doc["depots"]))
    fleet = sum(int(vt.get("count", 1)) for vt in doc["vehicle_types"])
    if ru:
        lines = [
            f"{doc['name']}: заказов {counts[0]}, типов машин {counts[1]} "
            f"(машин {fleet}), складов {counts[2]}; размерности: {', '.join(doc['dimensions'])}"
        ]
        names = {"orders": "заказы", "vehicles": "машины", "depots": "склады"}
        lines += [
            f"не прочитаны колонки ({names.get(table, table)}): {', '.join(headers)}"
            for table, headers in imported.ignored.items()
            if headers
        ]
        lines += [f"записан {args.out}", f"решить: mobiroute vrp-solve --geo {args.out} --sheets"]
    else:

        def many(n: int, word: str) -> str:
            return f"{n} {word}" + ("" if n == 1 else "s")

        lines = [
            f"{doc['name']}: {many(counts[0], 'order')}, {many(counts[1], 'vehicle type')} "
            f"({many(fleet, 'vehicle')}), {many(counts[2], 'depot')}; "
            f"dimensions: {', '.join(doc['dimensions'])}"
        ]
        lines += [
            f"columns not read ({table}): {', '.join(headers)}"
            for table, headers in imported.ignored.items()
            if headers
        ]
        lines += [f"wrote {args.out}", f"solve: mobiroute vrp-solve --geo {args.out} --sheets"]
    for line in lines:
        print(log_safe(line))
    return 0


def _compare_days(paths: list[Path]) -> list[tuple[Path, object]]:
    """Each ``--day`` path, a directory expanded to its day files, with the instance."""
    from mobiroute.vrp import geo
    from mobiroute.vrp.io import load_benchmark

    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            found = sorted(
                f for f in path.iterdir() if f.is_file() and f.suffix in (".json", ".txt", ".vrp")
            )
            if not found:
                raise ValueError(f"COMPARE_NO_DAY_FILES:{path}")
            files += found
        else:
            files.append(path)
    days: list[tuple[Path, object]] = []
    for f in files:
        if f.name.endswith(".geo.json"):
            days.append((f, geo.load(str(f)).instance))
        else:
            days.append((f, load_benchmark(f)[0]))
    return days


def _day_stem(path: Path) -> str:
    name = path.name
    for suffix in (".geo.json", ".json", ".txt", ".vrp"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def _vrp_compare(args: argparse.Namespace) -> int:
    """Methods and outside plans on the same days, each plan verified, paired with statistics."""
    from mobiroute.vrp.compare import compare, to_dict, to_markdown
    from mobiroute.vrp.model import Instance
    from mobiroute.vrp.solution import Solution

    ru = args.lang == "ru"
    days = _compare_days(args.day)
    insts: list[Instance] = []
    for _path, inst in days:
        assert isinstance(inst, Instance)
        insts.append(inst)
    methods = [m.strip() for m in args.methods.split(",") if m.strip()]
    external: dict[str, dict[str, Solution]] = {}
    for spec in args.plans:
        label, sep, folder = spec.partition("=")
        if not sep or not label or not folder:
            raise ValueError(f"COMPARE_PLANS_SPEC_INVALID:{spec}")
        root = Path(folder)
        if not root.is_dir():
            raise ValueError(f"COMPARE_PLANS_NOT_A_DIRECTORY:{folder}")
        plans: dict[str, Solution] = {}
        for (path, _), inst in zip(days, insts, strict=True):
            for candidate in (root / f"{_day_stem(path)}.json", root / f"{inst.name}.json"):
                if candidate.is_file():
                    plans[inst.name] = Solution.from_json(
                        candidate.read_text(encoding="utf-8"), inst
                    )
                    break
        external[label] = plans

    def progress(run: object) -> None:
        from mobiroute.vrp.compare import Run

        assert isinstance(run, Run)
        if run.skipped is not None:
            state = ("пропуск: " if ru else "skipped: ") + run.skipped
        elif run.verified:
            state = ("план проверен" if ru else "verified") + (
                f", {run.cost:.1f}" if run.cost is not None else ""
            )
        else:
            state = "план не прошёл проверку" if ru else "the plan fails the check"
        print(log_safe(f"{run.day} · {run.method}: {state}"))

    cmp = compare(
        insts,
        methods,
        external=external,
        reference=args.reference,
        time_limit=args.time_limit,
        iterations=args.iterations,
        seed=args.seed,
        exact_cap=args.exact_cap,
        progress=progress,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    report = to_markdown(cmp, args.lang)
    (args.out_dir / "compare.md").write_text(report, encoding="utf-8")
    (args.out_dir / "compare.json").write_text(
        json.dumps(to_dict(cmp), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(report)
    print(log_safe(("записаны " if ru else "wrote ") + str(args.out_dir / "compare.md")))
    return 0


def _auto_method(inst: Any, time_limit: float | None, prices: bool, ru: bool) -> tuple[str, str]:
    """The method `--solver auto` picks for a day, and the reason in words.

    The decision lives in ``mobiroute.vrp.method``, shared with the HTTP service:
    the size and the budget, and the rules of the day the exact model leaves out.
    """
    from mobiroute.vrp.method import choose_for, explain

    choice = choose_for(inst, time_limit, prices=prices)
    return choice.method, explain(choice, "ru" if ru else "en")


def _num_ru(x: float) -> str:
    """One decimal with a comma, as Russian text writes numbers."""
    return f"{x:.1f}".replace(".", ",")


def _plural_ru(n: int, one: str, few: str, many: str) -> str:
    """The Russian noun form after a count: 1 нарушение, 2 нарушения, 5 нарушений."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _verdict_ru(verdict: Any) -> str:
    """``Verdict.summary`` in Russian, with comma decimals."""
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


def _vrp_verify(args: argparse.Namespace) -> int:
    """Check a plan from a file and say, in words, which rules it breaks.

    For a route no schedule can save, the certificate is printed as the
    constraints of its negative cycle with their minutes, and the deficit.
    """
    from mobiroute.vrp.model import Instance
    from mobiroute.vrp.schedule import describe
    from mobiroute.vrp.solution import Solution
    from mobiroute.vrp.verify import verify

    inst, _built = _vrp_instance(args)
    assert isinstance(inst, Instance)
    plan = Solution.from_json(args.plan.read_text(encoding="utf-8"), inst)
    verdict = verify(inst, plan)
    ru = args.lang == "ru"
    # Generated days, coordinate input and this engine's JSON count minutes
    # from midnight; the literature formats (Solomon, Cordeau, ...) do not.
    clock = args.instance is None or args.instance.suffix == ".json"
    certificates = []
    lines = [f"{inst.name}: {_verdict_ru(verdict) if ru else verdict.summary()}"]
    for r_idx, cert in verdict.certificates:
        route = plan.routes[r_idx]
        vt = inst.vehicle_types[route.vehicle_type]
        short = f"{cert.short_by:.1f}".replace(".", ",") if ru else f"{cert.short_by:.1f}"
        reasons = describe(
            inst, cert.labels, lang=args.lang, vehicle_type=route.vehicle_type, clock=clock
        )
        head = (
            f"маршрут {r_idx + 1} ({vt.id}): расписания нет, не хватает {short} мин"
            if ru
            else f"route {r_idx + 1} ({vt.id}): no schedule exists, {short} min short"
        )
        lines += [head, *(f"  {reason}" for reason in reasons)]
        certificates.append(
            {
                "route": r_idx + 1,
                "vehicle_type": vt.id,
                "short_by": cert.short_by,
                "labels": list(cert.labels),
                "reasons": reasons,
            }
        )
    others = [v for v in verdict.violations if not v.startswith("SCHEDULE:")]
    lines += [("нарушение: " if ru else "violation: ") + v for v in others]
    for line in lines:
        print(log_safe(line))
    if args.out_dir is not None:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        report = {
            "instance": inst.name,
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
        (args.out_dir / "verdict.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    if not verdict.feasible:
        return EXIT_ERROR
    return EXIT_OK if verdict.complete else EXIT_INCOMPLETE


def _carriable(inst: Any, r: int) -> bool:
    req = inst.requests[r]
    return any(
        req.skills <= vt.skills
        and all(q <= c + 1e-9 for q, c in zip(req.demand, vt.capacity, strict=True))
        for vt in inst.vehicle_types
        if vt.count > 0
    )


def _vrp_dispatch(args: argparse.Namespace) -> int:
    from mobiroute.vrp.generators import plant_day, shuttle_day
    from mobiroute.vrp.realtime import simulate

    if args.day == "shuttle":
        inst = shuttle_day(args.seed, n_orders=args.orders or 160)
    else:
        inst = plant_day(args.seed, n_moves=args.orders or 140)
    if args.rests:
        from dataclasses import replace

        from mobiroute.vrp.model import BreakRule

        rule = BreakRule(270.0, 45.0, split=(15.0, 30.0))
        inst = replace(
            inst, vehicle_types=tuple(replace(vt, breaks=rule) for vt in inst.vehicle_types)
        )
    report = simulate(inst, args.policy)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "instance": report.instance,
        "policy": report.policy,
        "verified": report.verified,
        "kpi": report.kpi,
        "decisions": [
            {
                "order": d.request,
                "released": d.released,
                "accepted": d.accepted,
                "vehicle": d.vehicle,
                "pickup_start": d.pickup_start,
                "latency_ms": d.latency_ms,
                "reason": d.reason,
            }
            for d in report.decisions
        ],
        "rests": [
            {"vehicle": v, "before_stop": gap, "start": at, "minutes": m, "final": final}
            for v, gap, at, m, final in report.rests
        ],
    }
    (args.out_dir / "dispatch.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    k = report.kpi
    nobody = f" ({k['uncarriable']:.0f} no vehicle type can carry)" if k["uncarriable"] else ""
    breaks = f", breaks {k['breaks']:.0f}" if args.rests else ""
    print(
        log_safe(
            f"{report.instance} [{report.policy}]: "
            f"accepted {k['accepted']:.0f}/{k['orders']:.0f}{nobody}, "
            f"call-to-pickup {k['response_mean_min']:.1f} min, "
            f"empty km {k['empty_km']:.1f} of {k['distance']:.1f}{breaks}, "
            f"decision {k['decision_ms_mean']:.2f} ms, verified={report.verified}"
        )
    )
    return EXIT_OK if report.verified else EXIT_ERROR


def _run_kernel_solver(problem: DayProblem, solver: str, *, time_limit_s: float) -> PlanningResult:
    if solver == "fifo":
        return solve_fifo(problem)
    if solver == "nearest":
        return solve_nearest(problem)
    if solver == "beam":
        return solve_beam(problem)
    if solver == "alns":
        return solve_alns(problem)
    if solver == "rhc":
        return solve_rolling_horizon(problem)
    if solver == "cpsat":
        return solve_cpsat(problem, time_limit_s=time_limit_s)
    return solve_greedy(problem)


if __name__ == "__main__":
    raise SystemExit(main())
