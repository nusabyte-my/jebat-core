"""Completion for the REPL prompt: slash commands first, then file paths.

One completer serves both, so Tab does the obvious thing wherever the cursor is:

- at the start of a line beginning with ``/``: command names, from ``ui.COMMANDS``
  (each once, without the slash);
- anywhere else: file and directory paths, relative to the working directory,
  directories ending in a separator so the next Tab descends into them.

Kept free of prompt_toolkit imports except for the two types it must return, so the
matching logic is testable without a terminal.
"""

from __future__ import annotations

import os
from pathlib import Path

try:  # prompt_toolkit is optional, like everything else in the REPL
    from prompt_toolkit.completion import Completer, Completion

    HAVE_PT = True
except ImportError:  # pragma: no cover
    HAVE_PT = False

    class Completer:  # type: ignore[no-redef]
        """Stand-in so the module imports without prompt_toolkit."""

    class Completion:  # type: ignore[no-redef]
        def __init__(self, text: str, start_position: int = 0, display: str | None = None):
            self.text, self.start_position, self.display = text, start_position, display

from .ui import COMMANDS

MAX_SUGGESTIONS = 50


def command_names() -> list[str]:
    """Every slash command once, sorted, without the slash."""
    return sorted({entry.name for entry in COMMANDS.values()})


def match_commands(prefix: str) -> list[str]:
    """Commands starting with [prefix] (case-insensitive), each once."""
    prefix = prefix.lower()
    return [name for name in command_names() if name.startswith(prefix)]


def match_paths(prefix: str, root: Path | str | None = None) -> list[str]:
    """Existing paths starting with [prefix]; directories end with the separator."""
    base = Path(root) if root is not None else Path.cwd()
    text = os.path.expanduser(prefix)
    folder, partial = os.path.split(text)
    directory = base / folder if folder else base
    try:
        entries = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name))
    except OSError:
        return []
    out = []
    for entry in entries:
        if not entry.name.startswith(partial):
            continue
        shown = os.path.join(folder, entry.name) if folder else entry.name
        out.append(shown + os.sep if entry.is_dir() else shown)
        if len(out) >= MAX_SUGGESTIONS:
            break
    return out


def complete(line: str, cursor: int | None = None) -> list[str]:
    """The completions for [line] up to [cursor], best first."""
    cursor = len(line) if cursor is None else cursor
    head = line[:cursor]
    if head.startswith("/") and " " not in head:
        return ["/" + name for name in match_commands(head[1:])]
    word = head.split(" ")[-1] if head else ""
    return match_paths(word)


class JebatCompleter(Completer):
    """The prompt's completer: command names, then paths, via ``complete``."""

    def get_completions(self, document, complete_event):  # noqa: D401 - prompt_toolkit API
        line = document.text_before_cursor
        for suggestion in complete(line):
            start = 0
            if not (line.startswith("/") and " " not in line):
                start = -len(line.split(" ")[-1]) if line and not line.endswith(" ") else 0
            yield Completion(suggestion, start_position=start)


__all__ = ["HAVE_PT", "JebatCompleter", "command_names", "complete", "match_commands", "match_paths"]
