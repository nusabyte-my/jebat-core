"""CLI startup stays light: no SQLAlchemy on the import path.

`jebat/features/__init__.py` eagerly imported ultra_think, which pulls
SQLAlchemy, adding ~200 ms to every CLI start even though the CLI only
needs a provider-id constant. The import is lazy now (PEP 562); this test
runs in a fresh interpreter so it sees the real startup cost.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(code: str) -> str:
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT,
        capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_cli_import_does_not_load_sqlalchemy():
    out = _run(
        "import jebat_cli_new.jebat, sys;"
        "print('sqlalchemy' in sys.modules)"
    )
    assert out == "False", "importing the CLI must not pull SQLAlchemy back in"


def test_features_module_keeps_lazy_access():
    out = _run(
        "from jebat.features import UltraThink, ThinkingMode;"
        "print(UltraThink.__name__, ThinkingMode.__name__)"
    )
    assert out == "UltraThink ThinkingMode", "lazy attributes must still resolve"
