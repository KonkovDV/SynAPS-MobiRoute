"""Each version number has one value wherever it is written.

The package version appears in pyproject.toml, ``mobiroute.__version__``,
CITATION.cff and the latest release heading of CHANGELOG.md. The Rust kernel
has its own version, in Cargo.toml and in its wheel's pyproject.toml. Python
loads the kernel only when that version starts with the ABI both loaders ask
for, so the ABI strings and the kernel version are checked together.
"""

from __future__ import annotations

import re
from pathlib import Path

from mobiroute import __version__
from mobiroute.solvers.native_accel import NATIVE_ABI
from mobiroute.vrp.native import KERNEL_ABI

ROOT = Path(__file__).resolve().parents[1]


def _field(path: str, pattern: str) -> str:
    found = re.search(pattern, (ROOT / path).read_text(encoding="utf-8"), re.MULTILINE)
    assert found is not None, f"{path}: no match for {pattern}"
    return found.group(1)


def test_the_package_version_is_the_same_everywhere() -> None:
    stated = {
        "pyproject.toml": _field("pyproject.toml", r'^version = "([^"]+)"'),
        "mobiroute.__version__": __version__,
        "CITATION.cff": _field("CITATION.cff", r'^version: "([^"]+)"'),
        "CHANGELOG.md": _field("CHANGELOG.md", r"^## (\d+\.\d+\.\d+) — \d{4}-\d{2}-\d{2}$"),
    }
    assert len(set(stated.values())) == 1, stated


def test_the_kernel_version_matches_the_abi_python_loads() -> None:
    crate = _field("native/mobiroute_native/Cargo.toml", r'^version = "([^"]+)"')
    wheel = _field("native/mobiroute_native/pyproject.toml", r'^version = "([^"]+)"')
    assert crate == wheel
    assert KERNEL_ABI == NATIVE_ABI
    assert crate.startswith(KERNEL_ABI + ".")
