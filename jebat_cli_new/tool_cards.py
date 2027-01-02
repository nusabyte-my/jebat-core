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
from jebat_cli_new.work_display import ActionRow, FRAMES, TestProgress, describe, first_change, phase, sources
from jebat_cli_new.theme import C, USE_COLOR, _fit_label, _terminal_width, cprint, theme


_EDITS = {"write_file", "file_write", "file_patch", "patch"}
_WEB = {"search_web", "web_search", "web_extract", "web_fetch", "browser_navigate", "browser_snapshot"}
_SHELL = {"terminal", "shell_exec"}
_WORK = _EDITS | _WEB | _SHELL | {
    "execute_code", "find_code", "read_file", "file_read", "search_files", "file_search",
    "diff_preview", "mcp_call",
}


def _payload(result):
    if result.startswith("{"):
        try:
            data = json.loads(result)
        except ValueError:
            return {}
        if isinstance(data, dict):
            return data
    return {}


def tool_failed(name: str, result: str) -> bool:
    if name == "execute_code" and result.startswith("{"):
        try:
            payload = json.loads(result)
        except ValueError:
            return True
        return payload.get("status") != "ok" or bool(payload.get("exit_code"))
    if name.startswith("git_") or name in _WEB or name in ("file_read", "file_write", "file_patch"):
        data = _payload(result)
        if data.get("error") or data.get("success") is False or data.get("exit_code"):
            return True
    if name in _SHELL:
        code = re.search(r"\[exit (-?\d+)\]\s*$", result)
        if code:
            return int(code[1]) != 0
    if result.startswith(("Error", "Unknown tool:", "Unknown shared tool:", "Tool error", "Timeout after", "BLOCKED:", "REJECTED:", "Tool call cancelled", "Cancelled.",
                          "[TOOL_SCHEMA_ERROR", "[MCP_ERROR]", "There is no `")):
        return True
    if " blocked by " in result[:60]:
        return True
    return name == "mcp_call" and "is_error=True" in result.partition("\n")[0]


def display_text(value):
    from jebat_cli_new.workspace import safe_text
    text = re.sub(r"(?i)(https?://)[^/\s@]+@", r"\1[redacted]@", str(value))
    text = re.sub(r"(?i)([?&](?:token|key|api_key|access_token|signature)=)[^&\s]+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(\b(?:\w+_)?(?:password|token|secret|api_key)=)\S+", r"\1[redacted]", text)
    return safe_text(text).expandtabs(4)


def _label(call):
    name = call["tool"]
    args = call["args"]
    field = {"read_file": "path", "write_file": "path", "list_dir": "path",
             "terminal": "command", "shell_exec": "command", "search_files": "pattern", "mcp_call": "tool",
             "patch": "path", "file_patch": "path", "find_code": "query", "todo": "action",
             "file_read": "path", "file_write": "path", "file_search": "pattern",
             "search_web": "query", "web_search": "query", "web_extract": "url",
             "web_fetch": "url", "browser_navigate": "url", "git_commit": "message",
             "git_diff": "target", "mcp_describe": "server"}.get(name)
    detail = args.get(field, "") if field and isinstance(args, dict) else ""
    title = "Edit:" if name in _EDITS else {"find_code": "Find:", "search_web": "Research:",
            "web_search": "Research:", "web_extract": "Extract:", "git_commit": "Git commit:"}.get(name, name)
    if name == "mcp_call" and isinstance(args, dict):
        nested = args.get("arguments")
        if isinstance(nested, str):
            nested = _payload(nested)
        query = (nested.get("query") or nested.get("url")) if isinstance(nested, dict) else ""
        detail = f"{args.get('server', '')}/{detail}" + (f" · {query}" if query else "")
    return _fit_label(display_text(f"{title}  {detail}".rstrip()), 180)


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
    preview: bool = False
    has_more: bool = False
    citations: tuple = ()
    change_ref: Any = None
    line: int | None = None
    narration: str = ''
    batch: str = ''
    tests: str = ''

    def header(self, width):
        count = self.output.count("\n") + 1 if self.output else 0
        mark = "✓" if self.ok else "✗"
        toggle = "▾" if self.expanded else "▸"
        unit = "line" if count == 1 else "lines"
        suffix = f" · {self.ms:.0f} ms · {count} {unit}"
        if self.name == "find_code" and self.ok:
            suffix = " · " + self.output.partition("\n")[0]
        elif self.name in _EDITS and self.output.startswith("--- before\n"):
            suffix = f" · +{self.output.count(chr(10) + '+') - 1} −{self.output.count(chr(10) + '-')} · {self.ms:.0f} ms"
        elif self.name in ("terminal", "shell_exec"):
            results = re.findall(r"\b\d+ (?:passed|failed|skipped|errors?)\b", self.output[-1024:])
            if results:
                suffix += " · " + ", ".join(results[-4:])
        if width < 44:
            suffix = f" · {count}L"
        title = self.label
        if self.expanded and self.source and self.name in _SHELL:
            from jebat_cli_new.console_session import is_check
            git = re.match(r"^\s*git\s+(commit|push|diff|add|status|log)\b", self.source)
            title = "Git " + git[1] if git else ("Run tests" if is_check(self.source) else "Shell")
        elif self.expanded and self.name == "execute_code":
            title = "Python"
        if self.line:
            title += f':{self.line}'
        label = _fit_label(title, max(1, width - len(suffix) - 12))
        if self.expanded and width >= 24:
            from prompt_toolkit.utils import get_cwidth
            text = _fit_label(f"  ╭─ {toggle} {mark} {label}{suffix} ", width - 1)
            return text + "─" * (width - 1 - get_cwidth(text)) + "╮"
        return _fit_label(f"  {toggle} {mark} {label}{suffix}", width)


def _display_result(name, result):
    if name not in _WEB and name not in ("file_read", "execute_code") and not name.startswith("git_"):
        return result
    data = _payload(result)
    if not data:
        return result
    if name == "execute_code":
        parts = [str(data[k]) for k in ("output", "error") if data.get(k)]
        if "exit_code" in data:
            parts.append(f"[exit {data['exit_code']}]")
        return "\n".join(parts) or result
    if data.get("error"):
        return f"Error: {data['error']}"
    if name == "file_read" and isinstance(data.get("lines"), list):
        return "\n".join(map(str, data["lines"]))
    if name.startswith("git_"):
        parts = [str(data[k]).rstrip() for k in ("stdout", "stderr") if data.get(k)]
        if data.get("commit_sha") and str(data["commit_sha"]) not in str(data.get("stdout", "")):
            parts.insert(0, f"{data['commit_sha']}  {data.get('message', '')}")
        return "\n".join(parts) or result
    if name in _WEB:
        if isinstance(data.get("results"), list):
            rows = []
            for hit in data["results"]:
                if isinstance(hit, dict):
                    rows.extend(str(hit[k]) for k in ("title", "url", "snippet") if hit.get(k))
                else:
                    rows.append(str(hit))
            return "\n".join(rows) or "No results"
        return "\n".join(str(data[k]) for k in ("title", "url", "content", "elements")
                         if data.get(k)) or result
    return result


def work_card(name, label, result, ms, ok, source="", *, mode="preview", change=None):
    text = display_text(_display_result(name, result)).rstrip("\n")
    if len(source) > 65536:
        source = source[:65536] + "\n… source truncated"
    if len(text) > 65536:
        text = text[:49152] + "\n… middle omitted · display limit 64 KiB\n" + text[-16384:]
    preview = ok and mode == "preview" and (name in _WORK or name.startswith("git_"))
    card = ToolCard(label, text, ms, ok, preview or mode == "full" or not ok, name, source, preview)
    card.narration = describe(name, source, label)
    if ok and name in _WEB:
        card.citations = tuple(sources(_payload(result)))
    if change is not None:
        from weakref import ref
        card.change_ref = ref(change)
    if name in _EDITS:
        card.line = first_change(text)
    elif name in ('read_file', 'file_read'):
        match = re.match(r'\s*(\d+)\s*\|', text)
        if match:
            card.line = int(match[1])
    if name in _SHELL and phase(name, source) == 'Testing':
        tests = TestProgress()
        for line in text.splitlines():
            tests.feed(line)
        card.tests = tests.summary()
    return card


def record_work(name, args, result, started, ok, *, change=None):
    """Direct REPL commands have no model turn to publish their results."""
    from jebat_cli_new.session_screen import current_screen

    screen = current_screen.get()
    if not screen or not screen.active or not screen.reader:
        return False
    from jebat_cli_new import jebat

    label = _label({"tool": name, "args": args})
    source = args.get("code") or args.get("command") or ""
    card = work_card(name, label, result, (time.monotonic() - started) * 1000, ok,
                     display_text(source), mode=jebat._CARD_MODE, change=change)
    transcript = screen.reader.busy["transcript"]
    transcript.add_card(card)
    if transcript.live:
        transcript.live.workspace.record('Command', f'{card.label} · {"ok" if ok else "failed"} · {card.ms:.0f} ms\n{card.output[:3200]}')
    return True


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


def _output_rows(card, text):
    if card.name == "find_code" and card.ok:
        for line in text.splitlines()[1:]:
            score = re.match(r"^([0-9]\.\d\d) (.+)$", line)
            if score:
                value = float(score[1])
                style = "class:success" if value >= .75 else "class:literal"
                bar = "━" * max(1, round(6 * value))
                yield [(style, f"{bar:<6} {score[1]} "), ("class:action underline", score[2])]
            else:
                yield [("class:placeholder", "└─ "), *_source_tokens(line.strip())]
        return
    diff = text.startswith("--- before\n+++ after\n")
    git_diff = card.name == "git_diff" or text.startswith("diff --git ")
    old = new = 0
    for line in text.splitlines()[2 if diff else 0:]:
        if diff:
            hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line)
            if hunk:
                old, new = int(hunk[1]), int(hunk[2])
                yield [("class:placeholder", line)]
                continue
            sign = line[:1]
            number = old if sign == "-" else new
            old += sign != "+"
            new += sign != "-"
            gutter = f"{sign}{number:4} │ "
            if sign in ("+", "-"):
                yield [("class:success" if sign == "+" else "class:failed", gutter + line[1:])]
            else:
                yield [("class:placeholder", gutter), *_source_tokens(line[1:])]
        elif card.name in ("read_file", "file_read") and len(line) < 1000:
            if card.line and line.lstrip().startswith((f'{card.line} |', f'{card.line}|')):
                yield [('class:action bold', '▶ '), *_source_tokens(line)]
            else:
                yield list(_source_tokens(line))
        elif git_diff and line.startswith(("+", "-")):
            yield [("class:success" if line[0] == "+" else "class:failed", line)]
        elif card.name in _WEB and line.startswith(("https://", "http://")):
            yield [("class:action underline", line)]
        else:
            style = "class:failed" if line.startswith(("Error:", "FAILED", "✗", "fatal:")) else ""
            yield [(style, line)]


def detail_rows(card, width):
    """Bound previews in terminal cells, including long single-line results."""
    from prompt_toolkit.utils import get_cwidth
    from jebat_cli_new.repl_console import _wrap_fragments

    border = "class:placeholder"
    inner = max(1, width - 6)
    card.has_more = False

    def box(parts):
        cells = sum(get_cwidth(value) for _, value in parts)
        return [(border, "  │ "), *parts, (border, " " * (inner - cells + 1) + "│")]

    def section(rows, limit):
        from itertools import islice
        wrapped = (line for row in rows for line, _ in _wrap_fragments(row, inner))
        if card.preview:
            for line in islice(wrapped, limit):
                yield box(line)
            if next(wrapped, None) is not None:
                card.has_more = True
                yield box([("class:literal", _fit_label("… more · click header to expand", inner))])
        else:
            for line in wrapped:
                yield box(line)

    if card.tests and card.name not in _SHELL:
        yield box([('class:literal bold', _fit_label(card.tests, inner))])
    if card.source:
        yield from section((_source_tokens(line) for line in card.source.splitlines()), 5)
    heading = "Changes" if card.output.startswith("--- before\n") else "Output"
    if card.name in _WEB:
        heading = "Sources"
    if card.name == "find_code":
        heading = "Matches"
    yield [(border, f"  ├─ {heading} " + "─" * max(0, width - 7 - len(heading)) + "┤")]
    if card.citations:
        for i, (number, source) in enumerate(card.citations):
            if card.preview and i == 3:
                card.has_more = True
                yield box([(border, _fit_label('… more sources · Alt+U', inner))])
                break
            for label, style in ((f'[{number}] {source.title}', 'class:action bold'), (source.url, 'class:action underline')):
                yield ActionRow(box([(style, _fit_label(label, inner))]), {1: ('source', number)})
            if source.excerpt:
                yield box([('', _fit_label(source.excerpt, inner))])
    if card.output and (not card.citations or not card.preview or card.name not in ('web_search', 'search_web')):
        if card.preview and card.name in _SHELL and card.output.count("\n") >= 9:
            tail = card.output.rsplit("\n", 6)[-6:]
            card.has_more = True
            yield box([("class:literal", _fit_label("… earlier output · click header to expand", inner))])
            yield from section(_output_rows(card, "\n".join(tail)), 9)
        else:
            yield from section(_output_rows(card, card.output), 9)
    elif not card.citations:
        yield box([(border, _fit_label("No output", inner))])
    yield [(border, "  ╰" + "─" * max(0, width - 4) + "╯")]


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
        self.names = []
        self.batches = {}
        self.tests = None
        self.location = ''
        self.finished = []
        self.round = 0
        self.round_budget = 0
        self.output = []
        self.expanded = False
        self.source = ""

    def begin_batch(self, calls):
        edits = [i for i, call in enumerate(calls) if call['tool'] in _EDITS]
        if len(edits) > 1:
            for pos, index in enumerate(edits):
                self.batches[len(self.tasks) + index] = f'Edit {pos + 1}/{len(edits)}'
        self.names.extend(call['tool'] for call in calls)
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
        return phase(self.names[len(self.finished)], self.source)

    def stream_line(self, line):
        line = display_text(line.rstrip())
        if self.tests is not None:
            self.tests.feed(line)
        self.output = [*self.output[-11:], line[:160]]
        self.last_activity = time.monotonic()

    def start(self, args=None):
        self.running = True
        self.last_activity = time.monotonic()
        self.source = ""
        if self.transcript is not None and isinstance(args, dict):
            source = args.get("code") or args.get("command") or args.get("query") or args.get("url")
            if self.tasks[len(self.finished)].startswith("Git commit:"):
                source = args.get("message")
            if isinstance(source, str):
                self.source = display_text(source)
        self.location = ''
        if isinstance(args, dict) and self.operation in ('Reading', 'Editing'):
            path = args.get('path') or args.get('filename')
            if path:
                self.location = display_text(path)
                if self.operation == 'Reading' and type(args.get('offset', 1)) is int:
                    self.location += f":{max(1, args.get('offset', 1))}"
        self.tests = TestProgress() if self.operation == 'Testing' else None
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
        language = {"execute_code": "Python", "Git": "Git commit", "Research:": "Research",
                    "Find:": "Find", "Extract:": "Extract", "browser_navigate": "Browser"}.get(tool, "Shell")
        if self.operation in ("Committing", "Pushing", "Testing"):
            language = self.operation
        title = f"  ╭─ {language} · running "
        accent = "class:action"
        rows = [(accent, "\n" + title + "─" * max(0, width - len(title) - 2) + "╮")]
        lines = self.source.split("\n", 10)
        limit = max(1, min(9, height // 4))
        for line in lines[:limit]:
            line = _fit_label(line, width - 7)
            rows.append((accent, "\n  │ "))
            rows.extend(_source_tokens(line))
            rows.append((accent, " " * max(0, width - 6 - get_cwidth(line)) + "│"))
        if self.output and not self.expanded:
            rows.append((accent, "\n  ├─ Output " + "─" * (width - 13) + "┤"))
            for line in self.output[-min(4, max(1, height // 7)):]:
                line = _fit_label(line, width - 7)
                rows.extend([(accent, "\n  │ "), ("", line), (accent, " " * (width - 6 - get_cwidth(line)) + "│")])
        extra = " more lines " if len(lines) > limit else ""
        rows.append((accent, "\n  ╰─" + extra + "─" * max(0, width - 6 - len(extra)) + "╯"))
        return rows

    def finish(self, name, result, ms, ok, details=False, *, change=None):
        self.finished.append(ok)
        self.last_activity = time.monotonic()
        self.running = False
        if self.transcript is not None:
            from jebat_cli_new import jebat
            source = self.source if name in _SHELL or name == "execute_code" else ""
            card = work_card(name, self.tasks[len(self.finished)-1], result, ms, ok, source,
                             mode="full" if details else jebat._CARD_MODE, change=change)
            card.batch = self.batches.get(len(self.finished)-1, '')
            self.output = card.output.rsplit("\n", 20)[-20:] if card.output else []
            self.expanded = False
            self.transcript.add_card(card)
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
            yield self.location or self.tasks[done]
            if self.tests and (summary := self.tests.summary()):
                yield summary
        else:
            yield f"Thinking · request {self.round}"
        if total:
            yield f"{done}/{total} tools · {self.finished.count(False)} failed"
        if self.recalled:
            yield f"{self.recalled} recalled"

    def indicator(self, width):
        reset = C.RESET if USE_COLOR else ""
        elapsed = time.monotonic() - self.started
        phase = self.operation
        frames = FRAMES.get(phase, '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏')
        spin = frames[int(elapsed * 8) % len(frames)] if self.motion else '●'
        if self.running and self.location:
            phase += ' · ' + _fit_label(self.location, max(8, width - 72))
        if self.running and phase != "Working":
            phase = "Working · " + phase
        phase = _fit_label(phase, max(8, width - 8))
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
            if self.running and self.tests and (summary := self.tests.summary()):
                rows.append(f'  {theme.accent}Tests{reset}  ' + _fit_label(summary, width - 10))
            if self.running and self.transcript is not None:
                reason = describe(self.names[done], self.source, self.tasks[done])
                if reason:
                    rows.append('  ' + _fit_label(reason, width - 4))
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
        # Todo / swarm display
        live = None
        if self.transcript is not None and hasattr(self.transcript, 'live'):
            live = self.transcript.live
        if live and live.pending:
            rows.append(f"  {theme.accent}TODO · {len(live.pending)} open{reset}")
            for task_row in live.task_rows[:4]:
                rows.append(f"  {theme.muted}├─ {task_row}{reset}")
            if len(live.pending) > 4:
                rows.append(f"  {theme.muted}└─ … {len(live.pending) - 4} more · /todo{reset}")
        if live:
            run = swarm.current()
            if run and run.tasks:
                active = [t for t in run.tasks if t.state() == 'running']
                waiting = [t for t in run.tasks if t.state() == 'waiting']
                if active or waiting:
                    rows.append(f"  {theme.accent}Swarm · {len(run.tasks)} tasks ({len(active)} running){reset}")
                    for task in active[:3]:
                        rows.append(f"  {theme.success}├─ ● {task.id} · {_fit_label(task.prompt[:60], width - 16)}{reset}")
                    for task in waiting[:2]:
                        rows.append(f"  {theme.accent}├─ □ {task.id} · {_fit_label(task.prompt[:60], width - 16)}{reset}")
                    remaining = len(run.tasks) - len(active[:3]) - len(waiting[:2])
                    if remaining > 0:
                        rows.append(f"  {theme.muted}└─ … {remaining} more · /swarm status{reset}")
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
