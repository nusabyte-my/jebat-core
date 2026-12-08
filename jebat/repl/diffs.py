"""Inline diffs for file edits: what a tool changed, shown as it changed.

The file tools already compute a unified diff (``file_write`` returns it in ``diff``);
this renders it the way a terminal expects -- additions green, removals red, hunk
headers muted -- and bounds it, so a huge edit shows its head and tail with a count
of what is hidden rather than flooding the scrollback.

No diff, no text: a new file or a plain read renders nothing here.
"""

from __future__ import annotations

MAX_LINES = 40
CONTEXT_KEEP = 6


def _style(line: str) -> str:
    if line.startswith("+++") or line.startswith("---"):
        return "bold"
    if line.startswith("+"):
        return "green"
    if line.startswith("-"):
        return "red"
    if line.startswith("@@"):
        return "dim"
    return ""


def bounded(diff: str, max_lines: int = MAX_LINES) -> tuple[list[str], int]:
    """The diff's lines, folded to [max_lines] (head + tail) and the count hidden."""
    lines = diff.rstrip("\n").splitlines()
    if len(lines) <= max_lines:
        return lines, 0
    head = max_lines - CONTEXT_KEEP
    hidden = len(lines) - max_lines
    return lines[:head] + [f"… {hidden} more lines …"] + lines[-CONTEXT_KEEP:], hidden


def render(diff: str) -> list[tuple[str, str]]:
    """(style, line) pairs for a unified diff, folded and ready to print."""
    if not diff or not diff.strip():
        return []
    lines, _hidden = bounded(diff)
    return [(_style(line), line) for line in lines]


def render_result(result: object) -> list[tuple[str, str]]:
    """The diff of a tool result dict, if it has one."""
    if isinstance(result, dict):
        return render(str(result.get("diff") or ""))
    return []


__all__ = ["MAX_LINES", "bounded", "render", "render_result"]
