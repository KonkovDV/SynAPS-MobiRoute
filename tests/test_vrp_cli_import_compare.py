"""`vrp-import` and `vrp-compare` from the command line.

`vrp-import` turns the three CSV tables of `examples/csv` into a geo day that
`vrp-solve --geo` takes; `vrp-compare` runs methods and outside plans on the
same days and writes the paired report. A refused input exits with status 2
and names its code, as the other commands do.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mobiroute.cli import main
from mobiroute.vrp import geo
from mobiroute.vrp.generators import random_instance
from mobiroute.vrp.io import instance_to_json

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "examples" / "csv"


def _import_args(out: Path, *extra: str) -> list[str]:
    return [
        "vrp-import",
        "--orders",
        str(CSV / "orders.csv"),
        "--vehicles",
        str(CSV / "vehicles.csv"),
        "--depots",
        str(CSV / "depots.csv"),
        "--out",
        str(out),
        *extra,
    ]


def test_import_writes_a_geo_day_the_solver_takes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "day.geo.json"
    assert main(_import_args(out, "--name", "csv-day")) == 0
    printed = capsys.readouterr().out
    assert "csv-day: заказов 14, типов машин 3 (машин 6), складов 1" in printed
    assert "не прочитаны колонки (заказы): Комментарий" in printed
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["format"] == "mobiroute.vrp.geo.v1" and doc["name"] == "csv-day"
    day = geo.load(str(out))
    assert day.instance.n_requests == 14
    code = main(
        [
            "vrp-solve",
            "--geo",
            str(out),
            "--iterations",
            "300",
            "--out-dir",
            str(tmp_path / "solve"),
        ]
    )
    assert code == 0
    assert "обслужено 14 из 14" in capsys.readouterr().out


def test_import_speaks_english_and_takes_the_dimensions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "day.geo.json"
    assert main(_import_args(out, "--lang", "en", "--dimensions", "кг, паллеты")) == 0
    printed = capsys.readouterr().out
    assert "14 orders, 3 vehicle types (6 vehicles), 1 depot; dimensions: kg, pallets" in printed
    assert json.loads(out.read_text(encoding="utf-8"))["dimensions"] == ["kg", "pallets"]


def test_import_refuses_a_table_without_a_required_column(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "depots.csv"
    rows = ["Склад;Название", "Центральный;Склад"]  # no coordinates
    broken.write_text("\n".join(rows) + "\n", encoding="utf-8")
    args = _import_args(tmp_path / "day.geo.json")
    args[args.index("--depots") + 1] = str(broken)
    assert main(args) == 2
    assert "TABLE_" in capsys.readouterr().err
    assert not (tmp_path / "day.geo.json").exists()


def _days(folder: Path, n: int) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for k in range(n):
        inst = random_instance(300 + k, n_requests=8, n_types=2, ride_share=0.0, penalty=1000.0)
        path = folder / f"day-{k + 1}.json"
        path.write_text(instance_to_json(inst), encoding="utf-8")
        paths.append(path)
    return paths


def test_compare_pairs_a_method_with_outside_plans(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    days = _days(tmp_path / "days", 3)
    client = tmp_path / "client"
    client.mkdir()
    for path in days[:2]:
        solved = tmp_path / f"solved-{path.stem}"
        args = ["vrp-solve", "--instance", str(path), "--iterations", "20"]
        assert main([*args, "--out-dir", str(solved)]) == 0
        # Named after the day file: the comparison finds the plan by the file name.
        (client / path.name).write_text(
            (solved / "solution.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
    capsys.readouterr()
    out = tmp_path / "cmp"
    code = main(
        [
            "vrp-compare",
            "--day",
            str(tmp_path / "days"),
            "--methods",
            "alns",
            "--plans",
            f"client={client}",
            "--reference",
            "client",
            "--time-limit",
            "1",
            "--iterations",
            "200",
            "--out-dir",
            str(out),
        ]
    )
    assert code == 0
    printed = capsys.readouterr().out
    assert "· client: пропуск: NO_PLAN" in printed
    assert "## Попарное сравнение, эталон: client" in printed
    data = json.loads((out / "compare.json").read_text(encoding="utf-8"))
    assert data["reference"] == "client" and data["methods"] == ["alns"]
    assert len(data["runs"]) == 6
    assert (out / "compare.md").read_text(encoding="utf-8").startswith("# Сравнение методов")


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        (["--methods", "simplex"], "COMPARE_UNKNOWN_METHOD:simplex"),
        (["--plans", "client"], "COMPARE_PLANS_SPEC_INVALID:client"),
        (["--plans", "client=/no/such/folder"], "COMPARE_PLANS_NOT_A_DIRECTORY"),
    ],
)
def test_compare_refuses_bad_input_with_a_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str], code: str
) -> None:
    days = _days(tmp_path / "days", 1)
    args = ["vrp-compare", "--day", str(days[0]), "--out-dir", str(tmp_path / "out"), *extra]
    assert main(args) == 2
    assert code in capsys.readouterr().err
