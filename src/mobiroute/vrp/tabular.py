"""Orders, vehicle types and depots from spreadsheet tables (CSV).

A carrier's dispatchers keep the day in spreadsheets: exports from 1C,
Excel or their TMS. :func:`to_geo` turns three such tables into one
``mobiroute.vrp.geo.v1`` document (:mod:`mobiroute.vrp.geo`), so a pilot on
a client's data starts from the files the client already has::

    from pathlib import Path

    from mobiroute.vrp import geo, tabular

    imported = tabular.to_geo(
        Path("orders.csv"), Path("vehicles.csv"), Path("depots.csv"), name="day-1"
    )
    for table, headers in imported.ignored.items():
        print(table, "ignored:", ", ".join(headers))
    day = geo.build(imported.doc)  # source=geo.osrm_source(url) for road matrices

``examples/csv`` holds such a day in Naberezhnye Chelny, written the way
Russian Excel writes CSV.

Reading a file
--------------

:func:`read_table` takes what spreadsheets write:

* encoding: UTF-8 with or without a byte order mark; Windows-1251 (what
  Russian Excel saves as "CSV") when the file is not UTF-8; UTF-16 with a
  byte order mark (Excel's "Unicode text"). Anything else, an ``.xlsx``
  file renamed to ``.csv`` included, is refused;
* delimiter: ``;``, ``,`` or tab, the one under which the first rows have
  as many cells as the header, as every row of a spreadsheet does. Commas
  in header names (``Широта, град``) and decimal commas in the cells
  change that count under a wrong delimiter, not under the right one. A
  tie goes to a tab, then to ``;``. ``csv.Sniffer`` is not asked: it
  prefers the comma, and it reads both ``Склад;Широта, град`` over
  ``DC;55,75`` and the same table with tabs as comma-separated;
* header: the first row that is not empty. Headers are compared after
  normalisation, so case, ``ё`` or ``е``, spaces, hyphens and punctuation
  do not matter: ``Забор-с``, ``ЗАБОР С`` and ``забор_с`` are one header,
  and so are ``Грузоподъёмность, кг`` and ``грузоподъемность_кг``;
* empty rows are skipped, and every row keeps the number a spreadsheet
  shows for it (the header is row 1 when it comes first), for errors.

Cells
-----

* Numbers: ``12.5`` or ``12,5``, thousands grouped by spaces or
  non-breaking spaces (``1 500``, ``1 500,5``). ``1.500,5``, ``1,500.5``,
  ``12 5`` and ``1e3`` are errors, not guesses: a comma is always the
  decimal separator. Counts (``count``, ``trips_max``) are whole numbers,
  and ``2,0`` is refused there, as in the JSON formats.
* Times: ``08:00``, ``8:00`` or ``08:00:00``; other seconds are refused.
* Flags: ``да``/``нет``, ``yes``/``no``, ``true``/``false``, ``1``/``0``,
  ``истина``/``ложь`` (Russian Excel's own booleans); empty is no.
* Lists (skills): items split on ``|`` or ``,``: ``кран | крытый``.
* A split rest: its two parts joined by ``+``, the first part first: ``15+30``.

What the tables mean
--------------------

An order without pickup cells is loaded at the depot, one without delivery
cells is a collection, and one with neither is refused. A stop is its two
coordinates and, if given, its window, minutes and name: any of these
without both coordinates (a latitude without a longitude, a window at a
place that has no coordinates) is refused rather than dropped.

The dimensions are the vehicle table's capacity columns, in their order,
unless ``dimensions`` names them. Each order then needs a demand column per
dimension (``demand_kg``, or a bare ``kg``): an empty cell is 0, a missing
column is an error. Russian units name the same dimensions as English ones:
``кг`` is ``kg``, ``т`` is ``t``, ``м3`` and ``м³`` are ``m3``, ``паллеты``,
``паллет``, ``палл`` and ``пал`` are ``pallets``, ``шт`` is ``pcs``.

An empty cell keeps the geo format's default: one vehicle of a type, the
start depot as the end depot, a shift of the whole day, a cost of 1 per km
and no fixed or hourly cost, no rest rule, one trip; a vehicle type without
a depot starts at the only depot, if there is one. A rest rule needs both
``rest_after_driving_min`` and ``rest_min``, and ``reload_min`` needs
``trips_max``. A type drives on the road profile its ``profile`` cell
names, or on one of its own named after the type; ``speed_kmh`` and
``detour`` describe the profile (30 km/h and 1.3 when no row of it gives
them), and two rows may not give one profile different values.

Columns no table reads (comments, driver names, a misspelt header) are left
out and listed in :attr:`Imported.ignored`, so they can be shown to the
dispatcher. The document is built once with :func:`mobiroute.vrp.geo.build`,
road matrices aside: a day the engine would refuse is refused at import, with
the engine's code.

Columns
-------

The English name is the column; each Russian header in its row names the
same column. ``<dim>`` stands for a dimension: ``Груз, кг`` is ``demand_kg``.

Orders, one row per order:

======================  ================================  ==============================
column                  Russian header                    cell
======================  ================================  ==============================
id                      Номер, №, Заявка, Заказ,          order number, unique
                        Номер заявки, Номер заказа
pickup_lat              Забор широта                      where the goods are loaded
pickup_lon              Забор долгота
pickup_from             Забор с                           the window there, ``08:00``
pickup_to               Забор до
pickup_service_min      Забор, мин                        minutes of loading
pickup_name             Забор название                    a name for route sheets
delivery_lat            Доставка широта                   where they are unloaded
delivery_lon            Доставка долгота
delivery_from           Доставка с                        the window there
delivery_to             Доставка до
delivery_service_min    Доставка, мин                     minutes of unloading
delivery_name           Доставка название
demand_<dim>            Груз <dim>, Спрос <dim>, <dim>    amount; empty is 0
skills                  Навыки, Допуски, Требования       what the vehicle must have
penalty                 Штраф                             price of leaving the order
                                                          out; empty: it must be served
max_ride_min            Время в пути макс, мин            minutes on board, from the
                                                          pickup to the delivery
======================  ================================  ==============================

Vehicle types, one row per type:

======================  ================================  ==============================
column                  Russian header                    cell
======================  ================================  ==============================
id                      Машина, Тип                       vehicle type, unique
count                   Количество, Кол-во, Штук          vehicles of the type
capacity_<dim>          Вместимость <dim>,                capacity in the dimension
                        Грузоподъёмность <dim>
depot                   Склад, База                       start depot, an id of depots
end_depot               Склад возврата                    end depot
shift_from              Смена с                           the shift's window
shift_to                Смена до
max_duration_min        Смена макс, мин                   longest shift, minutes
fixed_cost              Выход, руб; Фикс, руб             price of taking one vehicle
cost_per_km             Руб/км                            price of a kilometre
cost_per_hour           Руб/час                           price of an hour of work
skills                  Навыки, Допуски, Оснащение        ``кран | крытый``
profile                 Профиль                           road profile
hired                   Наёмная                           a hired vehicle, a flag
gross_weight_t          Масса, т                          what zones of the geo
axle_load_t             Нагрузка на ось, т                format check (road signs
height_m                Высота, м                         3.11, 3.12, 3.13)
rest_after_driving_min  Перерыв после, мин                rest rule: driving before
                                                          the rest, minutes
rest_min                Перерыв, мин                      the rest, minutes
rest_split              Перерыв дробление                 its two parts, ``15+30``
trips_max               Рейсов макс                       trips a day
reload_min              Перезагрузка, мин                 minutes to reload between trips
speed_kmh               Скорость, км/ч                    the profile's average speed
detour                  Коэффициент объезда               road km per straight-line km
======================  ================================  ==============================

Depots, one row per depot:

======================  ================================  ==============================
column                  Russian header                    cell
======================  ================================  ==============================
id                      Склад, База                       depot id, as vehicles name it
lat                     Широта
lon                     Долгота
open                    Открытие                          opening time
close                   Закрытие                          closing time
load_min                Погрузка, мин                     minutes of loading before a
                                                          departure
name                    Название                          a name for route sheets
======================  ================================  ==============================

Errors
------

Every refusal is a ``ValueError`` whose message starts with a code, as
elsewhere in the engine; ``<table>`` is ``orders``, ``vehicles`` or
``depots`` and ``<n>`` the row number in the file:

* ``TABLE_ENCODING:<file name>``, ``TABLE_MALFORMED:<file name>``;
* ``TABLE_EMPTY:<table>``: no rows under the header;
* ``TABLE_MISSING_COLUMN:<table>:<column>``;
* ``TABLE_DUPLICATE_COLUMN:<table>:<column>:<headers>``: two headers name
  one column (``№`` and ``Заявка``); the headers are joined by ``|``,
  since a header may hold a comma;
* ``TABLE_MISSING_VALUE:<table>:row <n>:<column>``: an empty cell without
  a default;
* ``TABLE_BAD_NUMBER``, ``TABLE_BAD_TIME`` and ``TABLE_BAD_FLAG``, each
  followed by ``:<table>:row <n>:<column>``;
* ``TABLE_DUPLICATE_ID:<table>:<id>``;
* ``TABLE_UNKNOWN_DEPOT:vehicles:row <n>:<depot>``;
* ``TABLE_ORDER_HAS_NO_STOP:orders:row <n>``;
* ``TABLE_HALF_STOP:orders:row <n>:<pickup or delivery>``;
* ``TABLE_PROFILE_CONFLICT:vehicles:<profile>``;
* ``TABLE_DIMENSIONS_INVALID``: ``dimensions`` given as one string, which
  would split into letters, or with no name, a blank one or one twice;

then the engine's own (``GEO_...``, ``VRP_...``).
"""  # noqa: RUF002 (Russian headers: one-letter and all-confusable Cyrillic words)

from __future__ import annotations

import codecs
import csv
import io
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Any, Literal

from mobiroute.vrp import geo
from mobiroute.vrp.model import Matrix

Kind = Literal["orders", "vehicles", "depots"]

#: The delimiters a table may use, in the order they win a tie.
DELIMITERS = ("\t", ";", ",")

#: How many rows, the header included, the delimiter is chosen on.
SAMPLE_ROWS = 16

#: The road profile of a vehicle type when no row of the profile sets it.
DEFAULT_SPEED_KMH = 30
DEFAULT_DETOUR = 1.3

#: Russian headers, normalised, of every column a table reads. Each column's
#: English name is a header of it too.
ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "orders": {
        "id": ("номер", "№", "заявка", "заказ", "номер_заявки", "номер_заказа"),
        "pickup_lat": ("забор_широта",),
        "pickup_lon": ("забор_долгота",),
        "pickup_from": ("забор_с",),  # noqa: RUF001 (Cyrillic es: "from")
        "pickup_to": ("забор_до",),
        "pickup_service_min": ("забор_мин",),
        "pickup_name": ("забор_название",),
        "delivery_lat": ("доставка_широта",),
        "delivery_lon": ("доставка_долгота",),
        "delivery_from": ("доставка_с",),  # noqa: RUF001 (Cyrillic es: "from")
        "delivery_to": ("доставка_до",),
        "delivery_service_min": ("доставка_мин",),
        "delivery_name": ("доставка_название",),
        "skills": ("навыки", "допуски", "требования"),
        "penalty": ("штраф",),
        "max_ride_min": ("время_в_пути_макс_мин",),
    },
    "vehicles": {
        "id": ("машина", "тип"),
        "count": ("количество", "кол_во", "штук"),
        "depot": ("склад", "база"),
        "end_depot": ("склад_возврата",),
        "shift_from": ("смена_с",),  # noqa: RUF001 (Cyrillic es: "from")
        "shift_to": ("смена_до",),
        "max_duration_min": ("смена_макс_мин",),
        "fixed_cost": ("выход_руб", "фикс_руб"),  # noqa: RUF001 (Cyrillic abbreviation of roubles)
        "cost_per_km": ("руб_км",),  # noqa: RUF001 (Cyrillic abbreviation of roubles)
        "cost_per_hour": ("руб_час",),  # noqa: RUF001 (Cyrillic abbreviation of roubles)
        "skills": ("навыки", "допуски", "оснащение"),
        "profile": ("профиль",),
        "hired": ("наемная",),
        "gross_weight_t": ("масса_т",),
        "axle_load_t": ("нагрузка_на_ось_т",),
        "height_m": ("высота_м",),
        "rest_after_driving_min": ("перерыв_после_мин",),
        "rest_min": ("перерыв_мин",),
        "rest_split": ("перерыв_дробление",),
        "trips_max": ("рейсов_макс",),
        "reload_min": ("перезагрузка_мин",),
        "speed_kmh": ("скорость_кмч", "скорость_км_ч"),
        "detour": ("коэффициент_объезда",),
    },
    "depots": {
        "id": ("склад", "база"),
        "lat": ("широта",),
        "lon": ("долгота",),
        "open": ("открытие",),
        "close": ("закрытие",),
        "load_min": ("погрузка_мин",),
        "name": ("название",),
    },
}

#: Columns with one cell per dimension: ``груз_кг`` is ``demand_kg``.
PREFIXES: dict[str, dict[str, tuple[str, ...]]] = {
    "orders": {"demand": ("груз", "спрос")},
    "vehicles": {"capacity": ("вместимость", "грузоподъемность")},
    "depots": {},
}

#: Russian units as dimension names, so ``Груз, кг`` and ``demand_kg`` agree.
UNITS = {
    "кг": "kg",
    "т": "t",
    "м3": "m3",
    "м³": "m3",
    "паллеты": "pallets",
    "паллет": "pallets",
    "палл": "pallets",
    "пал": "pallets",
    "шт": "pcs",
}

_LOOKUP = {
    kind: {alias: column for column, aliases in table.items() for alias in (column, *aliases)}
    for kind, table in ALIASES.items()
}

#: What separates words in a header: whitespace, underscores, hyphens and
#: dashes, punctuation. ``Вместимость, кг`` and ``вместимость_кг`` are one name.
_SEPARATORS = re.compile(r"[\s_\-\u2010-\u2015,.;:()\[\]/\\]+")

#: Thousands separators Excel writes: a space, a non-breaking space, a narrow one.
_GROUPS = " \u00a0\u202f"
_NO_GROUPS = str.maketrans("", "", _GROUPS)
_WHOLE = re.compile(rf"\d{{1,3}}(?:[{_GROUPS}]\d{{3}})+|\d+")
_NUMBER = re.compile(rf"-?(?:{_WHOLE.pattern})(?:[.,]\d+)?")
_TIME = re.compile(r"(\d{1,2}):([0-5]\d)(?::(\d\d))?")

_FLAGS = {
    "да": True,
    "нет": False,
    "yes": True,
    "no": False,
    "true": True,
    "false": False,
    "истина": True,
    "ложь": False,
    "1": True,
    "0": False,
    "": False,
}

ROLES = ("pickup", "delivery")
STOP_FIELDS = ("lat", "lon", "from", "to", "service_min", "name")
REST_COLUMNS = ("rest_after_driving_min", "rest_min", "rest_split")


@dataclass(frozen=True, slots=True)
class Row:
    """One row of a table: its number in the file and its trimmed cells."""

    number: int
    cells: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Table:
    """The rows of one CSV file and the column each header names.

    ``headers`` are the header cells as written, trimmed; ``columns`` holds,
    in the same order, the English name of each known header, the
    normalised text of any other one, and ``""`` for an empty header cell.
    ``name`` says which table it is in error codes.
    """

    name: str
    headers: tuple[str, ...]
    columns: tuple[str, ...]
    rows: tuple[Row, ...]

    def index(self, column: str) -> int | None:
        """Position of ``column``, ``None`` if no header names it.

        Two headers that name one column (``№`` and ``Заявка`` both name an
        order's ``id``) are ``TABLE_DUPLICATE_COLUMN``: taking either would
        be a guess about which one the dispatcher meant.
        """
        found = [k for k, name in enumerate(self.columns) if name == column]
        if len(found) > 1:
            headers = "|".join(self.headers[k] for k in found)
            raise ValueError(f"TABLE_DUPLICATE_COLUMN:{self.name}:{column}:{headers}")
        return found[0] if found else None


@dataclass(frozen=True, slots=True)
class Imported:
    """A geo document read from three tables, and the columns it left out.

    ``ignored`` maps each table (``orders``, ``vehicles``, ``depots``) to
    the headers, as written, of the columns the document does not use: an
    export's comments and driver names, but also a misspelt header, whose
    column would otherwise vanish without a word. An unnamed column that
    holds data is listed as ``#<n>``, its position counted from 1.
    """

    doc: dict[str, Any]
    ignored: dict[str, tuple[str, ...]]


def _normal(text: str) -> str:
    """The form headers are compared in: lower case, ``ё`` without its dots, ``_`` between words."""
    lowered = text.replace("\ufeff", "").lower().replace("ё", "е")  # noqa: RUF001 (Cyrillic ie)
    return _SEPARATORS.sub("_", lowered).strip("_")


def _dimension(name: str) -> str:
    return UNITS.get(name, name)


def canonical(header: str, kind: Kind | None = None) -> str:
    """The column a header names in a table of ``kind``.

    A known header, English or Russian, gives the column's English name;
    any other header gives its normalised text, which no table reads.
    Without ``kind`` only the normalisation applies, since one Russian word
    names different columns in different tables: ``склад`` is the depot of
    a vehicle type and the id of a depot.
    """
    name = _normal(header)
    if kind is None or not name:
        return name
    if name in _LOOKUP[kind]:
        return _LOOKUP[kind][name]
    for column, prefixes in PREFIXES[kind].items():
        for prefix in (column, *prefixes):
            if name.startswith(f"{prefix}_"):
                return f"{column}_{_dimension(name[len(prefix) + 1 :])}"
    # A bare dimension (``kg``, ``кг``) is an order's demand in it.
    return _dimension(name) if kind == "orders" else name


def parse_number(text: str, where: str) -> int | float:
    """A number as a spreadsheet writes it, or ``TABLE_BAD_NUMBER:<where>``.

    ``12.5`` and ``12,5`` are 12.5, and thousands may be grouped by spaces,
    non-breaking or narrow non-breaking spaces (``1 500``, ``1 500,5``), as
    Russian Excel writes a formatted number. Nothing else is guessed:
    ``1.500,5`` and ``1,500.5`` mean different numbers in different
    countries, ``12 5`` is a typo, and ``nan`` or ``1e3`` are not what a
    dispatcher types. A cell without a fraction gives an ``int``, so the
    document reads like one written by hand.
    """
    value = text.strip()
    if not _NUMBER.fullmatch(value):
        raise ValueError(f"TABLE_BAD_NUMBER:{where}")
    plain = value.translate(_NO_GROUPS).replace(",", ".")
    return float(plain) if "." in plain else int(plain)


def _whole(text: str, where: str) -> int:
    """A count: digits only, so ``2,0`` and ``2,5`` are refused rather than rounded."""
    value = text.strip()
    if not _WHOLE.fullmatch(value):
        raise ValueError(f"TABLE_BAD_NUMBER:{where}")
    return int(value.translate(_NO_GROUPS))


def parse_time(text: str, where: str) -> str:
    """``8:00``, ``08:00`` or ``08:00:00`` as ``"08:00"``, or ``TABLE_BAD_TIME:<where>``.

    Excel writes a time cell the way its format shows it. Seconds are
    dropped only when they are ``:00``: the geo format counts whole minutes,
    and ``08:00:30`` rounded either way would move a window.
    """
    match = _TIME.fullmatch(text.strip())
    if match is None or match[3] not in (None, "00"):
        raise ValueError(f"TABLE_BAD_TIME:{where}")
    return f"{int(match[1]):02d}:{match[2]}"


def parse_flag(text: str, where: str) -> bool:
    """``да``/``нет``, ``yes``/``no``, ``true``/``false``, ``истина``/``ложь``, ``1``/``0``.

    An empty cell is no; anything else is ``TABLE_BAD_FLAG:<where>``,
    because ``может быть`` read as yes or as no would be a guess.
    """
    try:
        return _FLAGS[text.strip().lower()]
    except KeyError:
        raise ValueError(f"TABLE_BAD_FLAG:{where}") from None


def parse_list(text: str) -> list[str]:
    """Items of a list cell split on ``|`` or ``,``, trimmed, without blanks or repeats."""
    return list(dict.fromkeys(item.strip() for item in re.split(r"[|,]", text) if item.strip()))


def _split(text: str, where: str) -> list[int | float]:
    """``15+30``: the two parts of a split rest, the first part first."""
    parts = text.split("+")
    if len(parts) != 2:
        raise ValueError(f"TABLE_BAD_NUMBER:{where}")
    return [parse_number(part, where) for part in parts]


def _decode(path: Path) -> str:
    """The file's text: UTF-16 after its byte order mark, else UTF-8, else Windows-1251.

    Windows-1251 decodes almost any bytes, so a NUL in the text is what
    tells a binary file (an ``.xlsx`` renamed to ``.csv``) from a table.
    """
    data = path.read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encodings: tuple[str, ...] = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "cp1251")
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
        break
    raise ValueError(f"TABLE_ENCODING:{path.name}")


def _delimiter(text: str) -> str:
    """Tab, ``;`` or ``,``: the one under which the first rows are as wide as the header.

    Under the right delimiter every row of a spreadsheet has as many cells
    as the header. Under a wrong one the count follows whatever the cells
    hold: decimal commas in the numbers, a comma in a header such as
    ``Широта, град, WGS-84`` (more commas than semicolons). Among the first
    :data:`SAMPLE_ROWS` rows that are not empty, the delimiter with the most
    rows as wide as the header wins, provided it splits the header at all;
    then the one that splits the header into the most cells; then tab,
    ``;``, ``,`` in that order, since header names often hold a comma and
    seldom the other two.
    """

    def score(delimiter: str) -> tuple[int, int]:
        reader = csv.reader(
            io.StringIO(text, newline=""), delimiter=delimiter, skipinitialspace=True
        )
        filled = (record for record in reader if any(cell.strip() for cell in record))
        try:
            widths = [len(record) for record in islice(filled, SAMPLE_ROWS)]
        except csv.Error:  # under a wrong delimiter a quote can run past the field limit
            return -1, 0
        if not widths or widths[0] < 2:
            return -1, 0
        return widths[1:].count(widths[0]), widths[0]

    return max(DELIMITERS, key=score)  # the first of equals: the tie order


def read_table(path: Path, *, kind: Kind | None = None) -> Table:
    """A CSV file as a :class:`Table`.

    ``kind`` (``"orders"``, ``"vehicles"`` or ``"depots"``) picks the
    headers of that table, Russian ones included; without it the header
    names are only normalised (:func:`canonical`). The table is named after
    ``kind``, or after the file when there is none. Empty rows are skipped
    and every row keeps its number in the file. A file with no rows gives a
    table with no rows: whether that is an error is the caller's business.
    """
    path = Path(path)
    text = _decode(path)
    headers: tuple[str, ...] | None = None
    rows: list[Row] = []
    try:
        reader = csv.reader(
            io.StringIO(text, newline=""), delimiter=_delimiter(text), skipinitialspace=True
        )
        # One record per spreadsheet row, empty ones included, so the count
        # is the row number even when a quoted cell spans several lines.
        for number, record in enumerate(reader, start=1):
            cells = tuple(cell.strip() for cell in record)
            if not any(cells):
                continue
            if headers is None:
                headers = tuple(cell.replace("\ufeff", "").strip() for cell in cells)
            else:
                rows.append(Row(number, cells))
    except csv.Error as exc:
        raise ValueError(f"TABLE_MALFORMED:{path.name}") from exc
    headers = headers or ()
    columns = tuple(canonical(header, kind) for header in headers)
    return Table(kind or path.stem, headers, columns, tuple(rows))


@dataclass(frozen=True, slots=True)
class _Line:
    """One row of a table read by column; a missing or empty cell reads as ``""``."""

    table: str
    row: int
    cells: Mapping[str, str]

    def where(self, column: str) -> str:
        return f"{self.table}:row {self.row}:{column}"

    def text(self, column: str) -> str:
        return self.cells.get(column, "")

    def required(self, column: str) -> str:
        value = self.text(column)
        if not value:
            raise ValueError(f"TABLE_MISSING_VALUE:{self.where(column)}")
        return value

    def number(self, column: str) -> int | float | None:
        value = self.text(column)
        return parse_number(value, self.where(column)) if value else None

    def required_number(self, column: str) -> int | float:
        return parse_number(self.required(column), self.where(column))

    def whole(self, column: str) -> int | None:
        value = self.text(column)
        return _whole(value, self.where(column)) if value else None

    def time(self, column: str) -> str | None:
        value = self.text(column)
        return parse_time(value, self.where(column)) if value else None

    def flag(self, column: str) -> bool:
        return parse_flag(self.text(column), self.where(column))


def _lines(table: Table, columns: Iterable[str]) -> Iterator[_Line]:
    """The rows of ``table`` read by the given columns (those it has)."""
    at = {column: k for column in columns if (k := table.index(column)) is not None}
    for row in table.rows:
        cells = {c: row.cells[k] for c, k in at.items() if k < len(row.cells) and row.cells[k]}
        yield _Line(table.name, row.number, cells)


def _require(table: Table, columns: Iterable[str]) -> None:
    for column in columns:
        if table.index(column) is None:
            raise ValueError(f"TABLE_MISSING_COLUMN:{table.name}:{column}")


def _put(target: dict[str, Any], key: str, value: object) -> None:
    """Set ``key`` unless the cell was empty: the geo format's default then holds."""
    if value is not None and value != "" and value != []:
        target[key] = value


def _depots(table: Table) -> list[dict[str, Any]]:
    _require(table, ("id", "lat", "lon"))
    depots: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in _lines(table, ALIASES["depots"]):
        did = line.required("id")
        if did in seen:
            raise ValueError(f"TABLE_DUPLICATE_ID:depots:{did}")
        seen.add(did)
        depot: dict[str, Any] = {
            "id": did,
            "lat": line.required_number("lat"),
            "lon": line.required_number("lon"),
        }
        _put(depot, "open", line.time("open"))
        _put(depot, "close", line.time("close"))
        _put(depot, "load_min", line.number("load_min"))
        _put(depot, "name", line.text("name"))
        depots.append(depot)
    return depots


def _depot_of(line: _Line, column: str, depots: Sequence[str]) -> str | None:
    value = line.text(column)
    if value and value not in depots:
        raise ValueError(f"TABLE_UNKNOWN_DEPOT:{line.table}:row {line.row}:{value}")
    return value or None


def _rests(line: _Line) -> dict[str, Any] | None:
    if not any(line.text(column) for column in REST_COLUMNS):
        return None
    rests: dict[str, Any] = {
        "max_driving_min": line.required_number("rest_after_driving_min"),
        "duration_min": line.required_number("rest_min"),
    }
    if line.text("rest_split"):
        rests["split_min"] = _split(line.text("rest_split"), line.where("rest_split"))
    return rests


def _trips(line: _Line) -> dict[str, Any] | None:
    if not line.text("trips_max") and not line.text("reload_min"):
        return None
    trips: dict[str, Any] = {"max": _whole(line.required("trips_max"), line.where("trips_max"))}
    _put(trips, "reload_min", line.number("reload_min"))
    return trips


def _vehicles(
    table: Table, dims: Sequence[str], depots: Sequence[str]
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Vehicle types and the road profiles they drive on."""
    capacity = [f"capacity_{d}" for d in dims]
    _require(table, ("id", *capacity))
    types: list[dict[str, Any]] = []
    seen: set[str] = set()
    given: dict[str, dict[str, int | float]] = {}  # profile -> speed_kmh, detour set by a row
    for line in _lines(table, (*ALIASES["vehicles"], *capacity)):
        vid = line.required("id")
        if vid in seen:
            raise ValueError(f"TABLE_DUPLICATE_ID:vehicles:{vid}")
        seen.add(vid)
        vt: dict[str, Any] = {"id": vid}
        _put(vt, "count", line.whole("count"))
        vt["capacity"] = [line.required_number(column) for column in capacity]
        for key in ("gross_weight_t", "axle_load_t", "height_m"):
            _put(vt, key, line.number(key))
        start = _depot_of(line, "depot", depots)
        if start is None:
            # One depot is where every vehicle starts; with several, a guess.
            start = depots[0] if len(depots) == 1 else line.required("depot")
        vt["depot"] = start
        _put(vt, "end_depot", _depot_of(line, "end_depot", depots))
        shift_from, shift_to = line.time("shift_from"), line.time("shift_to")
        if shift_from or shift_to:
            vt["shift"] = [shift_from or "00:00", shift_to or "24:00"]
        for key in ("max_duration_min", "fixed_cost", "cost_per_km", "cost_per_hour"):
            _put(vt, key, line.number(key))
        _put(vt, "skills", parse_list(line.text("skills")))
        profile = line.text("profile") or vid
        vt["profile"] = profile
        if line.flag("hired"):
            vt["hired"] = True
        _put(vt, "rests", _rests(line))
        _put(vt, "trips", _trips(line))
        types.append(vt)
        values = given.setdefault(profile, {})
        for key in ("speed_kmh", "detour"):
            value = line.number(key)
            if value is None:
                continue  # an empty cell agrees with any row of the profile
            if values.get(key, value) != value:
                raise ValueError(f"TABLE_PROFILE_CONFLICT:vehicles:{profile}")
            values[key] = value
    profiles = {
        name: {
            "speed_kmh": values.get("speed_kmh", DEFAULT_SPEED_KMH),
            "detour": values.get("detour", DEFAULT_DETOUR),
        }
        for name, values in given.items()
    }
    return types, profiles


def _stop(line: _Line, role: str) -> dict[str, Any] | None:
    """A pickup or delivery: its coordinates and, if given, window, minutes and name."""
    filled = [field for field in STOP_FIELDS if line.text(f"{role}_{field}")]
    if not filled:
        return None
    if "lat" not in filled or "lon" not in filled:
        raise ValueError(f"TABLE_HALF_STOP:orders:row {line.row}:{role}")
    stop: dict[str, Any] = {
        "lat": line.required_number(f"{role}_lat"),
        "lon": line.required_number(f"{role}_lon"),
    }
    _put(stop, "from", line.time(f"{role}_from"))
    _put(stop, "to", line.time(f"{role}_to"))
    _put(stop, "service_min", line.number(f"{role}_service_min"))
    _put(stop, "name", line.text(f"{role}_name"))
    return stop


def _demand_column(table: Table, dim: str) -> str:
    """``demand_<dim>``, or a bare ``<dim>``; a table with both says one thing twice."""
    named, bare = table.index(f"demand_{dim}"), table.index(dim)
    if named is not None and bare is not None:
        headers = f"{table.headers[named]}|{table.headers[bare]}"
        raise ValueError(f"TABLE_DUPLICATE_COLUMN:orders:demand_{dim}:{headers}")
    if named is None and bare is None:
        raise ValueError(f"TABLE_MISSING_COLUMN:orders:demand_{dim}")
    return dim if named is None else f"demand_{dim}"


def _orders(table: Table, dims: Sequence[str]) -> list[dict[str, Any]]:
    _require(table, ("id",))
    for role in ROLES:
        lat, lon = table.index(f"{role}_lat"), table.index(f"{role}_lon")
        if (lat is None) != (lon is None):
            missing = f"{role}_lat" if lat is None else f"{role}_lon"
            raise ValueError(f"TABLE_MISSING_COLUMN:orders:{missing}")
    if all(table.index(f"{role}_lat") is None for role in ROLES):
        raise ValueError("TABLE_MISSING_COLUMN:orders:delivery_lat")
    demand = [_demand_column(table, d) for d in dims]
    orders: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in _lines(table, (*ALIASES["orders"], *demand)):
        oid = line.required("id")
        if oid in seen:
            raise ValueError(f"TABLE_DUPLICATE_ID:orders:{oid}")
        seen.add(oid)
        order: dict[str, Any] = {"id": oid}
        for role in ROLES:
            _put(order, role, _stop(line, role))
        if not any(role in order for role in ROLES):
            raise ValueError(f"TABLE_ORDER_HAS_NO_STOP:orders:row {line.row}")
        order["demand"] = [0 if (q := line.number(column)) is None else q for column in demand]
        _put(order, "skills", parse_list(line.text("skills")))
        _put(order, "penalty", line.number("penalty"))
        _put(order, "max_ride_min", line.number("max_ride_min"))
        orders.append(order)
    return orders


def _dimensions(vehicles: Table, given: Sequence[str] | None) -> tuple[str, ...]:
    if given is not None:
        # A string is a sequence of letters; ``kg`` and ``кг`` are one name twice.
        dims = () if isinstance(given, str) else tuple(_dimension(_normal(d)) for d in given)
        if not dims or not all(dims) or len(set(dims)) != len(dims):
            raise ValueError("TABLE_DIMENSIONS_INVALID")
        return dims
    found = [c.removeprefix("capacity_") for c in vehicles.columns if c.startswith("capacity_")]
    if not found:
        raise ValueError("TABLE_MISSING_COLUMN:vehicles:capacity_<dim>")
    return tuple(dict.fromkeys(found))


def _unused(table: Table, used: frozenset[str]) -> tuple[str, ...]:
    """Headers of the columns no part of the document came from; ``#<n>`` if unnamed."""
    width = max([len(table.headers), *(len(row.cells) for row in table.rows)])
    unused: list[str] = []
    for k in range(width):
        if k < len(table.columns) and table.columns[k] in used:
            continue
        header = table.headers[k] if k < len(table.headers) else ""
        if header:
            unused.append(header)
        elif any(k < len(row.cells) and row.cells[k] for row in table.rows):
            unused.append(f"#{k + 1}")
    return tuple(unused)


def _without_roads(
    points: Sequence[tuple[float, float]], profile: Mapping[str, Any]
) -> tuple[Matrix, Matrix]:
    """Zero matrices, after the offline source's own checks of the profile.

    The converter builds the instance only for the engine's refusals. Road
    minutes and kilometres would be a pass over every pair of places for
    every profile, and each vehicle type may have a profile of its own;
    the caller builds the matrices it wants from the document afterwards.
    """
    geo.haversine_matrices((), profile)  # GEO_PROFILE_INVALID for a speed of 0, a detour of 0.5
    row = (0.0,) * len(points)
    zeros = (row,) * len(points)
    return zeros, zeros


def to_geo(
    orders: Path,
    vehicles: Path,
    depots: Path,
    *,
    name: str,
    dimensions: Sequence[str] | None = None,
    currency: str = "RUB",
) -> Imported:
    """A ``mobiroute.vrp.geo.v1`` document from orders, vehicle and depot tables.

    ``name`` names the day and ``currency`` labels costs on route sheets.
    ``dimensions`` picks the capacity dimensions and their order (normalised
    like headers, so ``кг`` is ``kg``); by default they are the capacity
    columns of the vehicle table. Before it is returned the document is
    built once with :func:`mobiroute.vrp.geo.build`, so a day the engine
    would refuse is refused here, with the engine's code. That build leaves
    out the road matrices (they are all zero): the caller computes them for
    the router it uses.
    """
    tables = (
        read_table(orders, kind="orders"),
        read_table(vehicles, kind="vehicles"),
        read_table(depots, kind="depots"),
    )
    for table in tables:
        if not table.rows:
            raise ValueError(f"TABLE_EMPTY:{table.name}")
    order_table, vehicle_table, depot_table = tables
    dims = _dimensions(vehicle_table, dimensions)
    depot_list = _depots(depot_table)
    types, profiles = _vehicles(vehicle_table, dims, [d["id"] for d in depot_list])
    doc: dict[str, Any] = {
        "format": geo.FORMAT,
        "name": name,
        "currency": currency,
        "dimensions": list(dims),
        "depots": depot_list,
        "orders": _orders(order_table, dims),
        "vehicle_types": types,
        "profiles": profiles,
    }
    geo.build(doc, source=_without_roads)
    used = {
        "orders": {*ALIASES["orders"], *dims, *(f"demand_{d}" for d in dims)},
        "vehicles": {*ALIASES["vehicles"], *(f"capacity_{d}" for d in dims)},
        "depots": set(ALIASES["depots"]),
    }
    ignored = {table.name: _unused(table, frozenset(used[table.name])) for table in tables}
    return Imported(doc, ignored)
