"""Expandable tool cards: browse a session's tool output interactively.

Tool cards used to be one summary line each, with the full output only
reachable by re-running /tool log with an index. This adds a small
prompt_toolkit viewer over the _TOOL_LOG ring buffer: arrow keys move
between cards, Enter expands or collapses one in place, q quits.

The rendering is a pure function (render_cards) so it is testable without
a terminal; only browse() needs one, and it falls back to printing.
"""
from __future__ import annotations

import sys
from typing import Any, Dict, List


def render_cards(entries: List[Dict[str, Any]], selected: int, expanded: set,
                 width: int = 100, max_lines: int = 12) -> List[str]:
    """Plain-text rows for the viewer (no ANSI: the toolbar styles them).

    Each card is a header row plus, when expanded, its output indented
    under it. `selected` is the highlighted card, `expanded` the set of
    expanded indices.
    """
    out: List[str] = []
    for i, entry in enumerate(entries):
        marker = "❯" if i == selected else " "
        sign = "▾" if i in expanded else "▸"
        name = str(entry.get("name", "?"))
        ms = entry.get("ms", 0)
        result = str(entry.get("result", ""))
        n = result.count("\n") + 1 if result else 0
        head = f"{marker} {sign} {name:<18} {ms:8.0f}ms  {n:4d} lines"
        out.append(head[:width].ljust(width))
        if i in expanded:
            for line in result.splitlines()[:max_lines]:
                out.append(("    " + line)[:width].ljust(width))
            if n > max_lines:
                out.append(f"    … {n - max_lines} more lines".ljust(width))
    return out


def browse(entries: List[Dict[str, Any]]) -> None:
    """Open the interactive card viewer, or print the cards if there is no TTY."""
    if not entries:
        print("  No tool output in this session yet.")
        return
    if not (hasattr(sys.stdin, "isatty") and sys.stdin.isatty()):
        for line in render_cards(entries, selected=-1, expanded=set(range(len(entries)))):
            print(line.rstrip())
        return
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.formatted_text import HTML
        from prompt_toolkit.key_binding import KeyBindings
    except Exception:
        for entry in entries:
            print(f"  {entry.get('name')}: {entry.get('result', '')[:400]}")
        return

    selected = len(entries) - 1
    expanded: set = set()
    bindings = KeyBindings()

    @bindings.add("up")
    @bindings.add("k")
    def _up(event) -> None:
        nonlocal selected
        selected = (selected - 1) % len(entries)
        event.app.invalidate()

    @bindings.add("down")
    @bindings.add("j")
    def _down(event) -> None:
        nonlocal selected
        selected = (selected + 1) % len(entries)
        event.app.invalidate()

    @bindings.add("enter")
    @bindings.add("space")
    def _toggle(event) -> None:
        expanded.symmetric_difference_update({selected})
        event.app.invalidate()

    @bindings.add("a")
    def _all(event) -> None:
        expanded.update(range(len(entries)))
        event.app.invalidate()

    @bindings.add("c")
    def _collapse(event) -> None:
        expanded.clear()
        event.app.invalidate()

    @bindings.add("q")
    @bindings.add("escape")
    @bindings.add("c-c")
    def _quit(event) -> None:
        event.app.exit()

    def toolbar() -> HTML:
        try:
            width = session.app.output.get_size().columns
        except Exception:
            width = 100
        rows = render_cards(entries, selected, expanded, width=width)
        rows.append("↑↓ move · Enter expand · a all · c collapse · q quit")
        return HTML("\n".join(_escape(r) for r in rows))

    session: PromptSession = PromptSession(key_bindings=bindings, bottom_toolbar=toolbar)
    session.prompt("tool cards ❯ ", bottom_toolbar=toolbar)


def _escape(text: str) -> str:
    """Tool output is untrusted for HTML markup in the toolbar."""
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
