"""Expandable tool cards: browse a session's tool output interactively.

Tool cards used to be one summary line each, with the full output only
reachable by re-running /tool log with an index. This adds a small
prompt_toolkit viewer over the _TOOL_LOG ring buffer: arrow keys move
between cards, Enter expands or collapses one in place, q quits.

The rendering is a pure function (render_cards) so it is testable without
a terminal; only browse() needs one, and it falls back to printing.
"""
from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, List

from jebat.repl.redact import redact
from jebat_cli_new.theme import C, USE_COLOR, _fit_label, _terminal_width, cprint, theme


def tool_failed(name: str, result: str) -> bool:
    if name == "execute_code" and result.startswith("{"):
        try:
            payload = json.loads(result)
        except ValueError:
            return True
        return payload.get("status") != "ok" or bool(payload.get("exit_code"))
    if name in ("terminal", "shell_exec"):
        code = re.search(r"\[exit (-?\d+)\]\s*$", result)
        if code:
            return int(code[1]) != 0
    if result.startswith(("Error", "Unknown tool:", "Unknown shared tool:", "Tool error", "Timeout after", "BLOCKED:", "REJECTED:", "Tool call cancelled", "Cancelled.",
                          "[TOOL_SCHEMA_ERROR", "[MCP_ERROR]", "There is no `")):
        return True
    if " blocked by " in result[:60]:
        return True
    return name == "mcp_call" and "is_error=True" in result.partition("\n")[0]


def _label(call):
    name = call["tool"]
    args = call["args"]
    field = {"read_file": "path", "write_file": "path", "list_dir": "path",
             "terminal": "command", "shell_exec": "command", "search_files": "pattern", "mcp_call": "tool",
             "patch": "path", "file_patch": "path", "find_code": "query", "todo": "action",
             "mcp_describe": "server"}.get(name)
    detail = args.get(field, "") if field and isinstance(args, dict) else ""
    title = {"find_code": "Find:", "write_file": "Edit:", "patch": "Edit:", "file_patch": "Edit:"}.get(name, name)
    return _fit_label(redact(f"{title}  {detail}".rstrip()), 180)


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
    source: str = ""

    def header(self, width):
        count = self.output.count("\n") + 1 if self.output else 0
        mark = "✓" if self.ok else "✗"
        toggle = "▾" if self.expanded else "▸"
        unit = "line" if count == 1 else "lines"
        suffix = f" · {self.ms:.0f} ms · {count} {unit}"
        if self.name == "find_code" and self.ok:
            suffix = " · " + self.output.partition("\n")[0]
        elif self.name in ("write_file", "patch", "file_patch") and self.output.startswith("--- before\n"):
            suffix = f" · +{self.output.count(chr(10) + '+') - 1} −{self.output.count(chr(10) + '-')} · {self.ms:.0f} ms"
        elif self.name in ("terminal", "shell_exec"):
            results = re.findall(r"\b\d+ (?:passed|failed|skipped|errors?)\b", self.output[-1024:])
            if results:
                suffix += " · " + ", ".join(results[-4:])
        if width < 44:
            suffix = f" · {count}L"
        label = _fit_label(self.label, max(1, width - len(suffix) - 7))
        return _fit_label(f"  {toggle} {mark} {label}{suffix}", width)


def _source_tokens(text):
    for token in re.split(r'''("[^"]*"|'[^']*'|\b(?:class|def|function|return|const|let|from|import|if|else|for|in|async|await|try|except|raise|while|true|false|None)\b)''', text):
        if not token:
            continue
        if token[0] in "'\"":
            style = "class:literal"
        elif token.isidentifier():
            style = "class:action"
        else:
            style = ""
        yield style, token


def detail_rows(card, width):
    """A card is rendered from saved output, never from another tool invocation."""
    from jebat_cli_new.workspace import safe_text

    text = safe_text(card.output).expandtabs(4)
    border = "class:placeholder"
    prefix = "  │ "
    if card.name == "find_code" and card.ok:
        for line in text.splitlines()[1:]:
            score = re.match(r"^([0-9]\.\d\d) (.+)$", line)
            if score:
                value = float(score[1])
                style = "class:success" if value >= .75 else "class:literal"
                bar = "━" * max(1, round(6 * value))
                yield [(border, "  ├─ "), (style, f"{bar:<6} {score[1]} "),
                       ("class:action underline", _fit_label(score[2], max(1, width - 18)))]
            else:
                yield [(border, "  │  └─ "), *_source_tokens(_fit_label(line.strip(), max(1, width - 9)))]
        return
    if card.source and card.name in ("execute_code", "terminal", "shell_exec"):
        for line in card.source.splitlines():
            yield [(border, prefix), *_source_tokens(line)]
    yield [(border, "  ├─ Output " + "─" * max(0, width - 13))]
    diff = text.startswith("--- before\n+++ after\n")
    old = new = 0
    for line in text.splitlines()[2 if diff else 0:]:
        if diff:
            hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line)
            if hunk:
                old, new = int(hunk[1]), int(hunk[2])
                yield [(border, prefix + line)]
                continue
            sign = line[:1]
            number = old if sign == "-" else new
            old += sign != "+"
            new += sign != "-"
            gutter = f"{prefix}{sign}{number:4} │ "
            if sign in ("+", "-"):
                yield [("class:success" if sign == "+" else "class:failed", gutter + line[1:])]
            else:
                yield [(border, gutter), *_source_tokens(line[1:])]
        elif card.name in ("read_file", "file_read") and len(line) < 1000:
            yield [(border, prefix), *_source_tokens(line)]
        else:
            style = "class:failed" if line.startswith(("Error:", "FAILED", "✗")) else ""
            yield [(border, prefix), (style, line)]
    yield [(border, f"  ╰─ {card.ms:.0f} ms · click header to fold")]


class TurnActivity:
    """Progress is based on calls the model actually issued, never predicted steps."""

    def __init__(self, panel=None, motion=True, transcript=None):
        self.panel = panel
        self.transcript = transcript if panel else None
        self.motion = motion
        self.started = time.monotonic()
        self.last_activity = self.started
        self.running = False
        self.recalled = 0
        self.tasks = []
        self.finished = []
        self.round = 0
        self.round_budget = 0
        self.output = []
        self.expanded = False
        self.source = ""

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
                "terminal": "Running command", "Find:": "Searching", "Edit:": "Editing"}.get(name, "Working")

    def start(self, args=None):
        self.running = True
        self.last_activity = time.monotonic()
        self.source = ""
        if self.transcript is not None and isinstance(args, dict):
            from jebat_cli_new.workspace import safe_text
            source = args.get("code") or args.get("command")
            if isinstance(source, str):
                self.source = safe_text(source).expandtabs(4)[:8192]
        self.output = []
        self.expanded = False
        if self.transcript is not None:
            return
        number = len(self.finished) + 1
        label = self.tasks[number - 1]
        width = max(12, _terminal_width() - 4)
        title = _fit_label(f"{number}/{len(self.tasks)}  {label}", width - 4)
        cprint(f"  {theme.border}╭─ {theme.accent}{title}{C.RESET}", flush=True)

    def running_panel(self, width, height):
        if not self.running or not self.source or width < 24 or height < 10:
            return []
        from prompt_toolkit.utils import get_cwidth
        tool = self.tasks[len(self.finished)].partition(" ")[0]
        language = "Python" if tool == "execute_code" else "Shell"
        title = f"  ╭─ {language} · running "
        accent = "class:action"
        rows = [(accent, "\n" + title + "─" * max(0, width - len(title) - 2) + "╮")]
        lines = self.source.splitlines()
        limit = max(1, min(9, height // 4))
        for line in lines[:limit]:
            line = _fit_label(line, width - 7)
            rows.append((accent, "\n  │ "))
            rows.extend(_source_tokens(line))
            rows.append((accent, " " * max(0, width - 6 - get_cwidth(line)) + "│"))
        extra = f" {len(lines) - limit} more lines " if len(lines) > limit else ""
        rows.append((accent, "\n  ╰─" + extra + "─" * max(0, width - 6 - len(extra)) + "╯"))
        return rows

    def finish(self, name, result, ms, ok, details=False):
        self.finished.append(ok)
        self.last_activity = time.monotonic()
        self.running = False
        if self.transcript is not None:
            if name == "execute_code" and result.startswith("{"):
                try:
                    payload = json.loads(result)
                except ValueError:
                    pass
                else:
                    result = "\n".join(str(payload[k]) for k in ("output", "error") if payload.get(k))
                    if "exit_code" in payload:
                        result += f"\n[exit {payload['exit_code']}]"
            text = redact(result[:65536]).rstrip("\n")
            if len(result) > 65536:
                text += "\n… output limited to 64 KiB"
            self.output = text.rsplit("\n", 20)[-20:] if text else []
            self.expanded = False
            self.transcript.add_card(ToolCard(self.tasks[len(self.finished)-1], text, ms, ok,
                                              details or not ok, name, self.source))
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

    def indicator(self, width):
        reset = C.RESET if USE_COLOR else ""
        elapsed = time.monotonic() - self.started
        spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(elapsed * 8) % 10] if self.motion else "●"
        phase = self.operation
        if self.running and phase != "Working":
            phase = "Working · " + phase
        budget = f"/{self.round_budget}" if self.round_budget else ""
        idle = int(time.monotonic() - self.last_activity)
        status = f"{elapsed:.1f}s · request {self.round}{budget}" if width >= 56 else f"{elapsed:.0f}s"
        last = f" · last activity {idle}s ago" if width >= 86 else f" · idle {idle}s"
        return f"  {theme.accent}{spin} {phase}{reset}  {theme.muted}{status}{last}{reset}"

    def thinking(self, width, height, *, focus=False, indicator=True):
        reset = C.RESET if USE_COLOR else ""
        rows = [self.indicator(width)] if indicator else []
        if self.tasks:
            done, total = len(self.finished), len(self.tasks)
            fill = done * 10 // total
            bar = "━" * fill + "─" * (10 - fill)
            rows.append(f"  {theme.accent}Tools · {done}/{total}{reset}  {bar}")
            if focus:
                if self.running and done < total:
                    rows.append("  └─ " + _fit_label(self.tasks[done], width - 6))
                return "\n".join(rows)
            count = min(6, max(1, height // 5))
            start = max(0, min(done - 1, total - count))
            stop = min(total, start + count)
            for i in range(start, stop):
                if i < done:
                    mark = f"{theme.success}✓" if self.finished[i] else f"{theme.error}✗"
                elif self.running and i == done:
                    mark = f"{theme.accent}●"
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
