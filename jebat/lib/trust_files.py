"""Trust files: read them strictly, write them whole, fail closed.

The rule, borrowed from the daemon research: a file that holds trust (keys,
sessions, tokens, history) is never read as empty and written over. An
unreadable one raises with its path, so the caller can say so and leave it
alone -- an empty read would silently drop every pin it held.

This module is the one place those reads go through: ``read_json`` and
``read_text`` raise ``TrustFileUnreadable`` instead of returning a default.
Callers that genuinely want "absent means default" ask for ``missing_ok``;
they still never get a default for a file that exists but cannot be read.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class TrustFileUnreadable(Exception):
    """A trust file exists but cannot be read or parsed; it is never overwritten."""

    def __init__(self, path: Path | str, why: str):
        self.path = Path(path)
        self.why = why
        super().__init__(f"{self.path} cannot be read ({why})")


def read_text(path: Path | str, *, missing_ok: bool = False) -> str | None:
    """The file's text; None only when it is absent and [missing_ok]."""
    path = Path(path)
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if missing_ok:
            return None
        raise TrustFileUnreadable(path, "missing") from None
    except (OSError, UnicodeDecodeError) as error:
        raise TrustFileUnreadable(path, type(error).__name__) from error


def read_json(path: Path | str, *, missing_ok: bool = False) -> Any:
    """The file parsed as JSON; None only when it is absent and [missing_ok]."""
    text = read_text(path, missing_ok=missing_ok)
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError as error:
        raise TrustFileUnreadable(path, f"invalid JSON ({error})") from error


def write_text(path: Path | str, text: str) -> None:
    """Write whole, atomically: a temporary beside it, then a rename."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(path)


def write_json(path: Path | str, value: Any) -> None:
    write_text(path, json.dumps(value, indent=2) + "\n")


__all__ = ["TrustFileUnreadable", "read_json", "read_text", "write_json", "write_text"]
