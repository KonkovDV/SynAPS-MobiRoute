# From spreadsheets to a day

[Русская версия](tables.ru.md)

Dispatchers keep the day in spreadsheets: exports from 1C, Excel or their
TMS. `mobiroute vrp-import` turns three such tables (orders, vehicle types,
depots) into one `mobiroute.vrp.geo.v1` day that `vrp-solve --geo` takes, so
a pilot on a client's data starts from the files the client already has.

```bash
mobiroute vrp-import --orders examples/csv/orders.csv --vehicles examples/csv/vehicles.csv \
  --depots examples/csv/depots.csv --name csv-day --out day.geo.json --lang en
mobiroute vrp-solve --geo day.geo.json --sheets --out-dir out-day
```

```text
csv-day: 14 orders, 3 vehicle types (6 vehicles), 1 depot; dimensions: kg, m3, pallets
columns not read (orders): Комментарий
columns not read (vehicles): Примечание
columns not read (depots): Адрес
```

The example in [examples/csv](../examples/csv) is written the way Russian
Excel saves CSV: UTF-8 with a byte order mark, `;` as the delimiter, decimal
commas, Russian headers. One depot in Naberezhnye Chelny and 14 orders:
deliveries from the depot, pickup and delivery pairs (two with a ride
limit), a collection, one optional order with a penalty. Three vehicle
types: a crane truck with a 15 + 30 rest, a van for two trips, a hired
truck. The names are made up.

From Python the same is `mobiroute.vrp.tabular.to_geo`; the full reference
is the docstring of [tabular.py](../src/mobiroute/vrp/tabular.py).

## Reading a file

- **Encoding:** UTF-8 with or without a byte order mark; Windows-1251 (what
  Russian Excel saves as "CSV") when the file is not UTF-8; UTF-16 with a
  byte order mark (Excel's "Unicode text"). Anything else is refused, an
  `.xlsx` file renamed to `.csv` included.
- **Delimiter:** `;`, `,` or tab, the one under which the first rows have
  as many cells as the header, as every row of a spreadsheet does. Commas
  in header names (`Широта, град`) and decimal commas in the cells change
  that count under a wrong delimiter, not under the right one. A tie goes
  to a tab, then to `;`.
- **Header:** the first row that is not empty. Headers are compared after
  normalisation, so case, «ё» or «е», spaces, hyphens and punctuation do not
  matter: `Забор-с`, `ЗАБОР С` and `забор_с` are one header, and so are
  `Грузоподъёмность, кг` and `грузоподъемность_кг`.
- Empty rows are skipped, and an error names the row number the
  spreadsheet shows.

## Cells

- **Numbers:** `12.5` or `12,5`, thousands grouped by spaces (`1 500`,
  `1 500,5`). `1.500,5`, `1,500.5`, `12 5` and `1e3` are errors, not
  guesses: a comma is always the decimal separator. Counts (`count`,
  `trips_max`) are whole numbers, and `2,0` is refused there.
- **Times:** `08:00`, `8:00` or `08:00:00`.
- **Flags:** да/нет, yes/no, true/false, 1/0, ИСТИНА/ЛОЖЬ; empty is no.
- **Lists** (skills): items split on `|` or a comma, as in `кран \| крытый`.
- **A split rest:** its two parts joined by `+`, the first part first: `15+30`.

## What the tables mean

An order without pickup cells is loaded at the depot, one without delivery
cells is a collection, and one with neither is refused. A stop is its two
coordinates and, if given, its window, minutes and name: any of these
without both coordinates is refused rather than dropped.

The dimensions are the vehicle table's capacity columns, in their order,
unless `--dimensions` names them. Each order then needs a demand column per
dimension (`Груз, кг`, or a bare `кг`): an empty cell is 0, a missing column
is an error. Russian units name the same dimensions as English ones: `кг`
is kg, `т` is t, `м3` and `м³` are m3, `паллеты`, `палл` and `пал` are
pallets, `шт` is pcs.

An empty cell keeps the geo format's default: one vehicle of a type, the
start depot as the end depot, a shift of the whole day, a cost of 1 per km
and no fixed or hourly cost, no rest rule, one trip; a vehicle type without
a depot starts at the only depot, if there is one. A rest rule needs both
`rest_after_driving_min` and `rest_min`, and `reload_min` needs `trips_max`.
A type drives on the road profile its `profile` cell names, or on one of its
own named after the type; `speed_kmh` and `detour` describe the profile
(30 km/h and 1.3 when no row of it gives them), and two rows may not give
one profile different values.

Columns no table reads (comments, driver names, a misspelt header) are left
out and listed, so the dispatcher sees them. The day is built once by the
engine without road matrices: a day the engine would refuse is refused at
import, with the engine's code. `vrp-solve --geo` computes the road
matrices (offline, or through OSRM and Valhalla).

## Columns

The English name is the column; each Russian header in its row names the
same column. `<dim>` stands for a dimension: `Груз, кг` is `demand_kg`.

Orders, one row per order:

| Column | Russian headers | Cell |
| --- | --- | --- |
| `id` | Номер, №, Заявка, Заказ, Номер заявки, Номер заказа | order number, unique |
| `pickup_lat`, `pickup_lon` | Забор широта, Забор долгота | where the goods are loaded |
| `pickup_from`, `pickup_to` | Забор с, Забор до | the window there, `08:00` |
| `pickup_service_min` | Забор, мин | minutes of loading |
| `pickup_name` | Забор название | a name for route sheets |
| `delivery_lat`, `delivery_lon` | Доставка широта, Доставка долгота | where they are unloaded |
| `delivery_from`, `delivery_to` | Доставка с, Доставка до | the window there |
| `delivery_service_min` | Доставка, мин | minutes of unloading |
| `delivery_name` | Доставка название | |
| `demand_<dim>` | Груз <dim>, Спрос <dim>, <dim> | amount; empty is 0 |
| `skills` | Навыки, Допуски, Требования | what the vehicle must have |
| `penalty` | Штраф | price of leaving the order out; empty: it must be served |
| `max_ride_min` | Время в пути макс, мин | minutes on board, from the pickup to the delivery |

Vehicle types, one row per type:

| Column | Russian headers | Cell |
| --- | --- | --- |
| `id` | Машина, Тип | vehicle type, unique |
| `count` | Количество, Кол-во, Штук | vehicles of the type |
| `capacity_<dim>` | Вместимость <dim>, Грузоподъёмность <dim> | capacity in the dimension |
| `depot`, `end_depot` | Склад, База; Склад возврата | start and end depot |
| `shift_from`, `shift_to` | Смена с, Смена до | the shift's window |
| `max_duration_min` | Смена макс, мин | longest shift, minutes |
| `fixed_cost` | Выход, руб; Фикс, руб | price of taking one vehicle |
| `cost_per_km`, `cost_per_hour` | Руб/км, Руб/час | price of a kilometre and of an hour of work |
| `skills` | Навыки, Допуски, Оснащение | `кран \| крытый` |
| `profile` | Профиль | road profile |
| `hired` | Наёмная | a hired vehicle, a flag |
| `gross_weight_t`, `axle_load_t`, `height_m` | Масса, т; Нагрузка на ось, т; Высота, м | what zones check (road signs 3.11, 3.12, 3.13) |
| `rest_after_driving_min`, `rest_min` | Перерыв после, мин; Перерыв, мин | rest rule: minutes of driving before the rest, and the rest |
| `rest_split` | Перерыв дробление | its two parts, `15+30` |
| `trips_max`, `reload_min` | Рейсов макс; Перезагрузка, мин | trips a day and minutes to reload between them |
| `speed_kmh`, `detour` | Скорость, км/ч; Коэффициент объезда | the profile's average speed, road km per straight-line km |

Depots, one row per depot:

| Column | Russian headers | Cell |
| --- | --- | --- |
| `id` | Склад, База | depot id, as vehicles name it |
| `lat`, `lon` | Широта, Долгота | |
| `open`, `close` | Открытие, Закрытие | opening hours |
| `load_min` | Погрузка, мин | minutes of loading before a departure |
| `name` | Название | a name for route sheets |

## The client's actual routes

An actual plan is written by order numbers; the engine's own node numbers
are not needed. The first time an order appears on a route is its first
stop (the pickup, or the only stop), the second time its delivery. A van
that comes back to the depot for a second load has `"reload"` there:

```json
{
  "routes": [
    {"vehicle_type": "Фургон", "stops": ["101", "109", "102", "109"]},
    {"vehicle_type": "Грузовик КМУ", "stops": ["110", "110", "114"]}
  ],
  "unassigned": ["113"]
}
```

`mobiroute vrp-verify --geo day.geo.json --plan plan.json` checks such a
plan by the same rules, and `vrp-compare --plans client=DIR` compares the
engine's plans with it ([comparison](compare.md)). A third appearance of a
pickup-and-delivery order is `PLAN_ORDER_STOPS_EXCEEDED`, an unknown number
`PLAN_UNKNOWN_ORDER`, more returns than the vehicles of a type may make
`PLAN_RELOADS_EXCEEDED`. A plan that breaks a rule (no delivery, an order on
two vehicles) is read as it is: judging it is the verifier's job.

## Errors

Every refusal exits with status 2 and a line that starts with a code;
`<table>` is `orders`, `vehicles` or `depots` and `<n>` the row number in
the file:

- `TABLE_ENCODING`, `TABLE_MALFORMED`: the file does not read as a table;
- `TABLE_EMPTY:<table>`: no rows under the header;
- `TABLE_MISSING_COLUMN:<table>:<column>`;
- `TABLE_DUPLICATE_COLUMN`: two headers name one column (`№` and `Заявка`);
- `TABLE_MISSING_VALUE:<table>:row <n>:<column>`: an empty cell without a
  default;
- `TABLE_BAD_NUMBER`, `TABLE_BAD_TIME`, `TABLE_BAD_FLAG`, with the table,
  row and column;
- `TABLE_DUPLICATE_ID`, `TABLE_UNKNOWN_DEPOT`, `TABLE_ORDER_HAS_NO_STOP`,
  `TABLE_HALF_STOP`, `TABLE_PROFILE_CONFLICT`, `TABLE_DIMENSIONS_INVALID`;

then the engine's own (`GEO_…`, `VRP_…`).

Excel's `sep=;` first line and times written as `8.00` are not read: save
the table without them.
