"""The slides say what the data and the README say, and the site shows every slide."""

from __future__ import annotations

import json
import re
import tomllib
import zipfile
from pathlib import Path

from tests.test_claims import BANNED

ROOT = Path(__file__).resolve().parents[1]
DECK = ROOT / "site" / "deck"
LANGS = ("ru", "en")


def _slides(lang: str) -> list[str]:
    """The text of every slide, in order, with non-breaking spaces as plain spaces."""
    with zipfile.ZipFile(DECK / f"SynAPS-MobiRoute.{lang}.pptx") as pptx:
        names = [n for n in pptx.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        names.sort(key=lambda n: int(re.findall(r"\d+", n)[0]))
        texts = [" ".join(re.findall(r"<a:t>([^<]*)</a:t>", pptx.read(n).decode())) for n in names]
    return [t.replace("\u00a0", " ") for t in texts]


def test_deck_files_and_previews_are_published() -> None:
    for lang in LANGS:
        slides = _slides(lang)
        assert len(slides) == 21
        pdf = (DECK / f"SynAPS-MobiRoute.{lang}.pdf").read_bytes()
        assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == len(slides)
        previews = sorted((DECK / lang).glob("*.webp"))
        assert [p.name for p in previews] == [f"{i:02d}.webp" for i in range(1, len(slides) + 1)]
        site = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        for p in previews:
            assert f'src="deck/{lang}/{p.name}"' in site
        for readme in ("README.md", "README.en.md"):
            assert f"site/deck/SynAPS-MobiRoute.{lang}.pdf" in (ROOT / readme).read_text(
                encoding="utf-8"
            )


def test_deck_facts_match_the_data_and_the_package() -> None:
    facts = json.loads((ROOT / "deck" / "facts.json").read_text(encoding="utf-8"))
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert facts["version"] == pyproject["project"]["version"]
    f = {k: v["value"] for k, v in facts["facts"].items()}
    bench = json.loads((ROOT / "site" / "data" / "benchmarks.json").read_text(encoding="utf-8"))
    assert f["instances"] == len(bench["rows"])
    assert f["solomon"]["instances"] == bench["summary"]["solomon"]["instances"]
    assert f["cordeau"]["instances"] == bench["summary"]["cordeau"]["instances"]
    assert f["sartori_buriol"]["instances"] == bench["summary"]["sartori-buriol"]["instances"]
    exact = json.loads((ROOT / "site" / "data" / "comparisons.json").read_text(encoding="utf-8"))
    exact = exact["exact"]["summary"]
    assert (f["exact_match"]["instances"], f["exact_match"]["alns_matches"]) == (
        exact["instances"],
        exact["alns_matches_optimum"],
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"{f['tests']['fast_suite']} тест" in readme


def test_slides_carry_the_key_numbers_and_no_overclaims() -> None:
    facts = json.loads((ROOT / "deck" / "facts.json").read_text(encoding="utf-8"))
    f = {k: v["value"] for k, v in facts["facts"].items()}
    for lang in LANGS:
        slides = _slides(lang)
        text = " ".join(slides).lower()
        assert str(f["instances"]) in slides[1]
        assert re.search(r"\b40 (?:из|of) 40\b", slides[1])
        suite = f"{f['tests']['fast_suite']:,}".replace(",", "," if lang == "en" else "")
        assert any(suite in slide for slide in slides)
        for phrase in BANNED:
            assert phrase.lower() not in text, (lang, phrase)
