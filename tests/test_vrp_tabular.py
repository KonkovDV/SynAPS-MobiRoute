"""Spreadsheet tables in: orders, vehicle types and depots as dispatchers keep them.

The example day in ``examples/csv`` is written the way Russian Excel writes
CSV: semicolons, decimal commas, Russian headers, a byte order mark. The same
day with English headers, commas and decimal points, or saved in
Windows-1251, gives the same document, and that document is a day the engine
solves and the verifier passes. Every refusal has a code, and the code of a
bad cell names the row a spreadsheet shows for it.
"""

from __future__ import annotations

import codecs
import csv
import io
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from mobiroute.vrp import geo, tabular
from mobiroute.vrp.alns import AlnsConfig, solve
from mobiroute.vrp.model import BreakRule
from mobiroute.vrp.verify import verify

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "csv"
TABLES: tuple[tabular.Kind, ...] = ("orders", "vehicles", "depots")

#: What Russian Excel puts between thousands, and the narrow kind some systems use.
NBSP, NARROW_NBSP = chr(0x00A0), chr(0x202F)

#: The columns of the example files in file order, by their English names. The
#: last one of each table is read by no table; it is named as an English export would.
ENGLISH = {
    "orders": (
        "id", "pickup_name", "pickup_lat", "pickup_lon", "pickup_from", "pickup_to",
        "pickup_service_min", "delivery_name", "delivery_lat", "delivery_lon", "delivery_from",
        "delivery_to", "delivery_service_min", "demand_kg", "demand_m3", "demand_pallets",
        "skills", "penalty", "max_ride_min", "comment",
    ),
    "vehicles": (
        "id", "count", "capacity_kg", "capacity_m3", "capacity_pallets", "depot", "shift_from",
        "shift_to", "max_duration_min", "fixed_cost", "cost_per_km", "cost_per_hour", "skills",
        "profile", "hired", "gross_weight_t", "axle_load_t", "height_m",
        "rest_after_driving_min", "rest_min", "rest_split", "trips_max", "reload_min",
        "speed_kmh", "detour", "note",
    ),
    "depots": ("id", "name", "lat", "lon", "open", "close", "load_min", "address"),
}  # fmt: skip


def _convert(folder: Path, **options: Any) -> tabular.Imported:
    paths = (folder / f"{table}.csv" for table in TABLES)
    return tabular.to_geo(*paths, name="chelny-csv", **options)


# -- the example day -------------------------------------------------------------


def test_every_header_of_the_example_names_its_column() -> None:
    for table in TABLES:
        columns = tabular.read_table(EXAMPLE / f"{table}.csv", kind=table).columns
        assert columns[:-1] == ENGLISH[table][:-1]


def test_the_example_day_converts_and_every_mandatory_order_is_served() -> None:
    imported = _convert(EXAMPLE)
    doc = imported.doc
    assert doc["dimensions"] == ["kg", "m3", "pallets"] and doc["currency"] == "RUB"
    assert [len(doc[key]) for key in ("depots", "orders", "vehicle_types")] == [1, 14, 3]
    assert imported.ignored == {
        "orders": ("Комментарий",),
        "vehicles": ("Примечание",),
        "depots": ("Адрес",),
    }
    # Drops from the depot, pickup-delivery pairs and a collection back to the depot.
    shapes = {("pickup" in order, "delivery" in order) for order in doc["orders"]}
    assert shapes == {(False, True), (True, True), (True, False)}
    skills = {skill for order in doc["orders"] for skill in order.get("skills", [])}
    assert skills == {"кран", "крытый", "гидроборт"}
    hired = [vt for vt in doc["vehicle_types"] if vt.get("hired")]
    own = [vt for vt in doc["vehicle_types"] if not vt.get("hired")]
    assert len(hired) == 1 and hired[0]["fixed_cost"] > max(vt["fixed_cost"] for vt in own)
    assert [vt["rests"] for vt in doc["vehicle_types"] if "rests" in vt] == [
        {"max_driving_min": 270, "duration_min": 45, "split_min": [15, 30]}
    ]
    built = geo.build(doc)
    result = solve(built.instance, AlnsConfig(iterations=300, seed=1))
    verdict = verify(built.instance, result.solution)
    assert verdict.feasible and verdict.complete, verdict.violations
    assert {order["id"] for order in doc["orders"] if "penalty" not in order} <= set(verdict.served)


def test_the_example_files_are_synthetic_and_in_the_russian_excel_dialect() -> None:
    for table in TABLES:
        raw = (EXAMPLE / f"{table}.csv").read_bytes()
        assert raw.startswith(codecs.BOM_UTF8)
        header, first = raw.decode("utf-8-sig").splitlines()[:2]
        assert header.count(";") == first.count(";")
        assert any(0x400 <= ord(char) <= 0x4FF for char in header)  # Russian headers
    assert re.search(r";\d+,\d+;", (EXAMPLE / "orders.csv").read_text("utf-8-sig"))
    doc = _convert(EXAMPLE).doc
    stops = [order.get(role) for order in doc["orders"] for role in ("pickup", "delivery")]
    places = [*doc["depots"], *(stop for stop in stops if stop is not None)]
    assert all("(условн.)" in place["name"] for place in places)
    assert all(55.68 <= p["lat"] <= 55.78 and 52.28 <= p["lon"] <= 52.56 for p in places)


def _english_cell(cell: str) -> str:
    """A cell as an English export writes it: a decimal point, no grouping, yes and no."""
    if re.fullmatch(r"\d{1,3}(?: \d{3})+(?:,\d+)?|\d+,\d+", cell):
        return cell.replace(" ", "").replace(",", ".")
    return {"да": "yes", "нет": "no"}.get(cell, cell)


def test_english_headers_commas_and_decimal_points_give_the_same_document(
    tmp_path: Path,
) -> None:
    for table in TABLES:
        text = (EXAMPLE / f"{table}.csv").read_text("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text), delimiter=";"))
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(ENGLISH[table])
        writer.writerows([_english_cell(cell) for cell in row] for row in rows[1:])
        (tmp_path / f"{table}.csv").write_text(out.getvalue(), encoding="utf-8")
    text = (tmp_path / "vehicles.csv").read_text("utf-8")
    assert text.startswith("id,count,capacity_kg,") and ",yes," in text
    assert '"крытый, гидроборт"' in text and ",1.35," in text
    english, russian = _convert(tmp_path), _convert(EXAMPLE)
    assert json.dumps(english.doc, ensure_ascii=False) == json.dumps(
        russian.doc, ensure_ascii=False
    )
    assert english.ignored == {
        "orders": ("comment",),
        "vehicles": ("note",),
        "depots": ("address",),
    }


def test_windows_1251_with_crlf_line_ends_reads_like_utf8(tmp_path: Path) -> None:
    for table in TABLES:
        text = (EXAMPLE / f"{table}.csv").read_text("utf-8-sig")
        (tmp_path / f"{table}.csv").write_bytes(text.replace("\n", "\r\n").encode("cp1251"))
    with pytest.raises(UnicodeDecodeError):
        (tmp_path / "orders.csv").read_bytes().decode("utf-8")
    assert _convert(tmp_path).doc == _convert(EXAMPLE).doc


def test_excel_unicode_text_in_utf16_with_tabs_is_read(tmp_path: Path) -> None:
    text = (EXAMPLE / "depots.csv").read_text("utf-8-sig").replace(";", "\t")
    path = tmp_path / "depots.txt"
    path.write_bytes(codecs.BOM_UTF16_LE + text.encode("utf-16-le"))
    assert tabular.read_table(path, kind="depots") == tabular.read_table(
        EXAMPLE / "depots.csv", kind="depots"
    )


@pytest.mark.parametrize(
    "data",
    [b"id;lat\n\x98\x98;55\n", b"PK\x03\x04\x14\x00\x06\x00\x08\x00"],
    ids=["neither-utf8-nor-1251", "xlsx-renamed"],
)
def test_a_file_in_no_known_encoding_is_refused(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / "orders.csv"
    path.write_bytes(data)
    with pytest.raises(ValueError, match=r"^TABLE_ENCODING:orders\.csv$"):
        tabular.read_table(path)


# -- reading a table -------------------------------------------------------------


@pytest.mark.parametrize("delimiter", [";", "\t"])
def test_commas_in_names_and_decimal_commas_do_not_pass_for_the_delimiter(
    tmp_path: Path, delimiter: str
) -> None:
    # csv.Sniffer reads both files as comma-separated.
    path = tmp_path / "depots.csv"
    lines = [["Склад", "Широта, град", "Долгота, град"], ["DC", "55,75", "52,40"]]
    path.write_text("".join(delimiter.join(line) + "\n" for line in lines), encoding="utf-8")
    table = tabular.read_table(path)
    assert table.name == "depots"
    assert table.columns == ("склад", "широта_град", "долгота_град")
    assert table.rows == (tabular.Row(2, ("DC", "55,75", "52,40")),)


def test_a_header_with_more_commas_than_semicolons_is_split_on_semicolons(
    tmp_path: Path,
) -> None:
    # Split on commas the header has five cells and each row three: no row agrees.
    path = tmp_path / "depots.csv"
    path.write_text(
        "Склад;Название;Широта, град, WGS-84;Долгота, град, WGS-84\n"
        "DC;Центральный;55,756;52,487\n"
        "DC2;Северный;55,79;52,41\n",
        encoding="utf-8",
    )
    table = tabular.read_table(path, kind="depots")
    assert table.headers[2:] == ("Широта, град, WGS-84", "Долгота, град, WGS-84")
    assert [row.cells for row in table.rows] == [
        ("DC", "Центральный", "55,756", "52,487"),
        ("DC2", "Северный", "55,79", "52,41"),
    ]


def test_a_row_keeps_its_spreadsheet_number(tmp_path: Path) -> None:
    path = tmp_path / "orders.csv"
    path.write_text(
        '\nid;delivery_lat;delivery_lon;note\nA;55,76;52,41;"two\nlines"\n;;;\n\nB;55,77;52,42;\n',
        encoding="utf-8",
    )
    table = tabular.read_table(path, kind="orders")
    assert [row.number for row in table.rows] == [3, 6]  # the header is row 2 here
    assert table.rows[0].cells[3] == "two\nlines"


@pytest.mark.parametrize(
    ("header", "kind", "column"),
    [
        ("  забор-Широта ", "orders", "pickup_lat"),
        ("ДОСТАВКА  ДОЛГОТА", "orders", "delivery_lon"),
        ("Время в пути макс., мин", "orders", "max_ride_min"),
        ("Спрос паллеты", "orders", "demand_pallets"),
        ("Груз (м³)", "orders", "demand_m3"),
        ("кг", "orders", "kg"),
        ("Грузоподъёмность, кг", "vehicles", "capacity_kg"),
        ("Кол-во", "vehicles", "count"),
        ("Склад", "vehicles", "depot"),
        ("Склад", "depots", "id"),
        ("Скорость, км/ч", "vehicles", "speed_kmh"),
        ("Наёмная", "vehicles", "hired"),
        ("pickup_lat", "orders", "pickup_lat"),
        ("Комментарий", "orders", "комментарий"),
        ("Склад", None, "склад"),
        ("", "orders", ""),
    ],
)
def test_headers_are_compared_after_normalisation(
    header: str, kind: tabular.Kind | None, column: str
) -> None:
    assert tabular.canonical(header, kind) == column


def test_no_header_names_two_columns_of_one_table() -> None:
    for kind, columns in tabular.ALIASES.items():
        names = [name for column, aliases in columns.items() for name in (column, *aliases)]
        assert len(names) == len(set(names)), kind


# -- cells -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("12,5", 12.5),
        ("12.5", 12.5),
        ("1 500", 1500),
        ("1 500,5", 1500.5),
        (f"1{NBSP}500", 1500),
        (f"1{NBSP}500,5", 1500.5),
        (f"1{NARROW_NBSP}234{NARROW_NBSP}567,25", 1234567.25),
        (f" 7{NBSP}", 7),
        ("-52,25", -52.25),
        ("0,125", 0.125),
    ],
)
def test_numbers_as_spreadsheets_write_them(text: str, value: float) -> None:
    parsed = tabular.parse_number(text, "orders:row 2:demand_kg")
    assert parsed == value and type(parsed) is type(value)


@pytest.mark.parametrize(
    "text",
    ["1.500,5", "1,500.5", "12 5", "1 50", "15 00", "1,", ",5", "--1", "+5", "1e3", "nan",
     "inf", "", "12,5 кг", "1 500 ,5", "abc"],
)  # fmt: skip
def test_other_numbers_are_refused_not_guessed(text: str) -> None:
    with pytest.raises(ValueError, match=r"^TABLE_BAD_NUMBER:orders:row 2:demand_kg$"):
        tabular.parse_number(text, "orders:row 2:demand_kg")


@pytest.mark.parametrize(
    ("text", "clock"),
    [("8:00", "08:00"), ("08:00", "08:00"), ("08:00:00", "08:00"), (" 17:45 ", "17:45"),
     ("24:00", "24:00")],
)  # fmt: skip
def test_times_become_hours_and_minutes(text: str, clock: str) -> None:
    assert tabular.parse_time(text, "vehicles:row 3:shift_from") == clock


@pytest.mark.parametrize(
    "text",
    ["08:00:30", "8.00", "8-00", "0800", "8:0", "8:60", "13.12.2026 08:00", "8:00 AM", "0,333",
     ""],
)  # fmt: skip
def test_other_times_are_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r"^TABLE_BAD_TIME:vehicles:row 3:shift_from$"):
        tabular.parse_time(text, "vehicles:row 3:shift_from")


@pytest.mark.parametrize(
    ("text", "flag"),
    [("ДА", True), ("нет", False), ("YES", True), ("no", False), ("True", True),
     ("false", False), ("ИСТИНА", True), ("ложь", False), ("1", True), ("0", False),
     ("", False), (" да ", True)],
)  # fmt: skip
def test_flags_in_both_languages(text: str, flag: bool) -> None:
    assert tabular.parse_flag(text, "vehicles:row 2:hired") is flag


@pytest.mark.parametrize("text", ["может быть", "2", "y", "+"])
def test_other_flags_are_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r"^TABLE_BAD_FLAG:vehicles:row 2:hired$"):
        tabular.parse_flag(text, "vehicles:row 2:hired")


def test_list_cells_split_on_bars_and_commas() -> None:
    assert tabular.parse_list("кран | крытый, ADR,, кран ") == ["кран", "крытый", "ADR"]
    assert tabular.parse_list("  ") == []


# -- what the tables mean --------------------------------------------------------

ORDERS = "id;delivery_lat;delivery_lon;demand_kg\nA;55,76;52,41;100\n"
VEHICLES = "id;capacity_kg;depot\nvan;1000;DC\n"
DEPOTS = "id;lat;lon\nDC;55,75;52,40\n"


def _tiny(tmp_path: Path, **tables: str) -> tabular.Imported:
    """One depot, one van and one drop, with some of the three tables replaced."""
    for table, text in (
        {"orders": ORDERS, "vehicles": VEHICLES, "depots": DEPOTS} | tables
    ).items():
        (tmp_path / f"{table}.csv").write_text(text, encoding="utf-8")
    return tabular.to_geo(*(tmp_path / f"{table}.csv" for table in TABLES), name="tiny")


def test_the_tiny_day_is_one_drop_from_the_depot(tmp_path: Path) -> None:
    imported = _tiny(tmp_path)
    assert imported.doc["orders"] == [
        {"id": "A", "delivery": {"lat": 55.76, "lon": 52.41}, "demand": [100]}
    ]
    assert imported.ignored == {"orders": (), "vehicles": (), "depots": ()}
    request = geo.build(imported.doc).instance.requests[0]
    assert (request.pickup, request.delivery, request.penalty) == (None, 1, None)


def test_a_split_rest_reaches_the_model(tmp_path: Path) -> None:
    for split in ("15+30", " 15 + 30 ", "15,0+30"):
        vehicles = (
            "id;capacity_kg;depot;rest_after_driving_min;rest_min;rest_split\n"
            f"van;1000;DC;270;45;{split}\n"
        )
        doc = _tiny(tmp_path, vehicles=vehicles).doc
        rests = {"max_driving_min": 270, "duration_min": 45, "split_min": [15, 30]}
        assert doc["vehicle_types"][0]["rests"] == rests
        assert geo.build(doc).instance.vehicle_types[0].breaks == BreakRule(270.0, 45.0, (15, 30))


def test_empty_cells_keep_the_formats_defaults_and_profiles_are_shared(tmp_path: Path) -> None:
    vehicles = (
        "id;count;capacity_kg;depot;shift_from;shift_to;profile;speed_kmh;detour;hired\n"
        "big;;5000;;07:30;;truck;25;;\n"
        "big-hired;3;5000;DC;;;truck;;1,4;yes\n"
        "van;1;1000;;;;;;;\n"
    )
    imported = _tiny(tmp_path, vehicles=vehicles)
    big, hired, van = imported.doc["vehicle_types"]
    assert big == {
        "id": "big",
        "capacity": [5000],
        "depot": "DC",  # the only depot
        "shift": ["07:30", "24:00"],
        "profile": "truck",
    }
    assert hired["hired"] is True and hired["count"] == 3 and "shift" not in hired
    assert van["profile"] == "van" and "hired" not in van
    # Each row of "truck" gives one value; an empty cell agrees with any.
    assert imported.doc["profiles"] == {
        "truck": {"speed_kmh": 25, "detour": 1.4},
        "van": {"speed_kmh": 30, "detour": 1.3},
    }
    inst = geo.build(imported.doc).instance
    assert [vt.count for vt in inst.vehicle_types] == [1, 3, 1]
    assert inst.vehicle_types[0].cost_per_distance == 1.0  # the geo format's default


def test_named_dimensions_pick_columns_and_leave_the_rest_unread() -> None:
    imported = _convert(EXAMPLE, dimensions=["КГ"])
    assert imported.doc["dimensions"] == ["kg"]
    assert all(len(order["demand"]) == 1 for order in imported.doc["orders"])
    assert imported.ignored["orders"] == ("Груз, м3", "Груз, паллеты", "Комментарий")
    assert imported.ignored["vehicles"] == ("Вместимость, м3", "Вместимость, паллеты", "Примечание")


@pytest.mark.parametrize("dimensions", ["kg", [], ["kg", " "], ["kg", "кг"]])
def test_named_dimensions_are_a_list_of_distinct_names(dimensions: Sequence[str]) -> None:
    # One string would be read letter by letter; kg and кг are one name twice.
    with pytest.raises(ValueError, match=r"^TABLE_DIMENSIONS_INVALID$"):
        _convert(EXAMPLE, dimensions=dimensions)


def test_a_bare_dimension_column_is_the_demand_in_it(tmp_path: Path) -> None:
    orders = "id;delivery_lat;delivery_lon;кг\nA;55,76;52,41;1 500,5\n"
    assert _tiny(tmp_path, orders=orders).doc["orders"][0]["demand"] == [1500.5]


def test_unread_columns_are_listed_by_their_headers(tmp_path: Path) -> None:
    imported = _tiny(
        tmp_path,
        depots="id;lat;lon;Адрес;;\nDC;55,75;52,40;промзона;;x\n",
        vehicles=VEHICLES.replace("DC\n", "DC;spare\n"),
    )
    # An unnamed column with data is listed by position; an empty one is not.
    assert imported.ignored == {"orders": (), "vehicles": ("#4",), "depots": ("Адрес", "#6")}


REFUSALS = [
    ({"orders": "id;delivery_lat;delivery_lon;demand_kg\n\n"}, "TABLE_EMPTY:orders"),
    ({"depots": ""}, "TABLE_EMPTY:depots"),
    ({"orders": ORDERS.replace("id;", "code;")}, "TABLE_MISSING_COLUMN:orders:id"),
    (
        {"orders": "id;delivery_lat;delivery_lon\nA;55,76;52,41\n"},
        "TABLE_MISSING_COLUMN:orders:demand_kg",
    ),
    (
        {"orders": "id;delivery_lat;demand_kg\nA;55,76;100\n"},
        "TABLE_MISSING_COLUMN:orders:delivery_lon",
    ),
    ({"orders": "id;demand_kg\nA;100\n"}, "TABLE_MISSING_COLUMN:orders:delivery_lat"),
    ({"vehicles": "id;depot\nvan;DC\n"}, "TABLE_MISSING_COLUMN:vehicles:capacity_<dim>"),
    ({"depots": "id;lat\nDC;55,75\n"}, "TABLE_MISSING_COLUMN:depots:lon"),
    (
        {"orders": "№;Заявка;delivery_lat;delivery_lon;demand_kg\n1;A;55,76;52,41;100\n"},
        "TABLE_DUPLICATE_COLUMN:orders:id:№|Заявка",
    ),
    (
        {"orders": "id;delivery_lat;delivery_lon;demand_kg;kg\nA;55,76;52,41;100;100\n"},
        "TABLE_DUPLICATE_COLUMN:orders:demand_kg:demand_kg|kg",
    ),
    (
        {"vehicles": "id;Грузоподъёмность, кг;Вместимость, кг;depot\nvan;1000;1000;DC\n"},
        "TABLE_DUPLICATE_COLUMN:vehicles:capacity_kg:Грузоподъёмность, кг|Вместимость, кг",
    ),
    (
        {"orders": ORDERS + "\nB;55,77;52,42;5\n\n;;;\nC;55,78;52,43;1.500,5\n"},
        "TABLE_BAD_NUMBER:orders:row 7:demand_kg",
    ),
    (
        {"vehicles": "id;count;capacity_kg;depot\nvan;2,0;1000;DC\n"},
        "TABLE_BAD_NUMBER:vehicles:row 2:count",
    ),
    (
        {
            "vehicles": "id;capacity_kg;depot;rest_after_driving_min;rest_min;rest_split\n"
            "van;1000;DC;270;45;15/30\n"
        },
        "TABLE_BAD_NUMBER:vehicles:row 2:rest_split",
    ),
    (
        {"vehicles": "id;capacity_kg;depot;shift_from\nvan;1000;DC;8.00\n"},
        "TABLE_BAD_TIME:vehicles:row 2:shift_from",
    ),
    ({"depots": "id;lat;lon;open\nDC;55,75;52,40;07:00:30\n"}, "TABLE_BAD_TIME:depots:row 2:open"),
    (
        {"vehicles": "id;capacity_kg;depot;hired\nvan;1000;DC;maybe\n"},
        "TABLE_BAD_FLAG:vehicles:row 2:hired",
    ),
    (
        {"vehicles": "id;capacity_kg;depot\nvan;1000;DC9\n"},
        "TABLE_UNKNOWN_DEPOT:vehicles:row 2:DC9",
    ),
    (
        {"vehicles": "id;capacity_kg;depot;end_depot\nvan;1000;DC;DC2\n"},
        "TABLE_UNKNOWN_DEPOT:vehicles:row 2:DC2",
    ),
    ({"orders": ORDERS + "A;55,77;52,42;5\n"}, "TABLE_DUPLICATE_ID:orders:A"),
    ({"vehicles": VEHICLES + "van;500;DC\n"}, "TABLE_DUPLICATE_ID:vehicles:van"),
    ({"depots": DEPOTS + "DC;55,74;52,39\n"}, "TABLE_DUPLICATE_ID:depots:DC"),
    ({"orders": ORDERS + ";55,77;52,42;5\n"}, "TABLE_MISSING_VALUE:orders:row 3:id"),
    (
        {"vehicles": "id;capacity_kg;depot\nvan;;DC\n"},
        "TABLE_MISSING_VALUE:vehicles:row 2:capacity_kg",
    ),
    (
        {"vehicles": "id;capacity_kg\nvan;1000\n", "depots": DEPOTS + "DC2;55,74;52,39\n"},
        "TABLE_MISSING_VALUE:vehicles:row 2:depot",
    ),
    (
        {"vehicles": "id;capacity_kg;depot;rest_after_driving_min\nvan;1000;DC;270\n"},
        "TABLE_MISSING_VALUE:vehicles:row 2:rest_min",
    ),
    (
        {"vehicles": "id;capacity_kg;depot;reload_min\nvan;1000;DC;20\n"},
        "TABLE_MISSING_VALUE:vehicles:row 2:trips_max",
    ),
    ({"depots": "id;lat;lon\nDC;;52,40\n"}, "TABLE_MISSING_VALUE:depots:row 2:lat"),
    ({"orders": ORDERS + "B;;;5\n"}, "TABLE_ORDER_HAS_NO_STOP:orders:row 3"),
    (
        {
            "orders": "id;pickup_lat;pickup_lon;delivery_lat;delivery_lon;demand_kg\n"
            "A;55,74;;55,76;52,41;100\n"
        },
        "TABLE_HALF_STOP:orders:row 2:pickup",
    ),
    (
        {"orders": "id;pickup_from;delivery_lat;delivery_lon;demand_kg\nA;08:00;55,76;52,41;100\n"},
        "TABLE_HALF_STOP:orders:row 2:pickup",
    ),
    (
        {
            "orders": "id;pickup_lat;pickup_lon;delivery_lat;delivery_lon;delivery_name;demand_kg\n"
            "A;55,74;52,39;;;shop;100\n"
        },
        "TABLE_HALF_STOP:orders:row 2:delivery",
    ),
    (
        {
            "vehicles": "id;capacity_kg;depot;profile;speed_kmh\n"
            "big;5000;DC;truck;25\nsmall;3000;DC;truck;30\n"
        },
        "TABLE_PROFILE_CONFLICT:vehicles:truck",
    ),
    # What the engine refuses is refused at import, with the engine's code.
    ({"orders": ORDERS.replace(";100", ";-5")}, "VRP_DEMAND_INVALID:A"),
    (
        {"orders": "id;delivery_lat;delivery_lon;demand_kg;max_ride_min\nA;55,76;52,41;100;60\n"},
        "VRP_MAX_RIDE_NEEDS_A_PAIR:A",
    ),
    ({"orders": ORDERS.replace("55,76", "95,76")}, "GEO_COORDINATES_INVALID:A.delivery"),
    ({"vehicles": "id;capacity_kg;depot;speed_kmh\nvan;1000;DC;0\n"}, "GEO_PROFILE_INVALID"),
    (
        {"vehicles": "id;capacity_kg;depot;shift_from;shift_to\nvan;1000;DC;20:00;08:00\n"},
        "VRP_SHIFT_INVALID:van",
    ),
    (
        {"vehicles": "id;capacity_kg;depot;trips_max\nvan;1000;DC;0\n"},
        "VRP_TRIPS_INVALID:van",
    ),
]


@pytest.mark.parametrize(("tables", "code"), REFUSALS, ids=[code for _, code in REFUSALS])
def test_refusals_have_codes(tmp_path: Path, tables: dict[str, str], code: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(code)}$"):
        _tiny(tmp_path, **tables)
