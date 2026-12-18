"""Turn the built decks into PDF and slide previews for the site.

    python3 deck/render.py            # both languages
    SOFFICE="python3 /path/to/soffice.py" python3 deck/render.py ru

Needs LibreOffice (``soffice``, or the command in $SOFFICE), Poppler's ``pdftoppm``,
Pillow and pypdf. Writes site/deck/SynAPS-MobiRoute.<lang>.pdf, tagged for screen readers
(PDF/UA) with a bookmark for every slide, and the previews site/deck/<lang>/NN.webp.
"""

from __future__ import annotations

import html
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import NameObject, TextStringObject

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "deck"
WIDTH = 960  # preview width in pixels: sharp at 480 CSS px on a retina screen
LANG = {"ru": "ru-RU", "en": "en-US"}

# LibreOffice cuts its own bookmarks at 64 characters, so the full titles go in afterwards.
EXPORT = {
    "UseTaggedPDF": True,
    "PDFUACompliance": True,
    "ExportBookmarks": False,
    "ExportNotesPages": False,
}


def export_filter() -> str:
    options = {key: {"type": "boolean", "value": str(on).lower()} for key, on in EXPORT.items()}
    return "pdf:impress_pdf_Export:" + json.dumps(options, separators=(",", ":"))


def titles(deck: Path) -> list[str]:
    """The title of every slide, in order, as plain text."""
    with zipfile.ZipFile(deck) as pptx:
        names = [n for n in pptx.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        names.sort(key=lambda n: int(re.findall(r"\d+", n)[0]))
        found = []
        for name in names:
            xml = pptx.read(name).decode()
            shape = next(
                m.group(0)
                for m in re.finditer(r"<p:sp>.*?</p:sp>", xml, re.S)
                if re.search(r'<p:ph\b[^>]*\btype="title"', m.group(0))
            )
            text = html.unescape("".join(re.findall(r"<a:t>([^<]*)</a:t>", shape)))
            found.append(" ".join(text.split()))
    return found


def finish(pdf: Path, deck: Path, lang: str) -> None:
    """Bookmarks with the full slide titles, the document language, the outline shown."""
    writer = PdfWriter(clone_from=pdf)
    names = titles(deck)
    if len(names) != len(writer.pages):
        sys.exit(f"{pdf.name}: {len(writer.pages)} pages for {len(names)} slides")
    root = writer.root_object
    if "/Outlines" in root:
        del root["/Outlines"]
    for page, title in enumerate(names):
        writer.add_outline_item(title, page)
    root[NameObject("/Lang")] = TextStringObject(LANG[lang])
    writer.page_mode = "/UseOutlines"
    writer.compress_identical_objects()
    with pdf.open("wb") as out:
        writer.write(out)


def render(lang: str) -> None:
    deck = OUT / f"SynAPS-MobiRoute.{lang}.pptx"
    if not deck.exists():
        sys.exit(f"{deck.relative_to(ROOT)} is missing: run `npm run build` in deck/ first")
    soffice = shlex.split(os.environ.get("SOFFICE", "soffice"))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        subprocess.run(
            [
                *soffice,
                "--headless",
                "--convert-to",
                export_filter(),
                "--outdir",
                str(work),
                str(deck),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=600,
        )
        pdf = work / deck.with_suffix(".pdf").name
        finish(pdf, deck, lang)
        shutil.copyfile(pdf, OUT / pdf.name)
        subprocess.run(
            ["pdftoppm", "-png", "-scale-to-x", str(WIDTH), "-scale-to-y", "-1", str(pdf), "p"],
            cwd=work,
            check=True,
        )
        target = OUT / lang
        if target.exists():
            shutil.rmtree(target)
        target.mkdir()
        pages = sorted(work.glob("p-*.png"))
        for no, png in enumerate(pages, 1):
            with Image.open(png) as im:
                im.convert("RGB").save(target / f"{no:02d}.webp", "WEBP", quality=82, method=6)
    done = (OUT / pdf.name).relative_to(ROOT)
    print(f"{done}: {len(pages)} pages, previews in {target.relative_to(ROOT)}/")


if __name__ == "__main__":
    for lang in sys.argv[1:] or ["ru", "en"]:
        render(lang)
