"""The session picker: choose a session before the REPL starts, or start a new one.

Bare ``jebat`` used to open a blank session. Now it first shows the recent ones, so resuming
costs one keystroke:

      1  yesterday's deploy debugging      2 msgs  2h ago
      2  mcp transport rewrite            14 msgs  1d ago
      n  new session
      q  quit

Non-interactive input (a pipe, a test) and ``--session`` skip the picker; a number picks a
session, ``n`` starts fresh, anything else is ignored until Enter.
"""

from __future__ import annotations

import sys
from typing import Any


def _ago(ts: Any) -> str:
    """'2h ago' style, from an epoch seconds timestamp; '' when it cannot be read."""
    import time

    try:
        delta = max(0.0, time.time() - float(ts))
    except (TypeError, ValueError):
        return ""
    for unit, size in (("d", 86_400), ("h", 3_600), ("m", 60)):
        if delta >= size:
            return f"{int(delta // size)}{unit} ago"
    return "just now"


def rows(sessions: list[dict[str, Any]], limit: int = 9) -> list[str]:
    """The picker lines for [sessions] (newest first, as SessionManager lists them)."""
    lines = []
    for n, row in enumerate(sessions[:limit], start=1):
        title = (row.get("title") or "(untitled)")[:44]
        count = row.get("msg_count", 0)
        when = _ago(row.get("updated_at") or row.get("created_at"))
        lines.append(f"  {n:>2}  {title:<46} {count:>3} msgs  {when}")
    lines.append("  n   new session")
    lines.append("  q   quit")
    return lines


def choose(sessions: list[dict[str, Any]]) -> str | None:
    """Ask for a choice: a session id, '' for a new session, or None to quit.

    Non-interactive input gets '' (new session) without asking.
    """
    if not sessions or not sys.stdin.isatty():
        return ""
    print("  JEBAT -- recent sessions")
    print("\n".join(rows(sessions)))
    try:
        answer = input("  > ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return None
    if answer in ("", "n", "new"):
        return ""
    if answer in ("q", "quit", "exit"):
        return None
    if answer.isdigit() and 1 <= int(answer) <= min(len(sessions), 9):
        return str(sessions[int(answer) - 1]["id"])
    return ""


__all__ = ["choose", "rows"]
