"""Keyboard-first command palette for the canonical JEBAT console.

The palette is deliberately independent from the agent runtime: it resolves a
command string, then the existing REPL dispatcher executes it. Non-interactive
terminals retain the numbered picker fallback.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jebat_cli_new.theme import SessionPanel


@dataclass(frozen=True, slots=True)
class PaletteCommand:
    name: str
    description: str
    usage: str = ""

    @property
    def needs_argument(self) -> bool:
        return "<" in self.usage or self.usage.startswith("[")


def pick_from_list(
    items: Sequence[tuple[str, str]],
    title: str = "",
    *,
    interactive: bool | None = None,
    input_fn: Callable[[str], str] = input,
) -> str | None:
    """Pick one (value, label) row with arrows + type-to-filter, or a number.

    The same control is used for choosing a provider, a model, a theme or a
    session: one list component instead of a bespoke prompt per command.
    Returns the VALUE of the chosen row, or None on cancel.

    interactive: force the key UI (True) or the numbered fallback (False);
    None decides from whether stdin is a terminal.
    """
    import sys

    items = list(items)
    if not items:
        return None
    if interactive is None:
        interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not interactive:
        if title:
            print(f"  {title}")
        for i, (_, label) in enumerate(items, 1):
            print(f"  {i:>2}. {label}")
        try:
            raw = input_fn("  pick # (blank = cancel): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(items):
            return items[int(raw) - 1][0]
        return None

    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.formatted_text import FormattedText
        from prompt_toolkit.key_binding import KeyBindings
    except Exception:
        return pick_from_list(items, title, interactive=False, input_fn=input_fn)

    selected = 0
    bindings = KeyBindings()

    def matches(text: str):
        query = text.strip().lower()
        if not query:
            return items
        return [row for row in items if query in row[1].lower() or query in row[0].lower()]

    @bindings.add("up")
    @bindings.add("c-p")
    def _up(event) -> None:
        nonlocal selected
        selected = (selected - 1) % max(1, len(matches(event.current_buffer.text)))
        event.app.invalidate()

    @bindings.add("down")
    @bindings.add("c-n")
    @bindings.add("tab")
    def _down(event) -> None:
        nonlocal selected
        selected = (selected + 1) % max(1, len(matches(event.current_buffer.text)))
        event.app.invalidate()

    @bindings.add("enter")
    def _accept(event) -> None:
        rows = matches(event.current_buffer.text)
        if rows:
            event.app.exit(result=rows[min(selected, len(rows) - 1)][0])

    @bindings.add("c-c")
    @bindings.add("escape")
    def _cancel(event) -> None:
        event.app.exit(result=None)

    def toolbar() -> FormattedText:
        rows = matches(session.default_buffer.text)
        lines = FormattedText()
        if title:
            lines.append(("bold", f"{title}\n"))
        if not rows:
            lines.append(("fg:ansired", "No matches · Backspace to edit · Esc cancel"))
            return lines
        window = 10
        selected_row = min(selected, len(rows) - 1)
        start = max(0, min(selected_row - window // 2, max(0, len(rows) - window)))
        for index in range(start, min(len(rows), start + window)):
            label = rows[index][1]
            lines.append(_picker_row(label, index == selected_row))
            lines.append(("", "\n"))
        lines.append(("bold", "↑↓ move · type to filter · Enter pick · Esc cancel"))
        return lines

    session: PromptSession = PromptSession(key_bindings=bindings, bottom_toolbar=toolbar)
    try:
        return session.prompt("pick ❯ ")
    except (EOFError, KeyboardInterrupt):
        return None


def _picker_row(label: str, selected: bool) -> tuple[str, str]:
    return ("reverse", f"❯ {label}") if selected else ("noreverse", f"  {label}")


def _fuzzy(text: str, query: str) -> bool:
    """Ordered-subsequence match, so `rcr` finds `repl_console.py`."""
    pos = 0
    for ch in query:
        pos = text.find(ch, pos)
        if pos < 0:
            return False
        pos += 1
    return True


def _project_files(root, limit: int = 400):
    """Files under root, skipping .git and anything gitignored.

    git ls-files is exact when it works (it already excludes ignored files);
    outside a repo it falls back to a plain walk with the noisy dirs skipped.
    """
    from pathlib import Path
    import subprocess

    root = Path(root)
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"],
                             cwd=root, capture_output=True, text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            return [root / line for line in out.stdout.splitlines()][:limit]
    except Exception:
        pass
    skip = {".git", "node_modules", ".venv", "__pycache__", ".next", "dist", "build"}
    files = []
    for path in root.rglob("*"):
        if any(part in skip for part in path.parts):
            continue
        if path.is_file():
            files.append(path)
            if len(files) >= limit:
                break
    return files


ARGUMENTS = {
    "/advisor": "classify|verify|score <text> [options]",
    "/apikey": "<name>:<key>",
    "/brainstorm": "[mode:]<topic>",
    "/commit": "<message>",
    "/continue": "[session-id]",
    "/cost": "<model> <tokens>",
    "/delegate": "<agent>:<task>",
    "/diff": "[path]",
    "/export": "[output-path]",
    "/mem+": "<key> <value>",
    "/memory+": "<key> = <value>",
    "/mode": "<mode>",
    "/model": "[model-or-number]",
    "/ports": "[host]",
    "/provider": "[add|remove|test|provider-id]",
    "/recall": "[query]",
    "/scaffold": "<framework> [name]",
    "/scan": "[path]",
    "/search": "<query>",
    "/skill": "<name>",
    "/unskill": "[name]",
    "/mcp": "[check [server]]",
    "/skin": "<skin>",
    "/studio": "build|spec|ideas|character|npc|balance|audit|godot|export|playtest|tools ...",
    "/cyber": "scan|orchestrate|subs|dns|headers|ssl|cve|secrets|sbom|shodan|breach <target>",
    "/menu": "",
    "/swarm": "<task>",
    "/task": "<id>",
    "/tools": "[list|call <name> --args '{...}' [--yolo]]",
    "/tool": "[list|call <name> --args '{...}' [--yolo]]",
    "/validate": "<string>",
}


def fuzzy_match(query: str, text: str) -> bool:
    """Match ordered query characters, ignoring case and the leading slash."""
    query = query.lower().strip().lstrip("/")
    if not query:
        return True
    position = 0
    for char in text.lower():
        if position < len(query) and char == query[position]:
            position += 1
    return position == len(query)


def filter_commands(
    entries: Sequence[tuple[str, str]], query: str
) -> list[PaletteCommand]:
    """Return palette rows matching either a command or its description."""
    return [
        PaletteCommand(name, description, ARGUMENTS.get(name, ""))
        for name, description in entries
        if fuzzy_match(query, name) or fuzzy_match(query, description)
    ]


def interactive_palette(
    entries: Sequence[tuple[str, str]], initial: str = "/"
) -> str | None:
    """Select a command with filtering, arrows, Enter and Escape.

    Enter on a bare or partial command selects the highlighted row. Commands
    with arguments are completed in the same input rather than being executed
    prematurely. Returns the exact command line for the normal REPL dispatcher.
    """
    from prompt_toolkit import PromptSession
    from prompt_toolkit.formatted_text import FormattedText
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.styles import Style

    selected = 0
    bindings = KeyBindings()

    def rows(buffer_text: str) -> list[PaletteCommand]:
        query = buffer_text.split(maxsplit=1)[0] if buffer_text.startswith("/") else ""
        return filter_commands(entries, query)

    @bindings.add("up")
    @bindings.add("s-tab")
    def previous(event) -> None:
        nonlocal selected
        matches = rows(event.current_buffer.text)
        if matches:
            selected = (selected - 1) % len(matches)

    @bindings.add("down")
    @bindings.add("tab")
    def following(event) -> None:
        nonlocal selected
        matches = rows(event.current_buffer.text)
        if matches:
            selected = (selected + 1) % len(matches)

    @bindings.add("enter")
    def accept(event) -> None:
        nonlocal selected
        text = event.current_buffer.text.strip()
        matches = rows(event.current_buffer.text)
        if not matches:
            if " " in text:
                event.current_buffer.validate_and_handle()
            return
        exact = next((item for item in matches if item.name == text.split(maxsplit=1)[0]), None)
        chosen = exact or matches[min(selected, len(matches) - 1)]
        if exact and (" " in text or not chosen.needs_argument):
            event.current_buffer.validate_and_handle()
            return
        event.current_buffer.text = chosen.name + (" " if chosen.needs_argument else "")
        event.current_buffer.cursor_position = len(event.current_buffer.text)
        selected = 0
        if not chosen.needs_argument:
            event.current_buffer.validate_and_handle()

    def toolbar() -> FormattedText:
        text = session.default_buffer.text
        if not text.startswith("/"):
            return FormattedText()
        matches = rows(text)
        lines = FormattedText([("bold", "↑↓ select · Enter choose · type filter · Esc cancel")])
        if not matches:
            lines.append(("fg:ansired", "\nNo matching command"))
        else:
            selected_row = min(selected, len(matches) - 1)
            for index, item in enumerate(matches[:12]):
                usage = f" {item.usage}" if item.usage else ""
                label = f"{item.name}{usage} — {item.description}"
                lines.append(("", "\n"))
                lines.append(_picker_row(label, index == selected_row))
        return lines

    style = Style.from_dict({"bottom-toolbar": "noreverse"})
    session: PromptSession = PromptSession(
        key_bindings=bindings,
        bottom_toolbar=toolbar,
        style=style,
        refresh_interval=0.1,
    )
    try:
        result = session.prompt("❯ ", default=initial).strip()
    except (EOFError, KeyboardInterrupt):
        return None
    return result or None


def choose_command(
    entries: Sequence[tuple[str, str]],
    *,
    interactive: bool = True,
    input_fn: Callable[[str], str] = input,
) -> tuple[str, str] | None:
    """Return `(command, arguments)` using the terminal-appropriate picker."""
    if interactive:
        command = interactive_palette(entries)
        if not command:
            return None
        parts = command.split(maxsplit=1)
        return parts[0], parts[1] if len(parts) > 1 else ""

    matches = filter_commands(entries, "")
    for index, item in enumerate(matches, 1):
        print(f"  {index:>2}. {item.name:<16} {item.description}")
    try:
        choice = input_fn("  Pick command (number or /name): ").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if not choice:
        return None
    if choice.isdigit() and 1 <= int(choice) <= len(matches):
        return matches[int(choice) - 1].name, ""
    selected = filter_commands(entries, choice)
    if choice.startswith("/") and selected:
        exact = next((item for item in selected if item.name == choice), selected[0])
        return exact.name, ""
    return None


_CHAT_WORDS = """
since similar single simplify simple please explain project problem example
create change check compare complete compile component completion configuration
implement improve install instructions interactive interface investigate
debug describe design details different directory documentation dependencies
review refactor rename repair replace remove response results restart running
search setup session show should skills source start status summary suggest
tests testing terminal theme thinking tools update using validate verify
working would could without where which while when what with before after
between because about again another better build branch button error errors
feature files function finish format from help issue keyboard latest list
local message model more next open output prompt provider quick question
request right select sidebar support system tasks version word write
""".split()


def _chat_words(history, entries):
    from jebat.repl.redact import redact

    words = {}

    def collect(text):
        for match in re.finditer(r'(?<!\S)[^\W\d_]{4,32}(?=[.,?!;:]?(?:\s|$))', text):
            word = match.group()
            words.setdefault(word.lower(), word)

    for message in reversed(history or ()):
        if not message.lstrip().startswith(('/', '!', '@')):
            collect(redact(message[:2048]))
    for word in _CHAT_WORDS:
        words.setdefault(word, word)
    for name, description in entries:
        collect(name.lstrip('/') + ' ' + description.lower())
    return words


def _word_ending(text, words):
    if not text or not text[-1].isalpha() or text.lstrip().startswith(('/', '!', '@')):
        return ''
    part = text[-33:].split()[-1]
    if not 3 <= len(part) < 32 or not part.isalpha():
        return ''
    prefix = part.lower()
    if prefix in words:
        return ''
    for key, word in words.items():
        if key.startswith(prefix):
            tail = word[len(part):]
            return tail.upper() if part.isupper() else tail
    return ''


def prompt_with_autocomplete(
    entries: Sequence[tuple[str, str]],
    prompt: str = "❯ ",
    history: list[str] | None = None,
    on_viewer: Callable[[], None] | None = None,
    status_bar: Callable[[], str] | None = None,
    arg_completers: dict[str, Callable[[], Sequence[str]]] | None = None,
    busy_flag: dict | None = None,
    queued_buffer: list | None = None,
    panel: SessionPanel | None = None,
    show_home: bool = False,
    transcript=None,
    startup=None,
    actions=(),
    initial="",
    agent_label: str = "",
    on_switch: Callable[[str], None] | None = None,
) -> str:
    """Read a line with inline suggestions for `/commands` and `@files`.

    opencode-style: suggestions appear as you type rather than after you
    press Enter. `/` completes command names from `entries`; `@` completes
    workspace paths with directories suffixed by `/`. Falls back to plain
    input() when prompt_toolkit is unavailable (e.g. piped input).

    on_viewer, when given, is bound to Ctrl+O (the tool-card viewer), and
    status_bar, when given, renders as the prompt's bottom toolbar -- the
    prompt and its state are one component. arg_completers maps a command
    to a function returning its argument choices (`/model` -> models).
    """
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.application import get_app, run_in_terminal
        from prompt_toolkit.auto_suggest import AutoSuggest, Suggestion
        from prompt_toolkit.completion import merge_completers, Completer, Completion
        from prompt_toolkit.filters import Condition, has_completions, is_done
        from prompt_toolkit.layout import ConditionalContainer, FormattedTextControl, HSplit, VSplit, Window
        from prompt_toolkit.layout.dimension import Dimension
        from prompt_toolkit.mouse_events import MouseButton, MouseEventType
        from prompt_toolkit.formatted_text import ANSI, to_formatted_text
        from prompt_toolkit.styles import Style
        from prompt_toolkit.history import InMemoryHistory
        from prompt_toolkit.key_binding import KeyBindings
    except Exception:
        return input(prompt)

    import asyncio
    import time
    from functools import lru_cache
    from jebat_cli_new.theme import USE_COLOR, _fit_label
    from jebat_cli_new.live_console import clean_reply

    live = panel.live if panel else None
    from jebat_cli_new.inspectors import Inspector
    from jebat_cli_new.work_display import ActionRow
    from jebat_cli_new.chat_render import linked_row
    inspector = Inspector(live, panel, entries, busy_flag is not None) if live else None
    composer = live.composer if live else None
    notice = ''
    inspecting = Condition(lambda: bool(inspector and inspector.kind))
    links = {}
    selected = None
    dismissed = False

    mcp = panel.mcp if panel else None
    health = getattr(mcp, "health", None)

    def inventory_state():
        return (mcp.status, health.revision if health else 0) if mcp else None

    def side_width():
        size = get_app().output.get_size()
        return panel.width(size.columns, size.rows) if panel else 0

    @lru_cache(maxsize=1)
    def sidebar(width, height, state, sections):
        return ANSI(panel.sidebar(width, height, sections))

    def side_text():
        size = get_app().output.get_size()
        rendered = sidebar(side_width(), size.rows - int(bool(status_bar)), inventory_state(),
                           live.sidebar() if live else ())
        if not inspector:
            return rendered
        from prompt_toolkit.formatted_text.utils import split_lines
        targets = {'Loaded skills': 'skills', 'MCP': 'mcp', 'TODO': 'tasks',
                   'Subagents': 'agents', 'Session': 'memory', 'Context': 'model',
                   'Workspace Pulse': 'pulse', 'Pencak': 'phases', 'Model': 'model'}
        result = []
        target = None
        for line in split_lines(to_formatted_text(rendered)):
            label = ''.join(part[1] for part in line).lstrip('│ ')
            if not label:
                target = None
            target = next((op for name, op in targets.items() if label.startswith(name)), target)
            if result:
                result.append(('', '\n'))
            if target:
                result.extend((style, text, open_mouse(target)) for style, text in line)
            else:
                result.extend(line)
        return result

    @lru_cache(maxsize=1)
    def welcome(columns, rows, side, hidden, update, mcp, briefing):
        width = columns - side
        title = panel.welcome(width, rows, compact=not side) if panel else ""
        if startup and rows >= 12:
            report = startup.report(width, brief=rows < 18)
            title = f"{title}\n\n{report}" if title else report
        if briefing and rows >= 13:
            room = max(1, rows - title.count('\n') - 7)
            title += '\n\n' + '\n'.join('  ' + _fit_label(row, width - 4) for row in briefing[:room])
        elif rows >= 27 and width >= 64:
            title += '\n\n' + 'Tip: Type /skill to filter skills or @ to pick a file.'.center(width - 1).rstrip()
        return title

    fullscreen = panel is not None and transcript is not None
    offset = 0
    if fullscreen and transcript.paused is not None:
        offset = 1

    focus = bool(live and live.focus)
    task_rows = live.tree() if live and (live.pending or live.agent_tasks) and not show_home else ()

    @lru_cache(maxsize=1)
    def history_rows(width):
        return list(transcript.rows(width, focus=True) if focus else transcript.rows(width))

    def view_size():
        size = get_app().output.get_size()
        return max(1, size.columns - side_width() - 1), max(1, size.rows - 4)

    def scroll(delta):
        nonlocal offset
        width, height = view_size()
        count = len(history_rows(width))
        offset = min(max(0, count - height), max(0, offset + delta))
        transcript.paused = count - offset if offset else None
        if not offset:
            transcript.unread = False
        get_app().invalidate()

    def disclose(card, index):
        nonlocal offset
        width, height = view_size()
        old = history_rows(width)
        y = max(0, index - max(0, len(old) - height - offset))
        if hasattr(card, 'preview'):
            card.preview = False
        if not getattr(card, 'has_more', False):
            card.expanded = not card.expanded
        history_rows.cache_clear()
        size = len(history_rows(width))
        # Keep the disclosure row and the first lines of output together.
        y = min(y, height // 3) if card.expanded else y
        offset = max(0, size - height - max(0, index - y))
        transcript.paused = size - offset if offset else None
        get_app().invalidate()

    def toggle(card, index):
        def click(event):
            if event.event_type == MouseEventType.MOUSE_UP and event.button == MouseButton.LEFT:
                disclose(card, index)
            return None
        return click

    def card_action(target):
        def handle(event):
            nonlocal notice
            if event.event_type != MouseEventType.MOUSE_UP or event.button != MouseButton.LEFT:
                return
            op, *args = target
            if op == 'source':
                open_view('sources', args[0])
                return
            if busy_flag is not None:
                notice = 'Review edits when the current turn finishes.'
                get_app().invalidate()
                return
            item, change, span = args
            pending = transcript.pending_hunk
            transcript.pending_hunk = None
            if op == 'inspect':
                open_view('git', (change, span))
                return
            if op == 'reject':
                transcript.pending_hunk = (item, change, span)
            elif op == 'keep' or (op == 'restore' and pending == (item, change, span)):
                from weakref import ref
                try:
                    notice = live.workspace.review_hunk(change, span, reject=op == 'restore')
                    item.change_ref = ref(live.workspace.changes[change.path])
                    item.narration = notice.partition('. Backup:')[0] + ' · original diff'
                    live.workspace.git = live.workspace.git_files()
                except (ValueError, OSError) as error:
                    from jebat_cli_new.workspace import safe_text
                    notice = safe_text(error)
            history_rows.cache_clear()
            get_app().invalidate()
        return handle

    class TranscriptControl(FormattedTextControl):
        def mouse_handler(self, event):
            if event.event_type in (MouseEventType.SCROLL_UP, MouseEventType.SCROLL_DOWN):
                delta = 3 if event.event_type == MouseEventType.SCROLL_UP else -3
                if inspecting():
                    inspector.move(-delta)
                    get_app().invalidate()
                else:
                    scroll(delta)
                return None
            return super().mouse_handler(event)

    def body():
        nonlocal offset
        app = get_app()
        size = app.output.get_size()
        width = size.columns - side_width()
        height = max(1, size.rows - 4)
        if inspecting():
            return inspector.render(width, height, app.current_buffer.text, click_item)
        fragments = []
        if fullscreen and show_home and not offset and not app.current_buffer.text.startswith("/"):
            title = welcome(size.columns, size.rows, side_width(), panel and panel.hidden,
                            startup and startup.update, inventory_state(), tuple(live.briefing()) if live else ())
            spare = height - title.count("\n") - 1 - len(transcript.lines)
            if title and spare >= 0:
                fragments.extend(to_formatted_text(ANSI("\n" * (spare // 2) + title + "\n\n")))
        if fullscreen:
            history = history_rows(max(1, width - 1))
            if transcript.paused is not None:
                offset = max(0, len(history) - max(height, transcript.paused))
                if not offset:
                    transcript.paused = None
                    transcript.unread = False
            end = max(min(len(history), height), len(history) - offset)
            for index in range(max(0, end - height), end):
                row, card = history[index]
                if card:
                    handler = toggle(card, index)
                    fragments.extend((style, text, handler) for style, text in row)
                elif inspector and isinstance(row, ActionRow):
                    for i, fragment in enumerate(row):
                        fragments.append((*fragment, card_action(row.actions[i])) if i in row.actions else fragment)
                elif inspector:
                    fragments.extend(linked_row(row, lambda ref: open_mouse("file", ref), links))
                else:
                    fragments.extend(row)
                if index + 1 < end:
                    fragments.append(("", "\n"))
        if busy_flag is not None and not offset:
            activity = busy_flag["activity"]
            progress = activity.thinking(width, size.rows, focus=focus, indicator=not fullscreen)
            if progress:
                fragments.extend(to_formatted_text(ANSI("\n\n" + progress)))
            fragments.extend(activity.running_panel(width, size.rows))
            preview = clean_reply(busy_flag.get("preview", ""))
            if preview and not activity.expanded:
                tail = preview.splitlines()[-min(6, max(1, size.rows // 3)):]
                fragments.append(("bold", "\n  ◆ JEBAT"))
                fragments.append(("", "\n  " + "\n  ".join(tail)))
        if live and not offset and not app.current_buffer.text.startswith("/"):
            if task_rows and size.rows >= 14:
                fragments.append(("class:action bold", "\n\n  TODO"))
                fragments.append(("bold", "\n  ├─ " + task_rows[0].removeprefix("TODO · ") + f' · {len(live.pending)} remaining'))
                for row in task_rows[1:]:
                    mark = row.split()[1]
                    style = {"●": "class:action bold", "✓": "class:success strike",
                             "×": "class:failed"}.get(mark, "class:placeholder")
                    fragments.append((style, "\n  │" + _fit_label(row, width - 4)))
            agents = live.agents()
            if focus:
                agents = [agent for agent in agents if agent[0] == "running"]
            if agents and size.rows >= 14:
                running = sum(state == "running" for state, _ in agents)
                info = f"{running} running" if running else f"{len(agents)} finished"
                fragments.append(("class:action bold", f"\n\n  Subagents · {info}"))
                fragments.append(("class:placeholder", "   Alt+A inspect", open_mouse("agents")))
                count = min(len(agents), 3)
                for index, (state, label) in enumerate(agents[:count]):
                    mark = {"running": "◉", "done": "✓", "cancelled": "–", "waiting": "○"}.get(state, "✗")
                    branch = "└─" if index == len(agents) - 1 else "├─"
                    text = f"  {branch} {mark} {state} · {label}"
                    style = "class:action" if state == "running" else "class:placeholder"
                    fragments.append((style, "\n" + _fit_label(text, width - 2), open_mouse("agents")))
                if len(agents) > count:
                    fragments.append(("italic", f"\n  └─ {len(agents)-count} more · /swarm board"))
        fragments.append(("[SetCursorPosition]", ""))
        return fragments

    def inline_message():
        if get_app().is_done:
            return prompt
        if busy_flag is None:
            return "▎  "
        return body() + [("", "\n▎  ")]

    first = ("/skill", "/model", "/agent", "/resume", "/provider", "/mcp", "/unskill", "/skills", "/help")
    favorites = composer.favorites if composer else set()
    ordered = sorted(entries, key=lambda row: first.index(row[0]) if row[0] in first else len(first))

    class SlashCompleter(Completer):
        """Complete `/cmd`, then its argument from a per-command source."""

        def get_completions(self, document, complete_event):
            text = document.text_before_cursor
            if not text.startswith("/"):
                return
            command = text.partition(" ")[0].partition(":")[0]
            if command in ("/skill", "/unskill"):
                source = (arg_completers or {}).get(command)
                if source is None:
                    return
                query = text[len(command) + 1:].strip().lower()
                if command == "/skill" and query and "why".startswith(query):
                    yield Completion("/skill why", start_position=-len(text), display_meta="Explain loaded skills")
                names = source()
                if favorites:
                    names = sorted(names, key=lambda n: '/skill ' + n not in favorites)
                for name in names:
                    if fuzzy_match(query, name):
                        label = "Loaded" if panel and name in panel.skills else "Load skill"
                        if '/skill ' + name in favorites:
                            label = '★ ' + label
                        yield Completion(
                            f"{command} {name}", start_position=-len(text), display=name,
                            display_meta="Unload skill" if command == "/unskill" else label,
                        )
                return
            if " " not in text:
                prefix = text.lower()
                commands = sorted(ordered, key=lambda row: row[0] not in favorites) if favorites else ordered
                for name, description in commands:
                    if not name.startswith(prefix):
                        continue
                    if name in favorites:
                        description = '★ ' + description
                    if name == "/skill" and arg_completers and name in arg_completers:
                        count = len(arg_completers[name]())
                        description = f"{count} skills · type to filter"
                        name = "/skill:"
                    yield Completion(name, start_position=-len(text), display_meta=description)
                return
            cmd, _, partial = text.partition(" ")
            if " " in partial:
                return  # only the first argument completes
            source = (arg_completers or {}).get(cmd)
            if source is None:
                return
            try:
                choices = source()
            except Exception:
                return
            for value in choices:
                if value.lower().startswith(partial.lower()):
                    yield Completion(value, start_position=-len(partial))

    class AtFileCompleter(Completer):
        """Fuzzy, gitignore-aware completion for `@path` mentions."""

        def get_completions(self, document, complete_event):
            text = document.text_before_cursor
            token = text.rsplit(" ", 1)[-1]
            if not token.startswith("@"):
                return
            query = token[1:].lower()
            cwd = Path.cwd()
            for path in _project_files(cwd, limit=400):
                rel = path.relative_to(cwd).as_posix()
                if query and query not in rel.lower() and not _fuzzy(rel.lower(), query):
                    continue
                yield Completion("@" + rel, start_position=-len(token))

    bindings = KeyBindings()

    @Condition
    def show_actions():
        app = get_app()
        return (fullscreen and bool(actions) and not inspecting() and not dismissed and not offset and not app.is_done
                and not app.current_buffer.text and app.output.get_size().rows >= 13)

    def action_line():
        size = get_app().output.get_size()
        width = size.columns - side_width() - 1
        prefix = "  ← →  " if selected is None else "  Enter  "
        rows = [("class:placeholder", prefix)]
        remaining = width - len(prefix)
        # Keep the focused action visible even on a phone-sized terminal.
        start = 0
        if selected is not None:
            while start < selected and sum(len(a.label)+4 for a in actions[start:selected+1]) > remaining:
                start += 1
        for index, item in enumerate(actions[start:], start):
            if remaining < 5:
                break
            label = f" {item.label} "
            if len(label) > remaining and index > start:
                break
            rows.append(("reverse bold" if index == selected else "class:action", _fit_label(label, remaining)))
            rows.append(("", "  "))
            remaining -= len(label) + 2
        return rows

    def set_text(text):
        from prompt_toolkit.document import Document
        get_app().current_buffer.document = Document(text, len(text))

    def open_view(kind, reference=""):
        buf = get_app().current_buffer
        if buf.complete_state:
            buf.cancel_completion()
        if not inspecting():
            inspector.saved = buf.document
        inspector.open(kind, reference)
        set_text("")
        inspector.filter("")
        get_app().invalidate()

    def open_mouse(kind, reference=""):
        def handle(event):
            if event.event_type == MouseEventType.MOUSE_UP and event.button == MouseButton.LEFT:
                open_view(kind, reference)
        return handle

    def close_view():
        inspector.kind = ""
        history_rows.cache_clear()
        get_app().current_buffer.document = inspector.saved
        get_app().invalidate()

    def choose(item):
        if not item:
            get_app().invalidate()
            return
        close_view()
        composer.protect(get_app().current_buffer.text)
        if item.action == "run":
            get_app().exit(result=item.value)
        else:
            set_text(item.value)

    def click_item(index):
        def handle(event):
            if event.event_type == MouseEventType.MOUSE_UP and event.button == MouseButton.LEFT:
                inspector.index = index
                choose(inspector.select())
        return handle

    if fullscreen and actions:
        @bindings.add("left", filter=show_actions & ~has_completions)
        @bindings.add("right", filter=show_actions & ~has_completions)
        def _navigate(event):
            nonlocal selected
            right = event.key_sequence[0].key == "right"
            if selected is None:
                selected = 0 if right else len(actions) - 1
            else:
                selected = (selected + (1 if right else -1)) % len(actions)
            event.app.invalidate()

        @bindings.add("escape", filter=show_actions & ~has_completions)
        def _hide(event):
            nonlocal dismissed, selected
            dismissed, selected = True, None
            event.app.invalidate()

        @bindings.add("enter", filter=show_actions & ~has_completions & Condition(lambda: selected is not None))
        def _choose(event):
            item = actions[selected]
            if item.draft:
                event.current_buffer.insert_text(item.text)
            else:
                event.app.exit(result=item.text)

    def disclose_latest():
        if not fullscreen or inspecting():
            return False
        rows = history_rows(view_size()[0])
        for index in range(len(rows) - 1, -1, -1):
            row, card = rows[index]
            if any("Loaded skill://" in text for _, text in row):
                return False
            if card:
                disclose(card, index)
                return True
        return False

    if on_viewer is not None:
        @bindings.add("c-o")
        async def _viewer(event) -> None:
            if not disclose_latest():
                await run_in_terminal(on_viewer, in_executor=True)

    # Omnipresent input (Kiro's pattern): typing arrives while a turn is
    # running. Esc interrupts the run; Enter queues the next message — the
    # buffer is shared with the REPL loop so nothing typed is lost.
    if busy_flag is not None and queued_buffer is not None:
        @bindings.add("c-o")
        def _expand_output(event) -> None:
            activity = busy_flag["activity"]
            if not activity.running and disclose_latest():
                return
            if activity.output:
                activity.expanded = not activity.expanded
            event.app.invalidate()

        @bindings.add("escape")
        def _interrupt(event) -> None:
            busy_flag["interrupt"] = True
            event.app.exit(result="")

        @bindings.add("enter")
        def _queue(event) -> None:
            text = event.current_buffer.text.strip()
            busy_flag["draft"] = ""
            event.current_buffer.reset()
            if text:
                queued_buffer.append(text)
            event.app.invalidate()

    if fullscreen:
        @bindings.add("pageup", filter=~has_completions)
        @bindings.add("pagedown", filter=~has_completions)
        def _scroll(event):
            step = max(1, event.app.output.get_size().rows - 6)
            scroll(step if event.key_sequence[0].key == "pageup" else -step)

        @bindings.add("c-end", filter=~has_completions)
        def _latest(event):
            scroll(-offset)

    if panel:
        @bindings.add("c-b")
        def _toggle_sidebar(event) -> None:
            nonlocal notice
            panel.hidden = not panel.hidden
            if live:
                live.sidebar_hidden = panel.hidden
                notice = live.save_display()
            event.app.invalidate()

    def switch_agent():
        if inspecting():
            close_view()
        app = get_app()
        if app.current_buffer.complete_state:
            app.current_buffer.cancel_completion()
        on_switch(app.current_buffer.text)
        app.exit(result="/agent")

    if fullscreen and on_switch and busy_flag is None:
        @bindings.add("c-z", filter=~inspecting)
        def _undo_edit(event):
            on_switch(event.current_buffer.text)
            event.app.exit(result="/undo-edit")

    if on_switch:
        @bindings.add("f4")
        def _switch_agent(event):
            switch_agent()

    def agent_click(event):
        if event.event_type == MouseEventType.MOUSE_UP and event.button == MouseButton.LEFT:
            switch_agent()

    def header():
        from prompt_toolkit.utils import get_cwidth
        width = max(1, get_app().output.get_size().columns - 2)
        if not agent_label:
            return [("", _fit_label(status_bar(), width))]
        prefix = " F4  " if on_switch else " "
        if focus:
            prefix += "Focus · "
        if width >= 44:
            prefix += "Agent: "
        warning = []
        if health and (health.issues or health.failures):
            hint = " Tools need attention · /update  " if width >= 76 else " /update  "
            warning.append(("class:failed bold", hint))
            width -= len(hint)
        label = _fit_label(prefix + agent_label, max(8, width // 2))
        remaining = width - get_cwidth(label) - 4
        title = ("class:action bold underline", label, agent_click) if on_switch else ("bold", label)
        return warning + ([title, ("", "    " + _fit_label(status_bar(), remaining))] if remaining > 0 else [title])

    @bindings.add("c-p", filter=~inspecting)
    def _palette(event) -> None:
        if on_switch:
            on_switch(event.current_buffer.text)
        if busy_flag is None:
            event.app.exit(result="/")
        elif inspector:
            open_view('search')

    @bindings.add("escape", filter=has_completions)
    def _dismiss(event) -> None:
        event.current_buffer.cancel_completion()

    @bindings.add("c-c", eager=True)
    def _close(event):
        if busy_flag is not None:
            busy_flag["interrupt"] = True
            event.app.exit(result="")
        else:
            event.app.exit(result="/exit")

    if fullscreen and inspector:
        def bind_view(kind, *sequence):
            @bindings.add(*sequence)
            def _view(event):
                if inspector.kind == kind:
                    close_view()
                else:
                    open_view(kind)

        from prompt_toolkit.keys import Keys
        from jebat_cli_new.console_session import copy_reply

        @bindings.add(Keys.BracketedPaste, filter=~inspecting)
        def _paste(event):
            event.current_buffer.insert_text(composer.paste(event.data))

        @bindings.add('escape', 'enter', filter=~inspecting)
        def _newline(event):
            if event.current_buffer.complete_state:
                event.current_buffer.cancel_completion()
            event.current_buffer.insert_text('\n')

        @bindings.add('c-space', filter=~inspecting)
        def _suggest(event):
            buf = event.current_buffer
            if buf.text.startswith('/') or re.search(r'(?:^|\s)@\S*$', buf.document.text_before_cursor):
                if not buf.complete_state:
                    buf.start_completion(select_first=False)
            else:
                open_view('suggest')

        @bindings.add('c-y', filter=~inspecting)
        def _copy(event):
            nonlocal notice
            notice = copy_reply(live.agent.messages)

        @bindings.add('c-f', filter=inspecting)
        def _pin(event):
            inspector.pin()

        queue_view = Condition(lambda: inspector.kind == 'queue')

        @bindings.add('c-up', filter=queue_view)
        @bindings.add('c-down', filter=queue_view)
        @bindings.add('delete', filter=queue_view)
        def _arrange(event):
            inspector.filter(event.current_buffer.text)
            inspector.move_queue({'c-up': -1, 'c-down': 1, 'delete': 0}[event.key_sequence[0].key])

        if busy_flag is None:
            @bindings.add('escape', 'f', filter=~inspecting)
            def _fork(event):
                if on_switch:
                    on_switch(event.current_buffer.text)
                event.app.exit(result='/fork')

        bind_view('shortcuts', 'f1')
        bind_view('pastes', 'f2')
        for key, kind in (("c-k", "search"), ("c-r", "history"), ("c-g", "git"), ("c-t", "tasks")):
            bind_view(kind, key)
        for key, kind in (("q", "queue"), ("d", "git"), ("t", "tasks"),
                          ("a", "agents"), ("s", "skills"), ("m", "mcp"), ("l", "timeline"),
                          ("u", "sources"),
                          ("w", "pulse"), ("i", "model"), ("r", "memory"), ("p", "phases")):
            bind_view(kind, "escape", key)

        @bindings.add("tab", filter=inspecting)
        def _next_section(event):
            inspector.move(1, True)
            event.app.invalidate()

        @bindings.add("escape", filter=inspecting)
        def _back(event):
            if inspector.pending:
                inspector.pending = None
                inspector.notice = ""
            elif inspector.detail and inspector.kind != "file":
                inspector.detail = inspector.notice = ""
            else:
                close_view()

        @bindings.add("up", filter=inspecting)
        @bindings.add("down", filter=inspecting)
        @bindings.add("left", filter=inspecting)
        @bindings.add("right", filter=inspecting)
        @bindings.add("pageup", filter=inspecting)
        @bindings.add("pagedown", filter=inspecting)
        def _move(event):
            key = event.key_sequence[0].key
            step = max(1, view_size()[1] - 5) if key in ("pageup", "pagedown") else 1
            inspector.filter(event.current_buffer.text)
            inspector.move(-step if key in ("left", "up", "pageup") else step, key in ("left", "right"))
            event.app.invalidate()

        @bindings.add("enter", filter=inspecting)
        def _select(event):
            inspector.filter(event.current_buffer.text)
            choose(inspector.select())

        @bindings.add("a", filter=inspecting & Condition(lambda: bool(inspector.detail)))
        @bindings.add("r", filter=inspecting & Condition(lambda: bool(inspector.detail)))
        @bindings.add("x", filter=inspecting & Condition(lambda: bool(inspector.detail)))
        @bindings.add("e", filter=inspecting & Condition(lambda: bool(inspector.detail)))
        @bindings.add("o", filter=inspecting & Condition(lambda: bool(inspector.detail)))
        @bindings.add("<any>", filter=inspecting & Condition(lambda: bool(inspector.detail)))
        def _detail(event):
            choose(inspector.action(event.data.lower()))

        @bindings.add("escape", filter=~inspecting & ~has_completions & Condition(lambda: bool(offset)))
        def _follow(event):
            scroll(-offset)

    @Condition
    def history_search():
        text = get_app().current_buffer.document.text_before_cursor
        return not text.startswith("/") and "@" not in text

    @lru_cache(maxsize=1)
    def vocabulary():
        return _chat_words(history, entries)

    class ChatSuggestion(AutoSuggest):
        def get_suggestion(self, buffer, document):
            if inspecting() or not document.is_cursor_at_the_end or document.selection:
                return None
            if len(document.text) >= 3 and document.text[-1].isalpha():
                tail = _word_ending(document.text, vocabulary())
                if tail:
                    return Suggestion(tail)
            return None

    suggest = ChatSuggestion()

    def ending():
        buf = get_app().current_buffer
        suggestion = suggest.get_suggestion(buf, buf.document)
        return suggestion.text if suggestion else ''

    @bindings.add("tab", filter=~inspecting & ~has_completions & Condition(lambda: bool(ending())))
    def accept_word(event):
        event.current_buffer.insert_text(ending())

    def click_word(event):
        if event.event_type == MouseEventType.MOUSE_UP and event.button == MouseButton.LEFT:
            if tail := ending():
                get_app().current_buffer.insert_text(tail)

    def placeholder():
        if get_app().is_done:
            return ""
        size = get_app().output.get_size()
        if inspecting():
            return "Filter…" if not inspector.detail else "Esc back"
        text = "Queue a follow-up…" if busy_flag is not None else "Ask anything…"
        if show_home and size.columns - side_width() > 62:
            text += '  "Explain this project"'
        return [("class:placeholder", _fit_label(text, size.columns - side_width() - 5))]

    def shortcuts():
        width = get_app().output.get_size().columns - side_width() - 1
        parts = ["F1 keys", "Ctrl+K search", "Ctrl+P commands"]
        if notice:
            parts.insert(0, notice)
        if composer and composer.drafts:
            parts.insert(0, f'Alt+Q · {len(composer.drafts)} drafts')
        if busy_flag is not None:
            parts.insert(0, f'Alt+Q · {len(queued_buffer or ())} queued')
        if fullscreen and (offset or len(history_rows(view_size()[0])) > view_size()[1]):
            parts.insert(0, f"New messages · Ctrl+End live · {offset} lines up" if offset and transcript.unread
                         else f"Ctrl+End live · {offset} lines up" if offset else "Wheel / PgUp history")
        if panel:
            parts.append("Ctrl+B show panel" if panel.hidden else "Ctrl+B panel")
        if on_viewer:
            parts.append("Ctrl+O cards")
        if fullscreen and on_switch and busy_flag is None and live and live.workspace.edits:
            parts.insert(0, "Ctrl+Z undo edit")
        parts.append("Ctrl+C cancel" if busy_flag is not None else "Ctrl+C close")
        tab = "Tab complete"
        if not inspecting() and not has_completions() and ending():
            available = width - len(tab) - 3
            while parts and len("   ".join(parts)) > available:
                parts.pop()
            return [("", "   ".join(parts).rjust(available) + "   " if parts else ""),
                    ("class:action bold underline", _fit_label(tab, width), click_word)]
        parts.append(tab)
        while len(parts) > 1 and len("   ".join(parts)) > width:
            parts.pop()
        return _fit_label("   ".join(parts), width).rjust(width)

    menu_style = Style.from_dict({
        "completion-menu.completion": "bg:default fg:default",
        "completion-menu.meta.completion": "bg:default fg:default",
        "completion-menu.completion.current": "reverse bold",
        "completion-menu.meta.completion.current": "reverse",
        "composer": "bg:#303030 fg:#eeeeee" if USE_COLOR else "",
        "session-header": "bg:#303030 fg:#eeeeee" if USE_COLOR else "",
        "placeholder": "fg:#bcbcbc" if USE_COLOR else "italic",
        "auto-suggestion": "fg:#ababab italic" if USE_COLOR else "italic",
        "action": "fg:#73d7ed" if USE_COLOR else "underline",
        "failed": "fg:#ff9494 bold" if USE_COLOR else "bold",
        "success": "fg:#7ad99a" if USE_COLOR else "bold",
        "literal": "fg:#e9c475" if USE_COLOR else "italic",
        "selection": "bg:#164454 fg:#c6f6ff bold" if USE_COLOR else "reverse bold",
    })

    session = PromptSession(
        auto_suggest=suggest,
        output=transcript.screen if fullscreen else None,
        completer=merge_completers([SlashCompleter(), AtFileCompleter()]),
        complete_while_typing=~history_search & ~inspecting,
        history=InMemoryHistory(history or []),
        enable_history_search=history_search & ~inspecting,
        style=menu_style,
        key_bindings=bindings,
        placeholder=placeholder,
        erase_when_done=fullscreen or busy_flag is not None,
        mouse_support=fullscreen,
        refresh_interval=0.1 if busy_flag is not None and (not live or live.motion) else
                         0.25 if busy_flag is not None else None,
    )
    layout = session.app.layout
    session.app.timeoutlen = .3
    if live and busy_flag is None:
        def schedule_updates():
            loop = asyncio.get_running_loop()

            def update():
                if session.app.is_done:
                    return
                session.app.invalidate()
                job = live.status.get("dream_job")
                if (job and job.status() == "running") or any(state in ("running", "waiting") for state, _ in live.agents()):
                    loop.call_later(.5, update)

            update()

            async def refresh_pulse():
                while not session.app.is_done:
                    files = await asyncio.to_thread(live.workspace.git_files)
                    if session.app.is_done:
                        return
                    live.workspace.git = files
                    session.app.invalidate()
                    await asyncio.sleep(5)

            session.app.create_background_task(refresh_pulse())

        session.app.pre_run_callables.append(schedule_updates)
        if live.open_view:
            initial_view, live.open_view = live.open_view, ""
            session.app.pre_run_callables.append(lambda: open_view(initial_view))

        def _clear_selection(buffer):
            nonlocal selected, notice
            selected = None
            notice = ''

        session.default_buffer.on_text_changed += _clear_selection
    layout.current_window.style = lambda: "" if get_app().is_done else "class:composer"
    layout.current_window.dont_extend_height = ~has_completions
    if fullscreen:
        session.app.full_screen = session.app.renderer.full_screen = True

        def input_height():
            rows = get_app().output.get_size().rows
            if has_completions():
                return min(13, max(1, rows // 3))
            return Dimension(min=1, max=max(1, min(6, rows // 3)))

        layout.current_window.height = input_height
    if status_bar:
        status = Window(FormattedTextControl(header), style="class:session-header", height=1, wrap_lines=False)
        keys = Window(FormattedTextControl(shortcuts), height=1, wrap_lines=False)
        children = []
        if fullscreen:
            if busy_flag is not None and live:
                from jebat_cli_new.workspace import safe_text
                request = ' '.join(safe_text(live.last_prompt[:500]).split())
                if request:
                    children.append(ConditionalContainer(Window(FormattedTextControl(
                        lambda: [('class:placeholder', '  Request  '), ('', _fit_label(request, max(1, view_size()[0]-12)))]),
                        height=1, wrap_lines=False), filter=~inspecting & Condition(lambda: get_app().output.get_size().rows >= 14)))
            children.append(Window(TranscriptControl(body, show_cursor=False), wrap_lines=True))
            if busy_flag is not None:
                children.append(ConditionalContainer(Window(FormattedTextControl(
                    lambda: ANSI(busy_flag['activity'].indicator(view_size()[0]))), height=1, wrap_lines=False),
                    filter=~inspecting))
            if actions:
                children.append(ConditionalContainer(
                    Window(FormattedTextControl(action_line), height=1, wrap_lines=False), filter=show_actions))
        children.extend([
            layout.container,
            ConditionalContainer(keys, filter=~is_done & Condition(lambda: get_app().output.get_size().rows >= 12)),
        ])
        layout.container = HSplit(children)
    if panel:
        side = Window(FormattedTextControl(side_text), width=side_width, wrap_lines=False)
        layout.container = VSplit([
            layout.container,
            ConditionalContainer(side, filter=~is_done & Condition(lambda: side_width() > 0)),
        ])
    if status_bar:
        layout.container = HSplit([
            ConditionalContainer(status, filter=~is_done & Condition(lambda: get_app().output.get_size().rows > 2)),
            layout.container,
        ])
    if busy_flag is not None:
        def end_reader(app):
            if not busy_flag["busy"] and not app.is_done:
                busy_flag["draft"] = inspector.saved.text if inspecting() else app.current_buffer.text
                app.exit(result="")

        session.app.before_render += end_reader
    if startup:
        startup.invalidate = startup.mcp.invalidate = session.app.invalidate
    try:
        return session.prompt("▎  " if fullscreen else inline_message, default=initial)
    finally:
        if startup:
            startup.invalidate = startup.mcp.invalidate = None


