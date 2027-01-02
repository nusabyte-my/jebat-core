"""Expandable tool cards: browse a session's tool output interactively.

Tool cards used to be one summary line each, with the full output only
reachable by re-running /tool log with an index. This adds a small
prompt_toolkit viewer over the _TOOL_LOG ring buffer: arrow keys move
between cards, Enter expands or collapses one in place, q quits.

The rendering is a pure function (render_cards) so it is testable without
a terminal; only browse() needs one, and it falls back to printing.
"""
from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, List

from jebat.repl.redact import redact
from jebat_cli_new.theme import C, USE_COLOR, _fit_label, _terminal_width, cprint, theme


def tool_failed(name: str, result: str) -> bool:
    if name == "terminal":
        code = re.search(r"\[exit (-?\d+)\]\s*$", result)
        if code:
            return int(code[1]) != 0
    if result.startswith(("Error", "Unknown tool:", "Unknown shared tool:", "Tool error", "Timeout after", "BLOCKED:", "REJECTED:", "Tool call cancelled",
                          "[TOOL_SCHEMA_ERROR", "[MCP_ERROR]", "There is no `")):
        return True
    if " blocked by " in result[:60]:
        return True
    return name == "mcp_call" and "is_error=True" in result.partition("\n")[0]


def _label(call):
    name = call["tool"]
    args = call["args"]
    field = {"read_file": "path", "write_file": "path", "list_dir": "path",
             "terminal": "command", "search_files": "pattern", "mcp_call": "tool",
             "mcp_describe": "server"}.get(name)
    detail = args.get(field, "") if field and isinstance(args, dict) else ""
    return _fit_label(redact(f"{name}  {detail}".rstrip()), 180)


@dataclass(eq=False)
class ToolGroup:
    name: str
    cards: list
    expanded: bool = False

    def header(self, width):
        total = len(self.cards)
        failed = sum(not card.ok for card in self.cards)
        label = {"read_file": f"Read {total} files", "search_files": f"{total} searches",
                 "terminal": f"{total} commands"}.get(self.name, f"{self.name} × {total}")
        status = f"{failed} failed" if failed else "✓"
        mark = "▾" if self.expanded else "▸"
        return _fit_label(f"  {mark} {label} · {status} · {sum(card.ms for card in self.cards):.0f} ms", width)


@dataclass(eq=False)
class ToolCard:
    label: str
    output: str
    ms: float
    ok: bool
    expanded: bool = False
    name: str = ""

    def header(self, width):
        count = self.output.count("\n") + 1 if self.output else 0
        mark = "✓" if self.ok else "✗"
        toggle = "▾" if self.expanded else "▸"
        unit = "line" if count == 1 else "lines"
        suffix = f" · {self.ms:.0f} ms · {count} {unit}"
        if self.name == "terminal":
            results = re.findall(r"\b\d+ (?:passed|failed|skipped|errors?)\b", self.output[-1024:])
            if results:
                suffix += " · " + ", ".join(results[-4:])
        if width < 44:
            suffix = f" · {count}L"
        label = _fit_label(self.label, max(1, width - len(suffix) - 7))
        return _fit_label(f"  {toggle} {mark} {label}{suffix}", width)


class TurnActivity:
    """Progress is based on calls the model actually issued, never predicted steps."""

    def __init__(self, panel=None, motion=True, transcript=None):
        self.panel = panel
        self.transcript = transcript if panel else None
        self.motion = motion
        self.started = time.monotonic()
        self.running = False
        self.recalled = 0
        self.tasks = []
        self.finished = []
        self.round = 0
        self.output = []
        self.expanded = False

    def begin_batch(self, calls):
        self.tasks.extend(_label(call) for call in calls)
        if len(calls) > 1 and not self.panel:
            width = _terminal_width()
            cprint(f"  {theme.accent}TODO{C.RESET}  Tools · {len(self.finished)}/{len(self.tasks)}")
            for label in self.tasks[len(self.finished):][:6]:
                cprint(f"  {theme.muted}├─ □{C.RESET} {_fit_label(label, width - 9)}")
            if len(calls) > 6:
                cprint(f"  {theme.muted}└─ … {len(calls) - 6} more{C.RESET}")

    @property
    def operation(self):
        if not self.running or len(self.finished) >= len(self.tasks):
            return "Thinking…"
        label = self.tasks[len(self.finished)]
        name = label.partition(" ")[0]
        if name == "terminal" and re.search(r"\b(test|pytest|jest|vitest|unittest|check|spec)\b", label):
            return "Testing"
        return {"read_file": "Reading", "list_dir": "Listing", "search_files": "Searching",
                "write_file": "Editing", "patch": "Editing", "file_patch": "Editing",
                "terminal": "Running command"}.get(name, "Working")

    def start(self):
        self.running = True
        self.output = []
        self.expanded = False
        if self.transcript is not None:
            return
        number = len(self.finished) + 1
        label = self.tasks[number - 1]
        width = max(12, _terminal_width() - 4)
        title = _fit_label(f"{number}/{len(self.tasks)}  {label}", width - 4)
        cprint(f"  {theme.border}╭─ {theme.accent}{title}{C.RESET}", flush=True)

    def finish(self, name, result, ms, ok, details=False):
        self.finished.append(ok)
        self.running = False
        if self.transcript is not None:
            text = redact(result[:65536]).rstrip("\n")
            if len(result) > 65536:
                text += "\n… output limited to 64 KiB"
            self.output = text.rsplit("\n", 20)[-20:] if text else []
            self.expanded = False
            self.transcript.add_card(ToolCard(self.tasks[len(self.finished)-1], text, ms, ok, details, name))
            return
        width = max(12, _terminal_width() - 6)
        total = result.count("\n") + 1 if result else 0
        preview = details or not ok or name in ("terminal", "search_files", "list_dir")
        self.output = []
        self.expanded = False
        if preview and result:
            limit = 20 if details else 6
            rows = redact(result).rstrip("\n").rsplit("\n", 20)
            self.output = [_fit_label(row, width) for row in rows[-20:]]
            if total > limit:
                cprint(f"  {theme.border}│ {theme.muted}… {total - limit} earlier lines · Ctrl+O cards{C.RESET}")
            for row in self.output[-limit:]:
                cprint(f"  {theme.border}│ {C.RESET}{row}")
        mark = f"{theme.success}✓" if ok else f"{theme.error}✗"
        unit = "line" if total == 1 else "lines"
        cprint(f"  {theme.border}╰─ {mark}{C.RESET} {ms:.0f} ms · {total} {unit}")

    def short_status(self):
        done, total = len(self.finished), len(self.tasks)
        if self.running and done < total:
            yield self.tasks[done]
        else:
            yield f"Thinking · request {self.round}"
        if total:
            yield f"{done}/{total} tools · {self.finished.count(False)} failed"
        if self.recalled:
            yield f"{self.recalled} recalled"

    def thinking(self, width, height):
        reset = C.RESET if USE_COLOR else ""
        elapsed = time.monotonic() - self.started
        spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(elapsed * 8) % 10] if self.motion else "●"
        phase = self.operation
        if self.running and phase != "Working":
            phase = "Working · " + phase
        rows = [f"  {theme.accent}{spin} {phase}{reset}  {theme.muted}{elapsed:.1f}s · request {self.round}{reset}"]
        if self.tasks:
            done, total = len(self.finished), len(self.tasks)
            fill = done * 10 // total
            bar = "━" * fill + "─" * (10 - fill)
            rows.append(f"  {theme.accent}Tools · {done}/{total}{reset}  {bar}")
            count = min(6, max(1, height // 5))
            start = max(0, min(done - 1, total - count))
            stop = min(total, start + count)
            for i in range(start, stop):
                if i < done:
                    mark = f"{theme.success}✓" if self.finished[i] else f"{theme.error}✗"
                elif self.running and i == done:
                    mark = f"{theme.accent}{spin}"
                else:
                    mark = f"{theme.muted}□"
                branch = "└─" if i == total - 1 else "├─"
                rows.append(f"  {branch} {mark}{reset} {_fit_label(self.tasks[i], width - 9)}")
            if total > stop:
                rows.append(f"  └─ … {total - stop} more")
            if self.output:
                rows.append(f"  {theme.muted}Ctrl+O {'collapse' if self.expanded else 'expand'} output{reset}")
                if self.expanded:
                    count = max(1, height // 2 - len(rows))
                    rows.extend("    " + _fit_label(row, width - 6) for row in self.output[-count:])
        return "\n".join(rows)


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
    expanded = {selected} if entries[selected]["name"].startswith("skill://") else set()
    offset = 0
    bindings = KeyBindings()

    @bindings.add("pageup")
    @bindings.add("pagedown")
    def _page(event):
        nonlocal offset
        step = max(1, event.app.output.get_size().rows - 6)
        limit = len(entries[selected].get("result", "").splitlines()) - 1
        offset = max(0, min(limit, offset + (step if event.key_sequence[0].key == "pagedown" else -step)))
        expanded.add(selected)
        event.app.invalidate()

    @bindings.add("up")
    @bindings.add("k")
    def _up(event) -> None:
        nonlocal selected, offset
        offset = 0
        selected = (selected - 1) % len(entries)
        event.app.invalidate()

    @bindings.add("down")
    @bindings.add("j")
    def _down(event) -> None:
        nonlocal selected, offset
        offset = 0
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
        height = max(2, session.app.output.get_size().rows - 4)
        if selected in expanded and (offset or entries[selected]["name"].startswith("skill://")):
            entry = entries[selected]
            lines = entry["result"].splitlines()
            rows = [f"{entry['name']} · {offset + 1}/{len(lines)}"]
            rows.extend(_fit_label(line, width - 1) for line in lines[offset:offset + height - 1])
        else:
            rows = render_cards(entries, selected, expanded, width=width - 1)
            index = next(i for i, row in enumerate(rows) if row.startswith("❯"))
            start = max(0, min(index, len(rows) - height))
            rows = rows[start:start + height]
        rows.append("↑↓ move · Enter expand · PgUp/PgDn scroll · q quit")
        return HTML("\n".join(_escape(r) for r in rows))

    session: PromptSession = PromptSession(key_bindings=bindings, bottom_toolbar=toolbar)
    session.prompt("tool cards ❯ ", bottom_toolbar=toolbar)


def _escape(text: str) -> str:
    """Tool output is untrusted for HTML markup in the toolbar."""
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
