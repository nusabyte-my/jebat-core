"""
JEBAT — Unified Theme and Visual Primitives.
Colors, boxes, cards, spinners, and stream formatting.
"""

from __future__ import annotations

import difflib
import json
import os
import random
import re
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

# ─── Rich backend (optional, graceful fallback) ──────────────────
try:
    from rich.console import Console as _RichConsole
    from rich.live import Live as _RichLive
    from rich.text import Text as _RichText

    _RICH = True
except ImportError:  # pragma: no cover - rich is a declared dep; fallback only
    _RICH = False

_SHARED_RICH_CONSOLE = None


def get_rich_console():
    """Shared rich Console (width-honoring, terminal-aware)."""
    global _SHARED_RICH_CONSOLE
    if _RICH and _SHARED_RICH_CONSOLE is None:
        _SHARED_RICH_CONSOLE = _RichConsole()
    return _SHARED_RICH_CONSOLE


# ─── Color Enforcement & Detection ───────────────────────────────

USE_COLOR = os.environ.get("NO_COLOR") is None and hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


# ─── ANSI Palette ────────────────────────────────────────────────

class C:
    RESET       = "\033[0m"
    BOLD        = "\033[1m"
    DIM         = "\033[2m"
    ITALIC      = "\033[3m"
    UNDERL      = "\033[4m"
    CYAN        = "\033[36m"
    MAGENTA     = "\033[35m"
    GREEN       = "\033[32m"
    YELLOW      = "\033[33m"
    RED         = "\033[31m"
    GRAY        = "\033[90m"
    WHITE       = "\033[97m"
    BLUE        = "\033[34m"
    BG_DARK     = "\033[48;5;235m"
    BG_CYAN     = "\033[48;5;30m"
    # Neon accents (256-color)
    NEON_CYAN   = "\033[38;5;51m"
    NEON_PURPLE = "\033[38;5;141m"
    NEON_AMBER  = "\033[38;5;214m"
    NEON_GREEN  = "\033[38;5;46m"
    NEON_PINK   = "\033[38;5;205m"
    # Surface colors
    SURFACE     = "\033[48;5;236m"
    SURFACE2    = "\033[48;5;234m"
    BORDER      = "\033[38;5;238m"
    TEXT_DIM    = "\033[38;5;245m"
    TEXT_MUTED  = "\033[38;5;240m"



# ─── Colour Gate ─────────────────────────────────────────────────

# Alias so callers can use either name.
_COLOR = USE_COLOR
_ANSI_RE = re.compile(r"\033\[[0-9;]*m")


# ─── Semantic Theme Tokens ──────────────────────────────────────
#
# The palette above is raw ANSI names (NEON_CYAN, BORDER); components used
# them ad hoc. A theme maps ROLES -- what a thing IS -- onto palette
# entries, so a skin can change the look without touching call sites
# (opencode's lesson). `jebat_theme` below is the resolved theme.

ROLES = (
    "text", "muted", "faint", "accent", "interactive",
    "success", "warning", "error", "info",
    "border", "surface",
    "diff_add", "diff_del", "diff_ctx",
    "mark_top", "mark_bottom",
)

THEMES: Dict[str, Dict[str, str]] = {
    # The shipped look: cyan-to-purple tactical palette.
    "default": {
        "text": "WHITE", "muted": "TEXT_DIM", "faint": "TEXT_MUTED",
        "accent": "NEON_CYAN", "interactive": "NEON_PURPLE",
        "success": "NEON_GREEN", "warning": "NEON_AMBER", "error": "RED",
        "info": "CYAN", "border": "BORDER", "surface": "SURFACE",
        "diff_add": "GREEN", "diff_del": "RED", "diff_ctx": "DIM",
        "mark_top": "NEON_CYAN", "mark_bottom": "NEON_PURPLE",
    },
    # Follows the terminal's own 16 colours.
    "system": {
        "text": "WHITE", "muted": "GRAY", "faint": "GRAY",
        "accent": "CYAN", "interactive": "MAGENTA",
        "success": "GREEN", "warning": "YELLOW", "error": "RED",
        "info": "CYAN", "border": "GRAY", "surface": "",
        "diff_add": "GREEN", "diff_del": "RED", "diff_ctx": "DIM",
        "mark_top": "CYAN", "mark_bottom": "MAGENTA",
    },
    # For light terminal backgrounds: dark ink instead of neon.
    "light": {
        "text": "\033[38;5;236m", "muted": "\033[38;5;240m", "faint": "\033[38;5;245m",
        "accent": "\033[38;5;30m", "interactive": "\033[38;5;90m",
        "success": "\033[38;5;28m", "warning": "\033[38;5;130m",
        "error": "\033[38;5;124m", "info": "\033[38;5;25m",
        "border": "\033[38;5;250m", "surface": "\033[48;5;253m",
        "diff_add": "\033[38;5;28m", "diff_del": "\033[38;5;124m",
        "diff_ctx": "\033[38;5;240m",
        "mark_top": "\033[38;5;30m", "mark_bottom": "\033[38;5;90m",
    },
}

_ACTIVE_THEME = "default"


class _Theme:
    """Attribute access to the active theme's roles: theme.text, theme.error.

    Themed code reads `theme.accent` instead of `C.NEON_CYAN`, so switching
    skins is one assignment rather than a rewrite of every call site.
    """

    def __getattr__(self, role: str) -> str:
        if role.startswith("_"):
            raise AttributeError(role)
        if role not in ROLES:
            raise AttributeError(f"unknown theme role: {role}")
        spec = THEMES.get(_ACTIVE_THEME, THEMES["default"]).get(role, "")
        if not spec:
            return ""
        if spec.startswith("\033"):
            return spec if USE_COLOR else ""
        return getattr(C, spec, "") if USE_COLOR else ""

    def __dir__(self):
        return list(ROLES)


theme = _Theme()


def set_theme(name: str) -> bool:
    """Switch the active theme. Unknown names are refused."""
    global _ACTIVE_THEME
    if name not in THEMES:
        return False
    _ACTIVE_THEME = name
    return True


def active_theme() -> str:
    return _ACTIVE_THEME


def theme_names() -> List[str]:
    return list(THEMES)



# ─── Wrapping ────────────────────────────────────────────────────

def _wrap(text: str, width: int) -> List[str]:
    """Hard-wrap to `width` columns, breaking long tokens rather than overflowing."""
    out: List[str] = []
    for raw in str(text).split("\n"):
        if len(_clean(raw)) <= width:
            out.append(raw)
            continue
        line = ""
        for word in raw.split(" "):
            while len(word) > width:
                if line:
                    out.append(line)
                    line = ""
                out.append(word[:width])
                word = word[width:]
            if not line:
                line = word
            elif len(line) + 1 + len(word) <= width:
                line += " " + word
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


# ─── Wordmark + Banner ───────────────────────────────────────────

# JEBAT wordmark — ANSI Shadow. Six rows, 45 cols.
# The J used to be a bare column with a top hook and no bottom curve, so it
# read as a cut-off "I". It now has its full hook and base.
_WORDMARK = (
    "     ██╗ ███████╗ ██████╗   █████╗  ████████╗",
    "     ██║ ██╔════╝ ██╔══██╗ ██╔══██╗ ╚══██╔══╝",
    "     ██║ █████╗   ██████╔╝ ███████║    ██║   ",
    "██   ██║ ██╔══╝   ██╔══██╗ ██╔══██║    ██║   ",
    "╚█████╔╝ ███████╗ ██████╔╝ ██║  ██║    ██║   ",
    " ╚════╝  ╚══════╝ ╚═════╝  ╚═╝  ╚═╝    ╚═╝   ",
)

# One-line marks for the compact header: the identity at a glance.
_MARK_INLINE = "JEBAT"
_BYLINE = "NUSABYTE"

# Stealth-Dark Tactical: cyan at the top fading to purple at the base.
_MARK_TOP = (0, 255, 255)
_MARK_BOTTOM = (175, 135, 255)

# Widest row plus its two-space gutter.
WORDMARK_WIDTH = 47


def _lerp256(c1, c2, t):
    """Interpolate two RGB tuples into a 256-colour escape code."""
    r = int(c1[0] + (c2[0] - c1[0]) * t)
    g = int(c1[1] + (c2[1] - c1[1]) * t)
    b = int(c1[2] + (c2[2] - c1[2]) * t)
    return 16 + int(r / 255 * 5) * 36 + int(g / 255 * 5) * 6 + int(b / 255 * 5)


def _terminal_width(default: int = 80) -> int:
    try:
        return os.get_terminal_size().columns
    except OSError:
        return default



def boot_animation(rows=None, steps: int = 6, delay: float = 0.04) -> None:
    """Sweep a highlight band across the wordmark once.

    No-op when colour is off or stdout is not a terminal, so piped and JSON
    output never sees cursor movement.
    """
    if not USE_COLOR or not (hasattr(sys.stdout, "isatty") and sys.stdout.isatty()):
        return
    rows = rows or _WORDMARK
    width = max(len(r) for r in rows)
    last = max(1, len(rows) - 1)
    esc, nl = chr(27), chr(10)
    try:
        for step in range(steps):
            head = int((width + 10) * step / steps)
            sys.stdout.write(esc + f"[{len(rows)}A")
            for r_i, row in enumerate(rows):
                base = _lerp256(_MARK_TOP, _MARK_BOTTOM, r_i / last)
                buf = []
                for i, ch in enumerate(row):
                    if ch == " ":
                        buf.append(ch)
                    elif head <= i < head + 10:
                        buf.append(esc + "[38;5;231m" + esc + "[1m" + ch)
                    else:
                        buf.append(esc + f"[38;5;{base}m" + ch)
                sys.stdout.write("  " + "".join(buf) + esc + "[0m" + nl)
            sys.stdout.flush()
            time.sleep(delay)
        sys.stdout.write(esc + f"[{len(rows)}A")
    except Exception:
        return


def banner(subtitle=None, version=None, style: str = "auto", animate: bool = False):
    """JEBAT banner.

    style: "pixel"/"auto" (default) print the block JEBAT wordmark beside the
    Nusabyte mark, framed by corner brackets; "card" a small bordered welcome
    card; "art" the six-row ANSI-shadow wordmark centered; "compact" the
    one-line identity header; "plain" just the name; "none" nothing.

    The pixel banner is the default: it is the identity at a glance (JEBAT,
    the Nusabyte mark, the version) without filling the screen.

    A terminal cannot render a PNG logo, so Nusabyte is a text wordmark
    plus its site; the image assets stay for the WebUI and dashboard.
    """
    if style == "none":
        return
    width = _terminal_width()
    print()
    if style == "art":
        if animate:
            boot_animation()
        center_rows(_WORDMARK, width, indent=0, color_rows=True)
        _art_tail(width, version, subtitle)
        print()
        return
    if style in ("auto", "pixel"):
        rows = _pixel_rows(width, version)
        if rows:
            print("\n".join(rows))
        else:
            _identity_header(width, version)
        print()
        return
    if style == "card":
        _welcome_card(width, version, subtitle)
        print()
        return
    if style == "compact":
        _identity_header(width, version)
    else:
        centered = "JEBAT".center(min(width, WORDMARK_WIDTH) + 2).rstrip()
        print(f"  {C.NEON_CYAN}{C.BOLD}{centered}{C.RESET}" if USE_COLOR else f"  {centered}")

    dim, reset = (C.DIM, C.RESET) if USE_COLOR else ("", "")
    # One line carries the tagline, the model and the host; the version is
    # already in the header above, so it is not repeated here.
    line = "unified coding agent" + (f" · {subtitle}" if subtitle else "")
    print(f"  {dim}{line}{reset}")
    _brand_line(width)
    print()


# ─── Pixel banner: block JEBAT + the Nusabyte mark ───────────────

# The wordmark is the ANSI Shadow JEBAT above: 3D block letters with a
# crisp lower-right shadow, the classic terminal splash look.
_PIXEL_WORDMARK = _WORDMARK

# The Nusabyte mark, rendered from assets/nusabyte-logo-reversed.png with
# HALF-BLOCK characters (▀▄█): each cell packs two pixel rows, so the thin
# outline of the folded paper-plane survives at terminal resolution.
_NUSABYTE_MARK = (
    "           ▄▄▄▄▄▄██████▄",
    " ▄▄▄▄████▀▀▀▀▀▀▀       █",
    "██▀    ▄▄▄▄▄▄▄███▀▄   ██",
    " ▀▀████▀▀▀▀▀    ▄█▀  ██▀",
    "     ▀▀▀██▄▄   ▄██  ██▀",
    "          ██▄  ██  ▄█▀",
    "           ▀████  ▄█▀",
    "            ▀██▀ ▄██",
    "              ██▄█▀",
)


def _pixel_rows(width: int, version) -> list[str]:
    """Block JEBAT beside the Nusabyte mark, inside corner brackets.

    Two columns of block art, vertically aligned, with the welcome line
    above and the version below. Return no rows if the art won't fit.
    """
    left, right = list(_PIXEL_WORDMARK), list(_NUSABYTE_MARK)
    left_w = max(len(r) for r in left)
    right_w = max(len(r) for r in right)
    height = max(len(left), len(right))
    gap = 5
    block_w = left_w + gap + right_w
    # The bracket row is indent + block_w + 4 wide, with at least 2 of indent.
    if width < block_w + 6:
        return []

    def align(rows, w):
        top = (height - len(rows)) // 2
        padded = [""] * top + list(rows)
        padded += [""] * (height - len(padded))
        return [r.ljust(w) for r in padded]

    left, right = align(left, left_w), align(right, right_w)
    indent = " " * max(2, (width - (block_w + 4)) // 2)
    dim, reset = (C.DIM, C.RESET) if USE_COLOR else ("", "")
    border = C.BORDER if USE_COLOR else ""

    rows = [
        f"{indent}{border}⌜{' ' * (block_w + 2)}⌝{reset}",
        f"{indent}  {dim}Welcome to Nusabyte{reset}",
    ]
    last = max(1, height - 1)
    for i in range(height):
        if USE_COLOR:
            lcol = _lerp256(_MARK_TOP, _MARK_BOTTOM, i / last)
            rcol = _lerp256(_MARK_BOTTOM, _MARK_TOP, i / last)
            lrow = f"\033[38;5;{lcol}m\033[1m{left[i]}\033[0m"
            rrow = f"\033[38;5;{rcol}m\033[1m{right[i]}\033[0m"
        else:
            lrow, rrow = left[i], right[i]
        rows.append(f"{indent}  {lrow}{' ' * gap}{rrow}")
    rows.append(f"{indent}  {dim}CLI Version {version}{reset}" if version else "")
    rows.append(f"{indent}{border}⌞{' ' * (block_w + 2)}⌟{reset}")
    return rows


def _fit_label(text: str, cells: int) -> str:
    from prompt_toolkit.utils import get_cwidth

    text = "".join(c for c in text if c.isprintable())
    if get_cwidth(text) <= cells:
        return text
    used = 0
    for i, char in enumerate(text):
        used += get_cwidth(char)
        if used >= cells:
            return text[:i] + "…"
    return text


@dataclass
class SessionPanel:
    version: str
    servers: list[str] | None
    skills: list[str]

    context_tokens: int = 0
    context_limit: int = 0
    hidden: bool = False
    mcp: Any = None
    live: Any = None

    def width(self, columns: int, rows: int) -> int:
        if self.hidden or columns < 104 or rows < 14:
            return 0
        return min(40, max(28, columns // 4))

    def context_rows(self, width: int) -> list[str]:
        used, limit = self.context_tokens, self.context_limit
        if not limit:
            return [f"Context  ~{used:,} tok", "Window unknown"]
        percent = used * 100 // limit
        length = min(16, width - 8)
        fill = min(length, used * length // limit)
        bar = "━" * fill + "─" * (length - fill)
        if percent >= 70:
            return [f"Context {percent}% · /compact", f"~{max(0, limit-used):,} tokens left"]
        return [f"Context  ~{used:,}/{limit:,}", f"{bar} {percent}%"]

    def groups(self):
        empty = "Config unreadable" if self.servers is None else "None configured"
        return (
            ("MCP servers", self.servers or [], empty),
            ("Loaded skills", self.skills, "None loaded · /skill"),
        )

    def connected_summary(self):
        health = getattr(self.mcp, "health", None)
        if not health or health.failures:
            return ""
        enabled = [name for name in self.servers or () if not name.startswith("(disabled) ")]
        states = health.states
        if enabled and all(self.mcp.status == "connected" if name == self.mcp.name
                           else states.get(name, "").endswith(" tools") for name in enabled):
            return f"{len(enabled)}/{len(enabled)} connected"
        return ""

    def sidebar(self, width: int, height: int, sections=()) -> str:
        reset = C.RESET if USE_COLOR else ""
        rule = f"{theme.border}│{reset}  "
        lines = []
        for heading, items in sections:
            room = height - len(lines) - 13
            if room < 1:
                break
            lines.append(f"{rule}{theme.accent}{heading}{reset}")
            for row in items[:min(4, room)]:
                lines.append(f"{rule}{_fit_label(row, width - 4)}")
        slots = height - 6 - len(lines) - bool(lines)
        skill_space = min(max(1, len(self.skills)), slots // 2)
        summary = self.connected_summary()
        mcp_space = 0 if summary else max(1, min(len(self.servers or []), slots - skill_space))
        if self.live:
            mcp_space = min(6, mcp_space)
        for (title, names, empty), limit in zip(self.groups(), (mcp_space, slots - mcp_space)):
            if lines:
                lines.append(rule)
            if title == "MCP servers" and summary:
                lines.append(f"{rule}{theme.accent}MCP{reset}  {theme.success}{summary}{reset}")
                continue
            lines.append(f"{rule}{theme.accent}{title}{reset}  {theme.muted}{len(names)}{reset}")
            if not names:
                lines.append(f"{rule}{theme.muted}{empty}{reset}")
                continue
            visible = max(0, limit if len(names) <= limit else limit - 1)
            health = getattr(self.mcp, "health", None) if title == "MCP servers" else None
            states = health.states if health else {}
            if health and health.failures:
                failed = set(health.failures)
                names = sorted(names, key=lambda name: (name not in failed, name != self.mcp.name))
                visible = max(visible, min(len(failed), limit))
            for name in names[:visible]:
                if title == "MCP servers" and self.mcp and (name == self.mcp.name or name in states):
                    state = self.mcp.status if name == self.mcp.name else states[name]
                    if state == "connected":
                        state = f"{self.mcp.count} tools"
                    color = theme.success if state.endswith(" tools") else theme.warning if state in ("checking", "starting") else theme.error
                    detail = _fit_label(f"{name} · {state}", width - 6)
                    lines.append(f"{rule}{color}●{reset} {detail}")
                else:
                    lines.append(f"{rule}{theme.muted}·{reset} {_fit_label(name, width - 6)}")
            if len(names) > limit and visible < limit:
                hint = " · /mcp" if title == "MCP servers" else " · /unskill"
                lines.append(f"{rule}{theme.muted}+{len(names) - visible} more{hint}{reset}")
        lines.extend([rule] * max(1, height - len(lines) - 2))
        title, meter = self.context_rows(width - 4)
        color = theme.warning if self.context_limit and self.context_tokens * 10 >= self.context_limit * 7 else theme.accent
        lines.append(f"{rule}{theme.accent}{_fit_label(title, width - 4)}{reset}")
        lines.append(f"{rule}{color}{_fit_label(meter, width - 4)}{reset}")
        return "\n".join(lines)

    def welcome(self, width: int, height: int, *, compact: bool = False) -> str:
        reset = C.RESET if USE_COLOR else ""
        art = _pixel_rows(width, self.version) if height >= 25 else []
        if not art:
            art = [f"{theme.accent}{_fit_label(f'  JEBAT  v{self.version}', width - 1)}{reset}"]
        if compact and not self.hidden:
            for label, (_, names, empty) in zip(("MCP", "Skills"), self.groups()):
                summary = self.connected_summary() if label == "MCP" else ""
                if label == "MCP" and getattr(self.mcp, "health", None) and self.mcp.health.failures:
                    summary = "Failed: " + ", ".join(self.mcp.health.failures)
                art.append(_fit_label(f"  {label}  {summary or ', '.join(names) or empty}", width - 1))
        return "\n".join(art)


def _welcome_card(width: int, version, subtitle) -> None:
    """A small bordered welcome card, in the style of omp/kiro/gemini.

    No block art: one line for the identity (JEBAT, version, NUSABYTE and
    its site) and the provider line underneath, wrapped on its separators
    so a wrapped line never starts with a dangling dot.
    """
    inner = max(40, min(width - 6, 76))
    pad = 2
    content_width = inner - pad * 2
    if USE_COLOR:
        border, reset, dim = C.BORDER, C.RESET, C.DIM
        mark = f"⚔ \033[38;5;{_lerp256(_MARK_TOP, _MARK_BOTTOM, 0.0)}m{C.BOLD}JEBAT{C.RESET}"
        brand = f"\033[38;5;{_lerp256(_MARK_TOP, _MARK_BOTTOM, 1.0)}m{C.BOLD}NUSABYTE{C.RESET}"
    else:
        border = reset = dim = ""
        mark, brand = "⚔ JEBAT", "NUSABYTE"

    left = mark + (f" {dim}v{version}{reset}" if version else "")
    right = brand + (f"{dim} · nusabyte.my{reset}" if USE_COLOR else " · nusabyte.my")
    left_w, right_w = len(_clean(left)), len(_clean(right))

    content = []
    if left_w + 2 + right_w <= content_width:
        content.append(f"{left}{' ' * (content_width - left_w - right_w)}{right}")
    else:
        content.append(left)
        content.append(right)

    if subtitle:
        current = ""
        for bit in subtitle.split(" · "):
            candidate = f"{current} · {bit}" if current else bit
            if len(candidate) <= content_width:
                current = candidate
            else:
                if current:
                    content.append(f"{dim}{current}{reset}")
                current = bit
        if current:
            content.append(f"{dim}{current}{reset}")

    print(f"  {border}╭{'─' * inner}╮{reset}")
    for line in content:
        print(f"  {border}│{reset}{' ' * pad}{_pad(line, content_width)}{' ' * pad}{border}│{reset}")
    print(f"  {border}╰{'─' * inner}╯{reset}")


def _art_tail(width: int, version, subtitle) -> None:
    """Tagline under the big wordmark: version, model and host on one line."""
    dim, reset = (C.DIM, C.RESET) if USE_COLOR else ("", "")
    bits = [b for b in ("unified coding agent",
                       f"v{version}" if version else "",
                       subtitle or "") if b]
    print(f"  {dim}{' · '.join(bits)}{reset}")


def center_rows(rows, width, indent=2, color_rows=False):
    """Print block rows centered in the terminal.

    The wordmark is 38 columns wide; left-aligning it looked cropped on a
    wide terminal. Each row is padded to the same width before centering
    so the art keeps its shape.
    """
    art_width = max(len(r) for r in rows)
    pad = max(indent, (width - art_width) // 2)
    last = max(1, len(rows) - 1)
    for i, row in enumerate(rows):
        if color_rows and USE_COLOR:
            col = _lerp256(_MARK_TOP, _MARK_BOTTOM, i / last)
            print(f"{' ' * pad}\033[38;5;{col}m\033[1m{row}\033[0m")
        else:
            print(f"{' ' * pad}{row}")


def _brand_line(width: int) -> None:
    """Attribution: Nusabyte mark on the left, its site on the right."""
    if USE_COLOR:
        mark = f"\033[38;5;{_lerp256(_MARK_TOP, _MARK_BOTTOM, 1.0)}m{C.BOLD}NUSABYTE{C.RESET}"
        site = f"{C.TEXT_DIM}nusabyte.my{C.RESET}"
    else:
        mark, site = "NUSABYTE", "nusabyte.my"
    span = min(width, WORDMARK_WIDTH) + 2
    gap = max(2, span - len("NUSABYTE") - len("nusabyte.my"))
    print(f"  {mark}{' ' * gap}{site}")


def _identity_header(width: int, version=None) -> None:
    """One centered line: JEBAT · vX · NUSABYTE.

    No logos are printed as images -- a terminal cannot show a PNG -- so
    the two marks are text wordmarks in the same gradient as the art.
    """
    if not USE_COLOR:
        left, right = "JEBAT", "NUSABYTE"
        mid = f" v{version} " if version else ""
        gap = max(1, (width - len(left) - len(mid) - len(right) - 6) // 2)
        print(f"  {left}{mid.center(gap * 2 + len(mid))}{right}")
        return
    left = f"\033[38;5;{_lerp256(_MARK_TOP, _MARK_BOTTOM, 0.0)}m{C.BOLD}JEBAT{C.RESET}"
    right = f"\033[38;5;{_lerp256(_MARK_TOP, _MARK_BOTTOM, 1.0)}m{C.BOLD}NUSABYTE{C.RESET}"
    mid = f"{C.DIM}v{version}{C.RESET}" if version else ""
    left_w = len("JEBAT") + 2
    right_w = len("NUSABYTE")
    mid_w = len(mid) and (len(str(version)) + 1)
    inner = max(1, width - left_w - right_w - mid_w - 4)
    left_gap = inner // 2
    right_gap = inner - left_gap
    print(f"  {left}{' ' * left_gap}{mid}{' ' * right_gap}{right}")


def show_setup(provider_name, model, endpoint, status="Ready"):
    """Setup line: compact by default, a panel only when asked.

    The bordered box pushed the prompt half a screen down on every start.
    Provider, model and endpoint are already on the banner's subtitle, so
    this line only adds what they don't: the provider kind and readiness.
    """
    if USE_COLOR:
        print(f"  {C.TEXT_DIM}{provider_name}{C.RESET}  {C.NEON_GREEN}●{C.RESET} {C.DIM}{status}{C.RESET}")
    else:
        print(f"  {provider_name}  * {status}")

# ─── Utility Functions ───────────────────────────────────────────

def cprint(*args, **kwargs):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not USE_COLOR:
        args = tuple(re.sub(r"\033\[[0-9;]*m", "", a) if isinstance(a, str) else a
                     for a in args)
    print(*args, **kwargs)


def _clean(s: str) -> str:
    """Strip ANSI escape codes for width calculation."""
    return re.sub(r'\033\[[0-9;]*m', '', s)


def _pad(s: str, width: int) -> str:
    """Pad string to width, accounting for ANSI codes."""
    clean_len = len(_clean(s))
    return s + " " * max(0, width - clean_len)


# ─── Gradient ────────────────────────────────────────────────────

def _gradient(text: str, c1: Tuple[int, int, int], c2: Tuple[int, int, int]) -> str:
    """Apply 256-color gradient across text."""
    def _to256(r, g, b):
        return 16 + int(r / 255 * 5) * 36 + int(g / 255 * 5) * 6 + int(b / 255 * 5)
    out = ""
    n = max(1, len(text) - 1)
    for i, ch in enumerate(text):
        if ch == " ":
            out += ch
            continue
        t = i / n
        r = int(c1[0] + (c2[0] - c1[0]) * t)
        g = int(c1[1] + (c2[1] - c1[1]) * t)
        b = int(c1[2] + (c2[2] - c1[2]) * t)
        out += f"\033[38;5;{_to256(r, g, b)}m{ch}"
    out += "\033[0m"
    return out


# ─── Visual Primitives & Panels ──────────────────────────────────

PANEL_THEMES = {
    "default": (C.CYAN, C.DIM),        # cyan border
    "success": (C.GREEN, C.DIM),        # green border
    "warning": (C.YELLOW, C.DIM),       # yellow border
    "error":   (C.RED, C.DIM),          # red border
    "info":    (C.NEON_CYAN, C.DIM),    # neon cyan
    "special": (C.NEON_PURPLE, C.DIM),  # purple
    "accent":  (C.NEON_AMBER, C.DIM),   # amber
}


def box(title, text, width=72, theme="default"):
    """Box with colored border. Every line is exactly `width` columns."""
    border_color, _ = PANEL_THEMES.get(theme, PANEL_THEMES["default"])
    w = width
    inner = w - 2
    label = f"── {_clean(title)} "
    print(f"{border_color}╭{label}" + "─" * max(0, inner - len(label)) + f"╮{C.RESET}")
    for line in text.split("\n"):
        pad = max(0, inner - 1 - len(_clean(line)))
        print(f"{border_color}│{C.RESET} {line}{' ' * pad}{border_color}│{C.RESET}")
    print(f"{border_color}╰" + "─" * inner + f"╯{C.RESET}")


def panel(title: str, text: str, width: int = 72, theme: str = "default"):
    """Alias for box with title."""
    box(title, text, width, theme)


def _double_box(title, text, width=72, theme="default"):
    """Double-bordered box. Every line is exactly `width` columns."""
    border_color, _ = PANEL_THEMES.get(theme, PANEL_THEMES["default"])
    w = width
    inner = w - 2
    print(f"{border_color}╔{'═' * inner}╗{C.RESET}")
    label = f"  {_clean(title)}"
    print(f"{border_color}║{C.RESET}{label}{' ' * max(0, inner - len(label))}{border_color}║{C.RESET}")
    print(f"{border_color}╠{'═' * inner}╣{C.RESET}")
    for line in text.split("\n"):
        pad = max(0, inner - 1 - len(_clean(line)))
        print(f"{border_color}║{C.RESET} {line}{' ' * pad}{border_color}║{C.RESET}")
    print(f"{border_color}╚{'═' * inner}╝{C.RESET}")


def _info_panel(title, items, width=72, theme="info"):
    """Panel of key/value rows. Every line is exactly `width` columns."""
    border_color, _ = PANEL_THEMES.get(theme, PANEL_THEMES["default"])
    w = width
    inner = w - 2
    label = f"── {_clean(title)} "
    print(f"{border_color}╭{label}" + "─" * max(0, inner - len(label)) + f"╮{C.RESET}")
    for item_label, value in items:
        pad_label = max(1, 14 - len(str(item_label)))
        plain = f"  {item_label}{' ' * pad_label}{value}"
        pad = max(0, inner - len(plain))
        line = f"  {C.CYAN}{item_label}{C.RESET}{' ' * pad_label}{value}"
        print(f"{border_color}│{C.RESET}{line}{' ' * pad}{border_color}│{C.RESET}")
    print(f"{border_color}╰" + "─" * inner + f"╯{C.RESET}")


# ─── Formatting Helpers ──────────────────────────────────────────

def format_cost(usd: float) -> str:
    """Format cost in USD."""
    return f"${usd:.4f}" if usd > 0 else "$0.0000"


def _format_model_row(idx: int, model: Tuple[Any, ...], current_model: Optional[str] = None) -> str:
    """Format a model row for display."""
    mid, name, ctx, max_out, in_cost, out_cost, caps = model
    is_current = (mid == current_model)
    marker = f" {C.GREEN}●{C.RESET}" if is_current else " "
    # Context window display
    if ctx >= 1000000:
        ctx_str = f"{ctx//1000000}M"
    elif ctx >= 1000:
        ctx_str = f"{ctx//1000}K"
    else:
        ctx_str = str(ctx)
    # Cost display
    if in_cost == 0 and out_cost == 0:
        cost_str = f"{C.GREEN}FREE{C.RESET}"
    else:
        cost_str = f"${in_cost:.2f}/${out_cost:.2f}"
    # Capabilities
    cap_str = " ".join(f"{C.DIM}[{c}]{C.RESET}" for c in caps)
    return f"  {C.CYAN}{idx:2d}{C.RESET}{marker} {C.BOLD}{name:28s}{C.RESET} {C.DIM}{mid:35s}{C.RESET} ctx:{ctx_str:>6s} {cost_str:>20s} {cap_str}"


# ─── Status Line & Bottom Bar ────────────────────────────────────

def status_line(iters: int, tokens: int, latency_ms: float):
    """Format and print an execution status line."""
    cprint(f"{C.DIM}── {iters} iter · {tokens:,} tokens · {latency_ms}ms ──{C.RESET}")


def bottom_bar(
    provider: str,
    model: str,
    tokens: int = 0,
    iter_count: int = 0,
    tool_count: int = 0,
    elapsed_s: float = 0.0,
    cost_usd: float = 0.0,
    ctx_max: int = 0,
):
    """Turn footer: what just ran, and how full the context is.

    ctx_max is the model's real context window when the caller knows it.
    It used to be hard-coded to 200k, which made the percentage a lie for
    every model with a different window; 0 means "unknown" and the bar is
    shown as tokens only.
    """
    bar_width = 20
    if ctx_max:
        pct = min(100, int(tokens / ctx_max * 100)) if tokens else 0
        filled = pct * bar_width // 100
        bar = "█" * filled + "░" * (bar_width - filled)
        if pct > 80:
            bar_color = C.RED
        elif pct > 50:
            bar_color = C.YELLOW
        else:
            bar_color = C.NEON_GREEN
        ctx_part = (f"{C.TEXT_DIM}│{C.RESET} {C.TEXT_DIM}{tokens:,}/{ctx_max:,} tok{C.RESET}"
                    f" {bar_color}[{bar}]{C.RESET} {C.TEXT_DIM}{pct}%{C.RESET}")
    else:
        ctx_part = f"{C.TEXT_DIM}│{C.RESET} {C.TEXT_DIM}{tokens:,} tok{C.RESET}"

    h = int(elapsed_s // 3600)
    m = int((elapsed_s % 3600) // 60)
    s = int(elapsed_s % 60)
    time_str = f"{h}h {m:02d}m" if h > 0 else f"{m}m {s:02d}s"
    chain = f"{C.NEON_AMBER}⛓ {tool_count}{C.RESET}" if tool_count > 0 else f"{C.DIM}⛓ 0{C.RESET}"
    model_short = model.split(":")[0] if ":" in model else model
    cost_str = format_cost(cost_usd) if cost_usd >= 0 else ""

    # Top separator
    print(f"{C.BORDER}{'─' * 78}{C.RESET}")
    # Status line with colored sections
    status_parts = [
        f"{C.NEON_CYAN}{C.BOLD}{model_short}{C.RESET}",
        ctx_part,
        f"{C.TEXT_DIM}│{C.RESET} {C.NEON_PURPLE}⚙ {tool_count}{C.RESET}",
        f"{C.TEXT_DIM}│{C.RESET} {chain}",
        f"{C.TEXT_DIM}│{C.RESET} {C.TEXT_DIM}⏱ {time_str}{C.RESET}",
    ]
    if cost_usd > 0:
        status_parts.append(f"{C.TEXT_DIM}│{C.RESET} {C.NEON_GREEN}{cost_str}{C.RESET}")
    cprint(f"  {' '.join(status_parts)}")
    # Bottom separator
    print(f"{C.BORDER}{'─' * 78}{C.RESET}")


# ─── Markdown Answer Renderer ────────────────────────────────────

def _print_answer(text: str):
    """Print answer with markdown-style formatting, no box."""
    if not text:
        return
    lines = text.split("\n")
    in_code_block = False
    for line in lines:
        stripped = line.strip()
        # Code block toggle
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            if in_code_block:
                cprint(f"  {C.DIM}{stripped}{C.RESET}")
            continue
        if in_code_block:
            cprint(f"  {C.DIM}{line}{C.RESET}")
            continue
        # Headers
        if stripped.startswith("### "):
            cprint(f"  {C.CYAN}{C.BOLD}{stripped}{C.RESET}")
        elif stripped.startswith("## "):
            cprint(f"  {C.CYAN}{C.BOLD}{stripped}{C.RESET}")
        elif stripped.startswith("# "):
            cprint(f"  {C.CYAN}{C.BOLD}{stripped}{C.RESET}")
        # Bold
        elif "**" in stripped:
            # Simple bold rendering
            clean = re.sub(r'\*\*(.+?)\*\*', rf"{C.BOLD}\1{C.RESET}", stripped)
            cprint(f"  {clean}")
        # Inline code
        elif "`" in stripped and not stripped.startswith("```"):
            clean = re.sub(r'`(.+?)`', rf"{C.CYAN}\1{C.RESET}", stripped)
            cprint(f"  {clean}")
        # List items
        elif re.match(r'^[-*]\s', stripped):
            cprint(f"  {C.GREEN}•{C.RESET} {stripped[2:]}")
        # Numbered lists
        elif re.match(r'^\d+\.\s', stripped):
            num = re.match(r'^(\d+\.)', stripped).group(1)
            cprint(f"  {C.GREEN}{num}{C.RESET} {stripped[len(num)+1:]}")
        else:
            cprint(f"  {line}")


# ─── Thinking Spinner ────────────────────────────────────────────

THINK_QUOTES = [
    "The best code is no code at all",
    "First, solve the problem. Then, write the code.",
    "Talk is cheap. Show me the code.",
    "Simplicity is the soul of efficiency.",
    "Any fool can write code that a computer can understand.",
    "Programs must be written for people to read.",
    "The only way to learn a new programming language is by writing programs.",
    "It works on my machine",
    "Have you tried turning it off and on again?",
    "There are only two hard things in CS: cache invalidation and naming things.",
    "It's not a bug, it's a feature.",
    "A good programmer looks both ways before crossing a one-way street.",
    "Deleted code is debugged code.",
    "Code is like humor. When you have to explain it, it's bad.",
    "Fix the cause, not the symptom.",
    "Optimism is an occupational hazard of programming.",
]

# Faces that spin while a turn runs. Kept to single-width-ish emoji that most
# terminals already have, so the spinner never turns into a row of boxes.
THINK_EMOJI = ["🤔", "🧠", "⚙️", "🔍", "🛠️", "✨", "🌀", "💡", "🧩", "⚡"]

# Topic-aware jokes: (pattern, joke). The first matching pattern wins, so
# a run about "fix the test" gets the test joke, not the generic one.
THINK_JOKES = [
    (r"\btest|pytest|coverage|assert", "Writing the test first… the bug is already nervous."),
    (r"\bbug|fix|error|crash|traceback", "Reading the stack trace like tea leaves."),
    (r"\brefactor|clean|rename", "Renaming things. Only two hard problems, after all."),
    (r"\bregex|pattern", "Now I have a problem, so I used a regex. Now I have two."),
    (r"\bdoc|readme|comment|explain", "Explaining it to you so I understand it myself."),
    (r"\bdeploy|docker|ci|build|release", "Shipping it. What could possibly go wrong?"),
    (r"\bperf|slow|optimi|fast", "Measuring twice, cutting once."),
    (r"\bsecurity|auth|secret|token|vuln", "Checking the locks before handing out keys."),
    (r"\bsql|database|query|migrat", "Asking the database nicely. It answers in rows."),
    (r"\bui|css|design|theme|color|font", "Aligning pixels. They know what they did."),
    (r"\bgit|commit|branch|merge|rebase", "git commit -m 'it works, don't touch it'"),
    (r"\bagent|llm|model|prompt|token", "Counting tokens like a shopkeeper counts coins."),
]
THINK_JOKES_GENERIC = [
    "Compiling thoughts. No warnings so far.",
    "This would be faster with a smaller model. Or a bigger one.",
    "Pretending to be a stack machine for a moment.",
    "Somewhere, a semicolon is missing.",
    "Thinking in O(1) but feeling O(n²).",
    "The rubber duck is taking notes.",
]


def joke_for(topic: str) -> str:
    """A joke matching the topic, or a generic one when nothing matches."""
    text = (topic or "").lower()
    for pattern, joke in THINK_JOKES:
        if re.search(pattern, text):
            return joke
    return random.choice(THINK_JOKES_GENERIC)

SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


class ThinkingSpinner:
    def __init__(self):
        self._stop = threading.Event()
        self._thread = None
        self._msg = ""
        self._topic = ""
        self._start_time = 0.0

    def start(self, msg: str = "Thinking", topic: str = ""):
        self._stop.clear()
        self._msg = msg
        self._topic = topic or msg
        self._start_time = time.time()
        if _RICH:
            self._live = _RichLive(
                "", console=get_rich_console(), refresh_per_second=8, transient=True
            )
            self._live.start()
            self._thread = threading.Thread(target=self._run_rich, daemon=True)
        else:
            self._thread = threading.Thread(target=self._run_fallback, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        if _RICH and getattr(self, "_live", None) is not None:
            try:
                self._live.stop()
            except Exception:
                pass
            self._live = None
        else:
            sys.stderr.write("\r" + " " * 80 + "\r")
            sys.stderr.flush()

    def _frame_text(self) -> str:
        elapsed = time.time() - self._start_time
        pct = min(100, int(elapsed / 60 * 100))
        filled = pct // 5
        bar = "█" * filled + "░" * (20 - filled)
        mins = int(elapsed // 60)
        secs = int(elapsed % 60)
        time_str = f"{mins}m{secs:02d}s" if mins else f"{secs}s"
        max_quote = 40
        quote = _spinner_quote(elapsed, self._topic)
        quote_display = quote[:max_quote] + "..." if len(quote) > max_quote else quote
        emoji = THINK_EMOJI[int(elapsed / 0.6) % len(THINK_EMOJI)]
        return f"{emoji} {self._msg}... [{bar}] {pct}% {time_str}  {quote_display}"

    def _run_rich(self):
        from rich.text import Text as _Text

        while not self._stop.is_set():
            t = _Text()
            t.append(self._frame_text(), style="cyan")
            try:
                self._live.update(t)
            except Exception:
                pass
            time.sleep(0.15)

    def _run_fallback(self):
        i = 0
        last_quote = time.time()
        quote = joke_for(self._topic)
        while not self._stop.is_set():
            now = time.time()
            elapsed = now - self._start_time
            pct = min(100, int(elapsed / 60 * 100))
            filled = pct // 5
            bar = "█" * filled + "░" * (20 - filled)
            mins = int(elapsed // 60)
            secs = int(elapsed % 60)
            time_str = f"{mins}m{secs:02d}s" if mins else f"{secs}s"
            if now - last_quote > 3:
                quote = _spinner_quote(elapsed, self._topic)
                last_quote = now
            max_quote = 40
            quote_display = quote[:max_quote] + "..." if len(quote) > max_quote else quote
            emoji = THINK_EMOJI[i % len(THINK_EMOJI)]
            text = f"\r  {C.CYAN}{emoji}{C.RESET} {self._msg}... {C.DIM}[{bar}] {pct}% {time_str}{C.RESET}  {C.DIM}{quote_display}{C.RESET}"
            sys.stdout.write(text)
            sys.stdout.flush()
            i += 1
            time.sleep(0.3)


_SPINNER_QUOTE_IDX = {"i": 0}


def _spinner_quote(elapsed: float, topic: str = "") -> str:
    """Quote that rotates every ~3s without re-seeding random per frame.

    With a topic, the run's own joke leads and a classic quote follows, so
    the wait comments on the work instead of only on programming in general.
    """
    jokes = [joke_for(topic)] if topic else []
    pool = jokes + THINK_QUOTES
    idx = int(elapsed // 3)
    return pool[idx % len(pool)]


# ─── Streaming Markdown Renderer ─────────────────────────────────

class StreamingMarkdown:
    """Incremental markdown renderer for token-by-token streaming.

    rich backend: completed lines accumulate into a live-updating Markdown
    panel (true reflow, proper tables/code). Fallback: the original ANSI
    line renderer. Public API unchanged: start/feed/end.
    """

    def __init__(self, width: int = 78):
        self.width = width
        self._in_code = False
        self._buffer = ""
        self._started = False
        self._full_text = ""
        self._live = None
        self._console = get_rich_console() if _RICH else None

    def start(self):
        """Open the streaming response frame."""
        self._started = True
        if _RICH:
            from rich.markdown import Markdown as _Md

            self._live = _RichLive(
                _Md("", code_theme="monokai"),
                console=self._console,
                refresh_per_second=12,
                vertical_overflow="visible",
            )
            try:
                self._live.start()
            except Exception:
                self._live = None
            return
        border = C.BORDER
        print(f"\n{border}╭── {C.NEON_GREEN}{C.BOLD}Response{C.RESET}{border} {'─' * (self.width - 14)}╮{C.RESET}")

    def feed(self, token: str):
        """Feed a token into the renderer. Renders completed lines."""
        self._buffer += token
        if _RICH and self._live is not None:
            self._full_text += token
            try:
                from rich.markdown import Markdown as _Md

                self._live.update(_Md(self._full_text, code_theme="monokai"))
            except Exception:
                self._live = None  # degrade to line mode mid-stream
            return
        while '\n' in self._buffer:
            line, self._buffer = self._buffer.split('\n', 1)
            self._render_line(line)

    def _render_line(self, line: str):
        """Render a single completed line with markdown formatting."""
        stripped = line.strip()
        border = C.BORDER
        prefix = f"{border}│{C.RESET} "

        if stripped.startswith('```'):
            self._in_code = not self._in_code
            if self._in_code:
                lang = stripped[3:].strip()
                sys.stdout.write(f"{prefix} {C.DIM}{'─' * 40} {lang}{C.RESET}\n")
            else:
                sys.stdout.write(f"{prefix} {C.DIM}{'─' * 40}{C.RESET}\n")
            return

        if self._in_code:
            sys.stdout.write(f"{prefix}  {C.DIM}{line}{C.RESET}\n")
            return

        # Headers
        if stripped.startswith('### '):
            sys.stdout.write(f"{prefix} {C.CYAN}{C.BOLD}{stripped}{C.RESET}\n")
        elif stripped.startswith('## '):
            sys.stdout.write(f"{prefix} {C.CYAN}{C.BOLD}{stripped}{C.RESET}\n")
        elif stripped.startswith('# '):
            sys.stdout.write(f"{prefix} {C.NEON_CYAN}{C.BOLD}{stripped}{C.RESET}\n")
        # Bold
        elif '**' in stripped:
            clean = re.sub(r'\*\*(.+?)\*\*', rf"{C.BOLD}\1{C.RESET}", stripped)
            sys.stdout.write(f"{prefix} {clean}\n")
        # Inline code
        elif '`' in stripped and not stripped.startswith('```'):
            clean = re.sub(r'`(.+?)`', rf"{C.CYAN}\1{C.RESET}", stripped)
            sys.stdout.write(f"{prefix} {clean}\n")
        # List items
        elif re.match(r'^[-*]\s', stripped):
            sys.stdout.write(f"{prefix} {C.GREEN}•{C.RESET} {stripped[2:]}\n")
        elif re.match(r'^\d+\.\s', stripped):
            num = re.match(r'^(\d+\.)', stripped).group(1)
            sys.stdout.write(f"{prefix} {C.GREEN}{num}{C.RESET} {stripped[len(num)+1:]}\n")
        else:
            sys.stdout.write(f"{prefix} {line}\n")
        sys.stdout.flush()

    def end(self, latency_ms: float = 0, tokens: int = 0, cost_usd: float = 0):
        """Close the streaming frame with stats."""
        if _RICH and self._live is not None:
            try:
                self._live.stop()
            except Exception:
                pass
            self._live = None
            stats = f"{tokens:,} tok · {latency_ms:.0f}ms"
            if cost_usd > 0:
                stats += f" · ${cost_usd:.4f}"
            print(f"  {C.DIM}{stats}{C.RESET}")
            self._buffer = ""
            return
        if self._buffer.strip():
            self._render_line(self._buffer)
            self._buffer = ""
        border = C.BORDER
        stats = f"{C.DIM}{tokens:,} tok · {latency_ms:.0f}ms"
        if cost_usd > 0:
            stats += f" · ${cost_usd:.4f}"
        stats += C.RESET
        print(f"{border}╰{'─' * (self.width - 2)}╯{C.RESET}")
        print(f"  {stats}")


# ─── Diff Renderer ───────────────────────────────────────────────

def render_diff(old_content: str, new_content: str, filename: str, width: int = 78) -> str:
    """Render a colored unified diff between old and new content."""
    diff_lines = list(difflib.unified_diff(
        old_content.splitlines(keepends=True),
        new_content.splitlines(keepends=True),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
        lineterm=''
    ))
    if not diff_lines:
        return f"  {C.DIM}No changes{C.RESET}"

    out = []
    border = C.BORDER
    out.append(f"{border}╭── {C.NEON_AMBER}{C.BOLD}Diff: {filename}{C.RESET}{border} {'─' * max(1, width - len(filename) - 12)}╮{C.RESET}")
    for line in diff_lines:
        line = line.rstrip('\n')
        if line.startswith('+++') or line.startswith('---'):
            out.append(f"{border}│{C.RESET} {C.BOLD}{line}{C.RESET}")
        elif line.startswith('@@'):
            out.append(f"{border}│{C.RESET} {C.CYAN}{line}{C.RESET}")
        elif line.startswith('+'):
            out.append(f"{border}│{C.RESET} {C.GREEN}{line}{C.RESET}")
        elif line.startswith('-'):
            out.append(f"{border}│{C.RESET} {C.RED}{line}{C.RESET}")
        else:
            out.append(f"{border}│{C.RESET} {C.DIM}{line}{C.RESET}")
    out.append(f"{border}╰{'─' * (width - 1)}╯{C.RESET}")
    return '\n'.join(out)


def prompt_diff_approval() -> bool:
    """Ask user to approve a diff. Returns True if approved."""
    try:
        choice = input(f"  {C.NEON_AMBER}Apply?{C.RESET} [{C.GREEN}a{C.RESET}]pply / [{C.RED}r{C.RESET}]eject: ").strip().lower()
        return choice in ('a', 'apply', 'y', 'yes', '')
    except (EOFError, KeyboardInterrupt):
        return False


# ─── Thought Card ────────────────────────────────────────────────

def thought_card(thought: str, elapsed_s: Optional[float] = None, collapsed: bool = True):
    """Render a thinking/reasoning block, collapsed by default."""
    if not thought or not thought.strip():
        return
    border = C.BORDER
    timing = f" ({elapsed_s:.1f}s)" if elapsed_s is not None else ""
    header = f"💭 Thinking{timing}"
    if collapsed:
        lines = thought.strip().splitlines()
        preview = lines[0][:60] + ('...' if len(lines[0]) > 60 or len(lines) > 1 else '')
        print(f"  {C.DIM}{header}: {preview}{C.RESET}")
    else:
        print(f"{border}╭── {C.YELLOW}{header}{C.RESET}{border} {'─' * 50}╮{C.RESET}")
        for line in thought.strip().splitlines():
            print(f"{border}│{C.RESET}  {C.ITALIC}{C.DIM}{line}{C.RESET}")
        print(f"{border}╰{'─' * 72}╯{C.RESET}")
