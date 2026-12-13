"""Annual effect of knowing moves earlier, in rubles, for a plant fleet of a given size.

Reads the measured synthetic plant shifts (``benchmark/results/plan_ahead.json``,
written by ``benchmark/plan_ahead.py``) and scales them to a fleet:

* kilometres per vehicle-shift: the baseline of each day (insertion when the
  load is ready) over the nine vehicles of the model shift, averaged;
* the share of kilometres a lever saves: per day, against that day's baseline;
  the low case takes the worst day, the base case the mean, the high case the
  best day;
* the freed vehicles of the smallest fleet: vehicle-shifts a year times the
  cost of a vehicle-shift (driver and vehicle ownership).

Unit costs are public prices of December 2026 (docs/kamaz.md lists the
sources). Kilometres cost fuel, tyres and maintenance only: a driver paid by
the shift costs the same whatever the mileage, so saved kilometres never
count a driver's time. The result is a model: synthetic shifts and public
prices, not an operator's data.

Usage:
  python benchmark/effect.py
  python benchmark/effect.py --vehicles 100 --km-per-shift 40
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
# Low, base and high cost of one kilometre of an in-plant vehicle, roubles:
# fuel 15.9 / 19.5 / 25.8 per km for a KAMAZ flatbed in town and on a plant
# site (fuel norms 19.7-24.2 l/100 km, diesel 80.5-88.84 per litre), with
# tyres and maintenance on top; the low case is fuel of a lighter truck.
KM_COST = (15.0, 25.0, 35.0)
# Low, base and high cost of one vehicle-shift, roubles: a driver's 8 hours
# with social contributions (786 / 922 / 1339 per hour) plus half a working
# day of vehicle ownership (a GAZelle NEXT 2.0 thousand, a mixed fleet 4.0,
# a KAMAZ-54901 5.9 thousand per working day over 60 months).
SHIFT_COST = (7_300.0, 9_400.0, 13_700.0)
WORKING_DAYS = 247  # five-day week, production calendar 2026
SHIFTS = 2
MINUS = "\u2212"


@dataclass(frozen=True)
class Lever:
    name: str
    shares: tuple[float, ...]  # kilometres saved per day, as a share of the baseline
    freed: tuple[float, ...] = ()  # vehicles freed per day, as a share of the fleet


def levers(days: list[dict[str, Any]]) -> list[Lever]:
    def km_share(day: dict[str, Any], km: float) -> float:
        return 1.0 - km / float(day["baseline"]["distance"])

    def lead(day: dict[str, Any], minutes: int) -> float:
        row = next(r for r in day["leads"] if r["lead"] == minutes)
        return km_share(day, float(row["distance"]))

    out = [
        Lever(f"заявки за {m} мин до готовности груза", tuple(lead(d, m) for d in days))
        for m in (30, 60)
    ]
    out.append(
        Lever(
            "все заявки смены известны утром",
            tuple(km_share(d, float(d["shift_plan"]["distance"])) for d in days),
        )
    )
    out.append(
        Lever(
            "план смены утром и наименьший парк",
            tuple(km_share(d, float(d["smallest_fleet"]["distance"])) for d in days),
            tuple(
                1.0 - d["smallest_fleet"]["vehicles_owned"] / sum(d["fleet_full"].values())
                for d in days
            ),
        )
    )
    return out


def dec(x: float, places: int = 1) -> str:
    """A number as Russian text writes it: decimal comma, spaces between thousands."""
    return f"{x:,.{places}f}".replace(",", " ").replace(".", ",")


def money(x: float) -> str:
    """Millions of roubles."""
    return dec(x / 1e6)


def pct(x: float) -> str:
    return dec(100 * x)


def render(days: list[dict[str, Any]], vehicles: int, km_per_shift: float | None) -> str:
    fleet = sum(days[0]["fleet_full"].values())
    model_km = mean(float(d["baseline"]["distance"]) / fleet for d in days)
    per_shift = model_km if km_per_shift is None else km_per_shift
    shifts = vehicles * SHIFTS * WORKING_DAYS
    km_year = shifts * per_shift
    lines = [
        f"Парк {vehicles} машин, {SHIFTS} смены, {WORKING_DAYS} рабочих дня: "
        f"{dec(shifts, 0)} машино-смен и {dec(km_year / 1e6, 2)} млн км в год "
        f"({dec(per_shift)} км за машино-смену; на модельной смене {dec(model_km)}).",
        "",
        "| Что меняется | Пробег, % (худший день / среднее / лучший) "
        "| Эффект, млн ₽ в год (низкий / базовый / высокий) |",
        "| --- | --- | --- |",
    ]
    for lever in levers(days):
        low, base, high = min(lever.shares), mean(lever.shares), max(lever.shares)
        rub = [km_year * s * c for s, c in zip((low, base, high), KM_COST, strict=True)]
        km_cell = " / ".join(MINUS + pct(x) for x in (low, base, high))
        if lever.freed:
            # The model frees the same share on every day; a third of it is the cautious case.
            share = mean(lever.freed)
            for label, carry in (("как на модельной смене", 1.0), ("треть от модельной", 1 / 3)):
                fleet_rub = [shifts * share * carry * c for c in SHIFT_COST]
                total = [a + b for a, b in zip(rub, fleet_rub, strict=True)]
                lines.append(
                    f"| {lever.name}: парк {MINUS}{pct(share * carry)} % ({label}) | {km_cell} "
                    f"| {' / '.join(money(t) for t in total)} |"
                )
        else:
            lines.append(f"| {lever.name} | {km_cell} | {' / '.join(money(r) for r in rub)} |")
    lines += [
        "",
        f"Ставки: километр {' / '.join(dec(c, 0) for c in KM_COST)} ₽ (топливо, шины, ремонт), "
        f"машино-смена {' / '.join(dec(c, 0) for c in SHIFT_COST)} ₽ "
        "(водитель и владение машиной).",
        # Units for a reader's own numbers: the table is linear in both.
        f"Единицы пересчёта: 1 % пробега — "
        f"{' / '.join(money(km_year * 0.01 * c) for c in KM_COST)} млн ₽ в год; "
        f"одна машина и её водитель, высвобожденные на год, — "
        f"{' / '.join(money(SHIFTS * WORKING_DAYS * c) for c in SHIFT_COST)} млн ₽ в год.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--results", type=Path, default=ROOT / "benchmark" / "results" / "plan_ahead.json"
    )
    ap.add_argument("--vehicles", type=int, default=150, help="fleet size of the plant")
    ap.add_argument(
        "--km-per-shift",
        type=float,
        default=None,
        help="kilometres per vehicle-shift; default: the model shift's baseline",
    )
    args = ap.parse_args()
    days = json.loads(args.results.read_text(encoding="utf-8"))["days"]
    print(render(days, args.vehicles, args.km_per_shift), end="")


if __name__ == "__main__":
    main()
