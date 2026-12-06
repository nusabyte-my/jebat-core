"""Shared UI and command registry for the JEBAT REPL (the one REPL: jebat.repl).

Two things live here, so the loop, the command table and every command module agree:

- ``UI``: the one way the REPL prints. Rich when it is installed, plain text otherwise.
  Nothing else in the REPL calls ``print`` for styled output.
- ``Command`` / ``COMMANDS``: the slash-command table. Each command is a small
  ``(context) -> None`` function, registered on its module, so a command is added by
  writing one module and importing it -- never by editing a growing if/elif chain.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:  # pragma: no cover
    from .repl_loop import ReplLoop

try:  # Rich is optional: the REPL must run on a bare install.
    from rich.console import Console
    from rich.markdown import Markdown
    from rich.spinner import Spinner
    from rich.table import Table

    RICH_AVAILABLE = True
    _console: Console | None = Console()
except ImportError:  # pragma: no cover - depends on the environment
    RICH_AVAILABLE = False
    _console = None


def rich() -> bool:
    """Whether Rich output is available."""
    return RICH_AVAILABLE


def console() -> "Console | None":
    """The Rich console, or None when Rich is not installed."""
    return _console


def print_md(text: str) -> None:
    """Print model text as Markdown when Rich is available, plain otherwise."""
    if RICH_AVAILABLE and _console is not None:
        try:
            _console.print(Markdown(text))
            return
        except Exception:  # pragma: no cover - malformed markdown
            pass
    print(text)


def spinner(text: str) -> "Spinner | None":
    """A transient spinner for a slow step, or None without Rich."""
    return Spinner("dots", text=text) if RICH_AVAILABLE else None


def table(title: str, columns: list[str]) -> "Table | None":
    """A Rich table with [columns] headers, or None without Rich."""
    if not RICH_AVAILABLE:
        return None
    t = Table(title=title, show_lines=False)
    for name in columns:
        t.add_column(name)
    return t


@dataclass
class Command:
    """One slash command: its name (without the slash), aliases, what it does, and its handler."""

    name: str
    help: str
    handler: Callable[["ReplLoop", str], None]
    aliases: tuple[str, ...] = field(default_factory=tuple)


COMMANDS: dict[str, Command] = {}


def command(
    name: str,
    help: str,
    aliases: tuple[str, ...] = (),
) -> Callable[[Callable[["ReplLoop", str], None]], Callable[["ReplLoop", str], None]]:
    """Register a slash command. The function takes ``(repl, argument_text)``."""

    def register(fn: Callable[["ReplLoop", str], None]) -> Callable[["ReplLoop", str], None]:
        entry = Command(name=name, help=help, handler=fn, aliases=aliases)
        COMMANDS[name] = entry
        for alias in aliases:
            COMMANDS[alias] = entry
        return fn

    return register


def resolve(name: str) -> Command | None:
    """The command a typed name resolves to, or None."""
    return COMMANDS.get(name.lower())


__all__ = [
    "COMMANDS",
    "Command",
    "RICH_AVAILABLE",
    "command",
    "console",
    "print_md",
    "resolve",
    "rich",
    "spinner",
    "table",
]
