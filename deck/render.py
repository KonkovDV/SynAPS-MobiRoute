"""Turn the built decks into PDF and slide previews for the site.

    python3 deck/render.py            # both languages
    SOFFICE="python3 /path/to/soffice.py" python3 deck/render.py ru

Needs LibreOffice (``soffice``, or the command in $SOFFICE), Poppler's ``pdftoppm``
and Pillow. Writes site/deck/SynAPS-MobiRoute.<lang>.pdf and site/deck/<lang>/NN.webp.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "deck"
WIDTH = 960  # preview width in pixels: sharp at 480 CSS px on a retina screen


def render(lang: str) -> None:
    deck = OUT / f"SynAPS-MobiRoute.{lang}.pptx"
    if not deck.exists():
        sys.exit(f"{deck.relative_to(ROOT)} is missing: run `npm run build` in deck/ first")
    soffice = shlex.split(os.environ.get("SOFFICE", "soffice"))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        subprocess.run(
            [*soffice, "--headless", "--convert-to", "pdf", "--outdir", str(work), str(deck)],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=600,
        )
        pdf = work / deck.with_suffix(".pdf").name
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
