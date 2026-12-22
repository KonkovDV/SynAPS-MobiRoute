"""The slides say what the data and the README say, and the site shows every slide."""

from __future__ import annotations

import html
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


def _titles(lang: str) -> list[str]:
    """The title of every slide, in order, as plain text."""
    with zipfile.ZipFile(DECK / f"SynAPS-MobiRoute.{lang}.pptx") as pptx:
        names = [n for n in pptx.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        names.sort(key=lambda n: int(re.findall(r"\d+", n)[0]))
        titles = []
        for name in names:
            xml = pptx.read(name).decode()
            shape = next(
                m.group(0)
                for m in re.finditer(r"<p:sp>.*?</p:sp>", xml, re.S)
                if re.search(r'<p:ph\b[^>]*\btype="title"', m.group(0))
            )
            text = html.unescape("".join(re.findall(r"<a:t>([^<]*)</a:t>", shape)))
            titles.append(" ".join(text.split()))
    return titles


def test_deck_files_and_previews_are_published() -> None:
    for lang in LANGS:
        slides = _slides(lang)
        assert len(slides) == 23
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
    published = re.search(r"(\d+) тест", readme)
    assert published is not None
    assert f["tests"]["fast_suite_over"] <= int(published[1])


def test_slides_carry_the_key_numbers_and_no_overclaims() -> None:
    facts = json.loads((ROOT / "deck" / "facts.json").read_text(encoding="utf-8"))
    f = {k: v["value"] for k, v in facts["facts"].items()}
    for lang in LANGS:
        slides = _slides(lang)
        text = " ".join(slides).lower()
        assert str(f["instances"]) in slides[1]
        assert re.search(r"\b40 (?:из|of) 40\b", slides[1])
        suite = f"{f['tests']['fast_suite_over']:,}".replace(",", "," if lang == "en" else "")
        assert any(suite in slide for slide in slides)
        for phrase in BANNED:
            assert phrase.lower() not in text, (lang, phrase)


def test_the_site_names_every_slide_by_its_title() -> None:
    site = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    for lang, word in (("ru", "Слайд"), ("en", "Slide")):
        found = re.findall(rf'src="deck/{lang}/\d+\.webp" alt="{word} (\d+): ([^"]*)"', site)
        titles = _titles(lang)
        assert [int(no) for no, _ in found] == list(range(1, len(titles) + 1))
        assert [html.unescape(t) for _, t in found] == titles


def test_pdfs_are_tagged_with_a_bookmark_per_slide() -> None:
    for lang, code in (("ru", rb"ru(?:-|\\055)RU"), ("en", rb"en(?:-|\\055)US")):
        pdf = (DECK / f"SynAPS-MobiRoute.{lang}.pdf").read_bytes()
        assert b"/StructTreeRoot" in pdf and b"/Marked true" in pdf
        assert b"/Outlines" in pdf and b"/UseOutlines" in pdf
        assert re.search(rb"/Lang \(" + code + rb"\)", pdf)


def test_every_source_link_on_the_slides_points_to_a_file_in_the_repository() -> None:
    repo = "https://github.com/KonkovDV/SynAPS-MobiRoute/"
    for lang in LANGS:
        with zipfile.ZipFile(DECK / f"SynAPS-MobiRoute.{lang}.pptx") as pptx:
            rels = [
                n
                for n in pptx.namelist()
                if re.fullmatch(r"ppt/slides/_rels/slide\d+\.xml\.rels", n)
            ]
            targets = [
                t for n in rels for t in re.findall(r'Target="([^"]+)"', pptx.read(n).decode())
            ]
        links = [t for t in targets if t.startswith(repo)]
        assert len(links) >= 20, lang
        for link in links:
            kind, branch, rel = link[len(repo) :].split("/", 2)
            assert (kind, branch) in {("blob", "main"), ("tree", "main")}, link
            assert (ROOT / rel).exists(), link
