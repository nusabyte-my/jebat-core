"""The keymap overlay: one screen that tells you what the keys do.

``?`` at an empty prompt opens it; any key closes it. The list is the REPL's actual
bindings, kept here so the overlay and the loop cannot drift apart.
"""

from __future__ import annotations

KEYS: tuple[tuple[str, str], ...] = (
    ("Enter", "send the line"),
    ("/", "open the command palette"),
    ("Tab", "complete a slash command or path"),
    ("Ctrl+R", "search history"),
    ("Ctrl+C", "clear the input (twice: quit)"),
    ("Ctrl+D", "quit"),
    ("Esc", "stop the running turn"),
    ("?", "this overlay, at an empty prompt"),
    ("/help", "every command"),
)


def render() -> str:
    """The overlay as plain text lines."""
    width = max(len(k) for k, _ in KEYS)
    lines = ["  keys", ""]
    lines += [f"  {k:<{width}}  {what}" for k, what in KEYS]
    lines += ["", "  press any key to close"]
    return "\n".join(lines)


__all__ = ["KEYS", "render"]
