"""The wheel must carry the runtime assets the Python code loads.

A pip install once shipped without jebat/services/webui/static: the WebUI
mounted an empty directory and served 404s for its own pages, while the
source checkout worked fine. These check the packaging declaration rather
than building a wheel (the setuptools config is the thing that regressed).
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def _package_data() -> dict[str, list[str]]:
    with open(REPO / "pyproject.toml", "rb") as fh:
        return tomllib.load(fh)["tool"]["setuptools"]["package-data"]


@pytest.mark.unit
def test_webui_static_is_declared() -> None:
    patterns = " ".join(_package_data().get("jebat", []))
    assert "services/webui/static" in patterns, (
        "the WebUI serves jebat/services/webui/static at run time; without a "
        "package-data entry the wheel installs a WebUI with no pages"
    )


@pytest.mark.unit
def test_declared_patterns_match_real_files() -> None:
    # A stale pattern is silent: setuptools just ships nothing. Check that
    # every declared static pattern has at least one file behind it.
    static = REPO / "jebat" / "services" / "webui" / "static"
    patterns = _package_data().get("jebat", [])
    webui_patterns = [p for p in patterns if p.startswith("services/webui/static")]
    for pattern in webui_patterns:
        relative = pattern.removeprefix("services/webui/static/")
        assert list(static.glob(relative or "*")), f"no files match {pattern}"
