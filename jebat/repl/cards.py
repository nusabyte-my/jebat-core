"""Tool-call cards: one compact line per tool call, details only on demand.

    [OK] file_read · 120ms · path=src/app.ts
    [ERR] terminal · 2.1s · cmd=pnpm test
        error: exit code 1 (expanded: errors always show their reason)

The status vocabulary is the CLI's own (OK / SKIP / ERR), and the colors are only the status
colors of BRAND_ASSETS.md -- a card is chrome, not a bright element. A card never prints more
than a bounded slice of any field, so a tool that returns a megabyte cannot flood the terminal.
"""

from __future__ import annotations

from typing import Any

FIELD_MAX = 60
SUMMARY_MAX = 3

OK, SKIP, ERR = "OK", "SKIP", "ERR"


def status(approved: bool, error: str | None) -> str:
    """The card's status word, the same one the CLI uses."""
    if not approved:
        return SKIP
    return ERR if error else OK


def _field(value: Any) -> str:
    text = str(value).replace("\n", " ")
    return text[:FIELD_MAX] + ("…" if len(text) > FIELD_MAX else "")


def header(tool_name: str, params: dict[str, Any] | None, duration_ms: int | None, approved: bool = True, error: str | None = None) -> str:
    """The card's one-line header."""
    mark = status(approved, error)
    parts = [f"[{mark}] {tool_name}"]
    if duration_ms:
        parts.append(f"{duration_ms}ms" if duration_ms < 1000 else f"{duration_ms / 1000:.1f}s")
    for k, v in list((params or {}).items())[:SUMMARY_MAX]:
        parts.append(f"{k}={_field(v)}")
    return " · ".join(parts)


def detail(error: str | None, result: Any = None) -> str | None:
    """What a card shows when expanded: the error, or a bounded slice of the result."""
    if error:
        return f"    error: {_field(error)}"
    if result is None:
        return None
    text = _field(result if isinstance(result, str) else repr(result))
    return f"    result: {text}"


def render(tool_name: str, params: dict[str, Any] | None, duration_ms: int | None, approved: bool = True, error: str | None = None, result: Any = None) -> str:
    """A whole card: the header, and a detail line when there is an error or a result."""
    lines = [header(tool_name, params, duration_ms, approved, error)]
    if error:
        lines.append(detail(error))
    return "\n".join(lines)


__all__ = ["ERR", "OK", "SKIP", "detail", "header", "render", "status"]
