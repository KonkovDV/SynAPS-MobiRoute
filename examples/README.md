# Examples

Every file here is synthetic. None of them describes a real company, its
customers, passengers or orders.

## Cargo VRP in coordinates

| File | What |
| --- | --- |
| [transfer.json](transfer.json), [transfer-plan.json](transfer-plan.json) | the example from the README: one truck, one transfer, and a plan that has no legal schedule; `mobiroute vrp-verify --instance examples/transfer.json --plan examples/transfer-plan.json` prints its certificate and exits 2 |
| [chelny-day.geo.json](chelny-day.geo.json) | a delivery day in Naberezhnye Chelny, format `mobiroute.vrp.geo.v1`: one warehouse, three suppliers, 45 orders (deliveries from the warehouse and supplier-to-customer transfers) in morning, midday and afternoon slots; own and hired vans and trucks, the 4.5 h / 45 min rest rule, two trips for own vans |
| [make_chelny_day.py](make_chelny_day.py) | the generator of that file: points uniformly at random inside the city's bounding box, names marked "условн." (notional), seed 1 |

```bash
python examples/make_chelny_day.py --seed 1 --orders 45     # rewrites chelny-day.geo.json
mobiroute vrp-solve --geo examples/chelny-day.geo.json --sheets --out-dir out-chelny
mobiroute vrp-solve --geo examples/chelny-day.geo.json --osrm http://localhost:5000 --sheets --out-dir out-osrm
```

The format is described in [docs/cargo-vrp.md](../docs/cargo-vrp.md) and in
the docstring of `mobiroute.vrp.geo`. A test checks that the file is exactly
what the generator writes, so edit the generator, not the JSON.

To try it on real roads, start an OSRM server on an OpenStreetMap extract of
the region (see the [OSRM backend documentation](https://github.com/Project-OSRM/osrm-backend))
and pass its URL with `--osrm`. The coordinates of the orders are then sent to
that server and nowhere else.

## Tables from 1C and Excel

| File | What |
| --- | --- |
| [csv/orders.csv](csv/orders.csv), [csv/vehicles.csv](csv/vehicles.csv), [csv/depots.csv](csv/depots.csv) | a delivery day of 14 orders as an accounting system exports it: Russian headers, semicolons, decimal commas, spaces between thousands; three vehicle types, one with the 4.5 h / 45 min rest rule, one with two trips; places marked "условн." (notional) |

```bash
mobiroute vrp-import --orders examples/csv/orders.csv --vehicles examples/csv/vehicles.csv --depots examples/csv/depots.csv --out out-csv/day.geo.json
mobiroute vrp-solve --geo out-csv/day.geo.json --solver auto --sheets --out-dir out-csv
```

The column names, cell formats and the plan written by order numbers are
described in [docs/tables.md](../docs/tables.md).

## Paratransit kernel

Fixtures of the DARP kernel ([docs/darp-kernel.md](../docs/darp-kernel.md)),
schema `mobiroute.problem.v1`, synthetic Moscow-zone days with seed 42:

| File | Scenario |
| --- | --- |
| [tiny_day.json](tiny_day.json) | 20 requests, 5 vehicles |
| [wheelchair_day.json](wheelchair_day.json) | 40 requests, a high share of wheelchair users |
| [medical_priority_day.json](medical_priority_day.json) | 30 requests with medical priorities |
| [disruption_day.json](disruption_day.json) | 20 requests and a mid-day disruption |
| [fairness_stress_day.json](fairness_stress_day.json) | 40 requests that stress the fairness metrics |

They were written by an earlier version of `mobiroute generate` and are kept
as fixed inputs for the tests; `mobiroute generate --mode <mode> --seed 42`
writes current days of the same kinds.
