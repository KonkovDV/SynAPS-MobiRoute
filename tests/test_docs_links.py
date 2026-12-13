"""Every relative link in the Markdown files leads somewhere.

A link names an existing file, and a ``#fragment`` names a heading of the
target as GitHub slugs it, or an explicit ``<a id>``. The Russian versions of
the English docs carry the English slugs as explicit ids, so a link written
against one language works in the other.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "target", "__pycache__", "build", "dist"}

FENCE = re.compile(r"^\s*(```+|~~~+)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HREF = re.compile(r"""<a\s[^>]*href=["']([^"']+)["']""")
EXPLICIT_ID = re.compile(r"""<[a-z]+\s[^>]*(?:id|name)=["']([^"']+)["']""")


def _markdown_files() -> list[Path]:
    return sorted(
        path
        for path in ROOT.rglob("*.md")
        if not SKIP_DIRS.intersection(part for part in path.relative_to(ROOT).parts[:-1])
    )


def _prose_lines(text: str) -> list[str]:
    """The lines of a file with fenced code, code spans and inline math blanked."""
    lines: list[str] = []
    fence = None
    for line in text.splitlines():
        found = FENCE.match(line)
        if fence:
            if found and line.strip().startswith(fence) and not line.strip().strip("`~"):
                fence = None
            lines.append("")
            continue
        if found:
            fence = found.group(1)
            lines.append("")
            continue
        line = re.sub(r"\$`[^`]*`\$", " ", line)
        lines.append(re.sub(r"`[^`]*`", " ", line))
    return lines


def _slug(heading: str) -> str:
    text = re.sub(r"<[^>]+>", "", heading)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\$?`([^`]*)`\$?", r"\1", text)
    text = re.sub(r"\*\*|__|\*|(?<!\w)_(?!\w)", "", text).strip().lower()
    kept = (
        "-" if ch == " " else ch
        for ch in text
        if ch in " -" or unicodedata.category(ch)[0] in "LMN" or unicodedata.category(ch) == "Pc"
    )
    return "".join(kept)


def _anchors(path: Path) -> set[str]:
    anchors: set[str] = set()
    seen: dict[str, int] = {}
    for line in _prose_lines(path.read_text(encoding="utf-8")):
        anchors.update(EXPLICIT_ID.findall(line))
        heading = HEADING.match(line)
        if heading:
            base = _slug(heading.group(2))
            count = seen.get(base, 0)
            seen[base] = count + 1
            anchors.add(base if count == 0 else f"{base}-{count}")
    return {anchor.lower() for anchor in anchors}


def test_relative_links_and_anchors_resolve() -> None:
    cache: dict[Path, set[str]] = {}
    broken = []
    for path in _markdown_files():
        for lineno, line in enumerate(_prose_lines(path.read_text(encoding="utf-8")), 1):
            for target in LINK.findall(line) + HREF.findall(line):
                if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
                    continue
                file_part, _, fragment = target.partition("#")
                dest = (path.parent / unquote(file_part)).resolve() if file_part else path
                where = f"{path.relative_to(ROOT)}:{lineno}: {target}"
                if not dest.exists():
                    broken.append(f"{where}: no such file")
                    continue
                if fragment and dest.suffix == ".md":
                    anchors = cache.setdefault(dest, _anchors(dest))
                    if unquote(fragment).lower() not in anchors:
                        broken.append(f"{where}: no such heading")
    assert not broken, "\n".join(broken)
