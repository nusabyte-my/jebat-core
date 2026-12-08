"""The JEBAT wordmark and its shimmer, for the terminal.

The mark here is the wordmark alone -- "JEBAT" in block letters, the keris diamond in the
counter of the A -- because that is the one that reads exactly as JEBAT in a CLI. The full
calligraphic mark stays for the website; a terminal gets the text.

Three variants, one function:

- ``full``    the six-row block wordmark, the A carrying the keris diamond
- ``rule``    one line: a keris rule with the name
- ``compact`` the smallest: the diamond and the name

Every variant is plain text first. Color is added only when the output is a terminal that
wants it (``supports_color``): NO_COLOR, TERM=dumb and a pipe all get the plain text, so
``jebat ... | less`` and logs stay readable.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Iterable, Sequence

# The bronze of the mark (BRAND_ASSETS.md), and its highlight.
BASE = (0xC9, 0x7A, 0x40)
BRIGHT = (0xF0, 0xA8, 0x5A)

KERIS = "◆"

# One letter each, ANSI-shadow style; padded to one width when joined.
_J = [
    "     ██╗",
    "     ██║",
    "     ██║",
    "██   ██║",
    "╚█████╔╝",
    " ╚════╝ ",
]
_E = [
    "███████╗",
    "██╔════╝",
    "█████╗  ",
    "██╔══╝  ",
    "███████╗",
    "╚══════╝",
]
_B = [
    "██████╗ ",
    "██╔══██╗",
    "██████╔╝",
    "██╔══██╗",
    "██████╔╝",
    "╚═════╝ ",
]
# The A's crossbar carries the keris diamond -- the one detail only this product would have.
_A = [
    " █████╗ ",
    "██╔══██╗",
    "███◆███║",
    "██╔══██║",
    "██║  ██║",
    "╚═╝  ╚═╝",
]
_T = [
    "████████╗",
    "╚══██╔══╝",
    "   ██║   ",
    "   ██║   ",
    "   ██║   ",
    "   ╚═╝   ",
]

WORDMARK_LINES: tuple[str, ...] = tuple(
    " ".join(parts).rstrip()
    for parts in zip(_J, _E, _B, _A, _T)
)

RULE_LINE = f"─────────{KERIS} JEBAT {KERIS}─────────"
COMPACT_LINE = f"{KERIS} JEBAT"


def wordmark(style: str = "full") -> tuple[str, ...]:
    """The wordmark lines for [style]: full, rule or compact."""
    if style == "rule":
        return (RULE_LINE,)
    if style == "compact":
        return (COMPACT_LINE,)
    return WORDMARK_LINES


def supports_color(stream=None) -> bool:
    """Whether this output wants color: a terminal, and no NO_COLOR or TERM=dumb."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("TERM", "") == "dumb":
        return False
    stream = stream or sys.stdout
    try:
        return bool(stream.isatty())
    except Exception:
        return False


def _mix(t: float) -> tuple[int, int, int]:
    """A color between BASE and BRIGHT, t in 0..1 (clamped)."""
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return tuple(round(a + (b - a) * t) for a, b in zip(BASE, BRIGHT))


def _fg(rgb: tuple[int, int, int]) -> str:
    return f"\x1b[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


RESET = "\x1b[0m"


def render_frame(lines: Sequence[str], band: float | None) -> str:
    """One frame: every character colored by its distance from the shimmer band.

    [band] is the band's center as a fraction of the longest line (0..1); None renders the
    static base color. Spaces and the diamond are left uncolored where that reads better.
    """
    width = max((len(line) for line in lines), default=0) or 1
    out: list[str] = []
    for line in lines:
        if band is None:
            out.append(_fg(BASE) + line + RESET if line else line)
            continue
        colored = []
        for x, ch in enumerate(line):
            if ch == " ":
                colored.append(ch)
                continue
            distance = abs(x / width - band)
            # A narrow band: 0.12 of the line wide, fading out.
            intensity = max(0.0, 1.0 - distance / 0.12)
            colored.append(_fg(_mix(intensity)) + ch)
        out.append("".join(colored) + RESET)
    return "\n".join(out)


def shimmer(lines: Sequence[str], passes: int = 2, duration: float = 0.7, fps: int = 30) -> None:
    """Print [lines] with the shimmer sweeping across them, then leave them static.

    Plain text when the output is not a terminal. Bounded: [passes] passes, then the base
    color -- never a permanent loop.
    """
    if not supports_color():
        print("\n".join(lines))
        return
    frames = max(1, int(duration * fps))
    height = len(lines)
    try:
        for _ in range(passes):
            for f in range(frames):
                band = (f / frames) * 1.4 - 0.2  # sweep from before to after the line
                sys.stdout.write("\x1b[{}A".format(height) if f or _ else render_frame(lines, band))
                sys.stdout.flush()
                time.sleep(1 / fps)
        # Leave it static, in the base color.
        sys.stdout.write("\x1b[{}A".format(height) + render_frame(lines, None) + "\n")
        sys.stdout.flush()
    except KeyboardInterrupt:  # a shimmer must never trap the user
        sys.stdout.write("\n" + "\n".join(lines) + "\n")


def splash(
    print_line,
    provider: str,
    model: str,
    safety: str,
    session_id: str,
    ephemeral: bool = False,
) -> None:
    """The startup header: shimmering wordmark, one identity line, one hint line.

    [print_line] is the REPL's own printer, so the info lines follow the same formatting
    rules as everything else it says.
    """
    print()
    shimmer(WORDMARK_LINES)
    print()
    print_line(f"  JEBAT · session {session_id}", style="dim")
    print_line(f"  {provider}/{model} · safety {safety}", style="dim")
    if ephemeral:
        print_line("  EPHEMERAL mode -- messages not saved", style="yellow")
    print_line("  /help for commands · /quit to exit", style="dim")
    print()


__all__ = [
    "BASE",
    "BRIGHT",
    "COMPACT_LINE",
    "KERIS",
    "RULE_LINE",
    "WORDMARK_LINES",
    "render_frame",
    "shimmer",
    "splash",
    "supports_color",
    "wordmark",
]
