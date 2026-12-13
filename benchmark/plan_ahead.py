"""What knowing moves earlier is worth on a synthetic plant shift.

Three plant shifts (seeds 11, 5 and 9; 140 pallet moves between workshops,
nine vehicles of three types). The same moves, the same windows and the same
fleet; only the moment a move becomes known changes:

* ``lead L``: a workshop announces a move L minutes before the load is ready
  (never before the shift opens); the live dispatcher answers at once and an
  ALNS pass re-plans the undriven part every 30 minutes. ``L = 0`` with plain
  insertion is the baseline: every move answered when the load is ready.
* ``shift plan``: every move is known in the morning, as from a production
  plan, and ALNS plans the whole shift (5000 iterations, the seed of the day,
  as `mobiroute vrp-solve --generate plant --seed S` plans it).
* ``fleet``: the smallest fleet whose shift plan serves at least as many
  moves as the baseline serves with all nine vehicles.

Every plan is re-checked by the verifier. Synthetic days exercise the method;
they describe no real plant.

Usage:
  python benchmark/plan_ahead.py
  python benchmark/plan_ahead.py --from-json benchmark/results/plan_ahead.json
"""

from __future__ import annotations

import argparse
import itertools
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.generators import plant_day
from mobiroute.vrp.kpi import plan_kpi
from mobiroute.vrp.model import Instance
from mobiroute.vrp.realtime import simulate
from mobiroute.vrp.verify import verify

ROOT = Path(__file__).resolve().parents[1]
SEEDS = (11, 5, 9)
LEADS = (15, 30, 60, 120)
SHIFT_OPENS = 420.0  # 07:00, when the garage opens in plant_day


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--out", type=Path, default=ROOT / "benchmark" / "results" / "plan_ahead.json")
    ap.add_argument("--markdown", type=Path, default=ROOT / "docs" / "benchmarks" / "plan-ahead.md")
    ap.add_argument(
        "--from-json", type=Path, default=None, help="re-render the tables from a saved run"
    )
    args = ap.parse_args()
    if args.from_json is not None:
        days = json.loads(args.from_json.read_text())["days"]
    else:
        days = [run_day(seed) for seed in SEEDS]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"days": days}, indent=2) + "\n")
    args.markdown.write_text(render(days))


def announced_early(inst: Instance, lead: float) -> Instance:
    """The same day with every move known ``lead`` minutes before it is ready."""
    requests = tuple(
        replace(r, release=max(SHIFT_OPENS, (r.release or SHIFT_OPENS) - lead))
        for r in inst.requests
    )
    return replace(inst, name=f"{inst.name}-lead{lead:g}", requests=requests)


def with_fleet(inst: Instance, counts: dict[str, int]) -> Instance:
    return replace(
        inst, vehicle_types=tuple(replace(vt, count=counts[vt.id]) for vt in inst.vehicle_types)
    )


def live(inst: Instance, policy: str) -> dict[str, Any]:
    rep = simulate(inst, policy)  # type: ignore[arg-type]
    k = rep.kpi
    return {
        "policy": policy,
        "served": int(k["accepted"]),
        "carriable": int(k["orders"] - k.get("uncarriable", 0.0)),
        "distance": k["distance"],
        "empty_km": k["empty_km"],
        "cost": k["cost"],
        "vehicles": int(k["vehicles_used"]),
        "verified": rep.verified,
    }


def shift_plan(inst: Instance, seed: int) -> dict[str, Any]:
    # The seed of the day, as `mobiroute vrp-solve --generate plant --seed S` uses it.
    res = solve(inst, AlnsConfig(iterations=5000, seed=seed))
    verdict = verify(inst, res.solution)
    row: dict[str, Any] = {
        "served": len(verdict.served),
        "distance": round(verdict.cost.distance, 2),
        "cost": round(verdict.cost.total, 2),
        "vehicles": verdict.cost.vehicles,
        "verified": verdict.feasible,
        "empty_km": None,
    }
    if verdict.feasible and verdict.routes:
        row["empty_km"] = round(plan_kpi(inst, res.solution, verdict).empty_distance, 2)
    return row


def run_day(seed: int) -> dict[str, Any]:
    base = plant_day(seed, n_moves=140)
    full = {vt.id: vt.count for vt in base.vehicle_types}
    baseline = live(base, "insertion")
    leads = [{"lead": 0, **live(base, "insertion+alns")}]
    for lead in LEADS:
        leads.append({"lead": lead, **live(announced_early(base, lead), "insertion+alns")})
        print(seed, leads[-1])
    plan = shift_plan(base, seed)
    print(seed, "shift plan", plan)
    # Smallest fleet first; among fleets of one size, the shortest plan.
    ranges = [range(1, full[k] + 1) for k in full]
    tried: list[dict[str, Any]] = []
    fleet = None
    for counts in sorted(itertools.product(*ranges), key=sum):
        if fleet is not None and sum(counts) > fleet["vehicles_owned"]:
            break
        mix = dict(zip(full, counts, strict=True))
        row = {
            "fleet": mix,
            "vehicles_owned": sum(counts),
            **shift_plan(with_fleet(base, mix), seed),
        }
        tried.append(row)
        enough = row["verified"] and row["served"] >= baseline["served"]
        if enough and (fleet is None or row["distance"] < fleet["distance"]):
            fleet = row
    print(seed, "fleet", fleet)
    return {
        "day": base.name,
        "seed": seed,
        "fleet_full": full,
        "baseline": baseline,
        "leads": leads,
        "shift_plan": plan,
        "smallest_fleet": fleet,
        "fleets_tried": len(tried),
    }


def pct(new: float, old: float) -> str:
    return f"{100 * (new / old - 1):+.1f}%"


def render(days: list[dict[str, Any]]) -> str:
    lines = [
        "# Knowing moves earlier: a synthetic plant shift",
        "",
        "The same 140 pallet moves, windows and nine vehicles (five tow tractors, two",
        "flatbeds with a crane, two covered vans); only the moment a move becomes known",
        "changes. Baseline: every move is answered by insertion when its load is ready.",
        "*Lead L*: a workshop announces the move L minutes earlier; the dispatcher answers",
        "at once and an ALNS pass re-plans the undriven part every 30 minutes. *Shift plan*:",
        "every move is known in the morning and ALNS plans the shift. Differences are",
        "against the baseline of the same day.",
        "",
        "| Day | How moves become known | Served | Distance, km | Empty, km | Cost | Verified |",
        "| --- | --- | ---: | ---: | ---: | ---: | :---: |",
    ]
    for d in days:
        b = d["baseline"]
        lines.append(
            f"| {d['day']} | when ready, insertion (baseline) | {b['served']} of {b['carriable']} "
            f"| {b['distance']:.1f} | {b['empty_km']:.1f} | {b['cost']:.0f} "
            f"| {'yes' if b['verified'] else 'NO'} |"
        )
        for r in d["leads"]:
            how = (
                "when ready, insertion + ALNS"
                if r["lead"] == 0
                else f"{r['lead']} min ahead, insertion + ALNS"
            )
            lines.append(
                f"| {d['day']} | {how} | {r['served']} | {r['distance']:.1f} "
                f"({pct(r['distance'], b['distance'])}) | {r['empty_km']:.1f} "
                f"({pct(r['empty_km'], b['empty_km'])}) | {r['cost']:.0f} "
                f"| {'yes' if r['verified'] else 'NO'} |"
            )
        p = d["shift_plan"]
        lines.append(
            f"| {d['day']} | in the morning, shift plan (ALNS) | {p['served']} "
            f"| {p['distance']:.1f} ({pct(p['distance'], b['distance'])}) "
            f"| {p['empty_km']:.1f} ({pct(p['empty_km'], b['empty_km'])}) | {p['cost']:.0f} "
            f"| {'yes' if p['verified'] else 'NO'} |"
        )
    lines += [
        "",
        "## Fleet",
        "",
        "The smallest fleet whose shift plan serves at least as many moves as the",
        "baseline serves with all nine vehicles (fleets tried from the smallest up).",
        "",
        "| Day | Baseline: vehicles, served, km | Smallest fleet | Served | Distance, km | Verified |",
        "| --- | --- | --- | ---: | ---: | :---: |",
    ]
    for d in days:
        b, f = d["baseline"], d["smallest_fleet"]
        if f is None:
            continue
        mix = ", ".join(f"{k} {v}" for k, v in f["fleet"].items())
        lines.append(
            f"| {d['day']} | 9, {b['served']}, {b['distance']:.1f} | {f['vehicles_owned']} "
            f"({mix}) | {f['served']} | {f['distance']:.1f} "
            f"| {'yes' if f['verified'] else 'NO'} |"
        )
    lines += ["", "## Reading the tables", ""]
    lines += reading(days)
    lines += [
        "",
        "Synthetic days: they show how much the moment of knowing is worth to the planner;",
        "an operator's own share comes from its own requests, through a pilot.",
        "",
    ]
    return "\n".join(lines)


def reading(days: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    by_lead: dict[int, list[tuple[float, float, int]]] = {}
    for d in days:
        b = d["baseline"]
        for r in d["leads"]:
            by_lead.setdefault(r["lead"], []).append(
                (
                    100 * (r["distance"] / b["distance"] - 1),
                    100 * (r["empty_km"] / b["empty_km"] - 1),
                    r["served"] - b["served"],
                )
            )
    for lead, vals in sorted(by_lead.items()):
        km = [v[0] for v in vals]
        empty = [v[1] for v in vals]
        served = [v[2] for v in vals]
        when = "when the load is ready" if lead == 0 else f"{lead} min ahead"
        out.append(
            f"* Moves known {when}, with ALNS passes: distance {min(km):+.1f}% to "
            f"{max(km):+.1f}%, empty km {min(empty):+.1f}% to {max(empty):+.1f}%, served "
            f"{min(served):+d} to {max(served):+d} moves on the three days."
        )
    km = [100 * (d["shift_plan"]["distance"] / d["baseline"]["distance"] - 1) for d in days]
    empty = [100 * (d["shift_plan"]["empty_km"] / d["baseline"]["empty_km"] - 1) for d in days]
    served = [d["shift_plan"]["served"] - d["baseline"]["served"] for d in days]
    out.append(
        f"* Every move known in the morning: distance {min(km):+.1f}% to {max(km):+.1f}%, "
        f"empty km {min(empty):+.1f}% to {max(empty):+.1f}%, served {min(served):+d} to "
        f"{max(served):+d} moves."
    )
    fleets = [d for d in days if d["smallest_fleet"] is not None]
    if fleets:
        sizes = ", ".join(f"{d['smallest_fleet']['vehicles_owned']} on {d['day']}" for d in fleets)
        out.append(
            "* The shift plan serves as many moves as the baseline with fewer vehicles: "
            f"{sizes}, against nine."
        )
    return out


if __name__ == "__main__":
    main()
