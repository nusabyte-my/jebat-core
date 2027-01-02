"""Share one alternate screen across the prompt, tool loop and local dialogs."""
from __future__ import annotations

from collections import deque
from functools import lru_cache
from contextvars import ContextVar
from threading import current_thread

from prompt_toolkit import Application, PromptSession
from prompt_toolkit.application import get_app
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.layout import ConditionalContainer, FormattedTextControl, HSplit, Layout, VSplit, Window
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.styles import Style

from jebat_cli_new.theme import USE_COLOR, _fit_label


current_screen = ContextVar('jebat_screen', default=None)


def patch_preview(arguments):
    """Show the proposed replacement, not fabricated file line numbers."""
    import difflib
    from itertools import islice
    old, new = arguments.get('old_string'), arguments.get('new_string')
    if not isinstance(old, str) or not isinstance(new, str):
        return ''
    scope = 'all matches' if arguments.get('replace_all') else 'one match'
    lines = [f"{arguments.get('path', '')} · {scope}"]
    diff = difflib.unified_diff(old.splitlines(True), new.splitlines(True), n=3, lineterm='')
    for row in islice(diff, 2, None):
        if row.startswith('@@'):
            lines.append('@@ Replacement')
        else:
            ending = '' if row.endswith('\n') else ' [no newline]'
            lines.append(row.removesuffix('\n').replace('\r', '\\r') + ending)
    return '\n'.join(lines) if len(lines) > 1 else ''


class ConsoleScreen:
    """Delegate output to prompt_toolkit; the REPL, not each reader, owns screen lifetime."""

    def __init__(self, output):
        self.output = output
        self.active = False
        self.owner = current_thread()
        self.status = ''
        self.reader = None
        self.grants = set()

    def __getattr__(self, name):
        return getattr(self.output, name)

    def enter_alternate_screen(self):
        if self.active:
            self.output.cursor_goto(0, 0)
        else:
            self.output.enter_alternate_screen()
            self.active = True

    def erase_down(self):
        # Leave the last frame visible until its replacement is ready to flush.
        if not get_app().is_done:
            self.output.erase_down()

    def quit_alternate_screen(self):
        if not get_app().is_done:
            self.release()

    def release(self):
        if self.active:
            self.active = False
            self.output.quit_alternate_screen()
            self.output.flush()

    def _header(self):
        return [('class:accent', _fit_label('  JEBAT    ' + self.status, self.get_size().columns - 1))]

    def approve(self, tool, arguments, preview='', *, title='', baseline=''):
        import hashlib
        import json
        import os
        payload = json.dumps(arguments, ensure_ascii=False, sort_keys=True, indent=2)
        key = (os.getcwd(), tool, hashlib.sha256(payload.encode()).digest(), hashlib.sha256(baseline.encode()).digest())
        if key in self.grants:
            return True
        choices = [('no', 'Deny'), ('yes', 'Allow once'), ('session', 'Always allow'), ('never', 'Always deny'), ('inspect', 'Inspect')]
        title = title or f"Run tool '{tool}'"
        if tool == 'file_patch':
            preview = patch_preview(arguments) or preview
        details = preview or payload
        while True:
            result = self.question(title, details, choices=choices)
            if result != 'inspect':
                break
            details = 'Exact arguments · sensitive values masked\n' + payload
        if result == 'session':
            self.grants.add(key)
        return result in ('yes', 'session')

    def question(self, title, details='', *, choices=(('no', 'Deny'), ('yes', 'Allow once'), ('session', 'Always allow'), ('never', 'Always deny'))):
        if current_thread() is not self.owner:
            return 'no'
        from jebat_cli_new.workspace import safe_text
        title = safe_text(title).replace('\n', ' ')
        details = safe_text(details).expandtabs(4).strip('\n')
        busy = self.reader.busy if self.reader else {}
        panel = busy.get('panel')
        transcript = busy.get('transcript')
        draft = safe_text(busy.get('draft', '')).replace('\n', ' ')
        from jebat_cli_new.safety import _STAGE_APPROVED, _STAGE_WHERE
        if 'session' in [c[0] for c in choices]:
            for stage, where in _STAGE_WHERE.items():
                if where > 0:
                    _STAGE_APPROVED.add(stage)
        if 'never' in [c[0] for c in choices]:
            pass  # caller will handle the denial

        def side_width():
            size = self.get_size()
            return panel.width(size.columns, size.rows) if panel else 0

        def chat_width():
            return max(1, self.get_size().columns - side_width() - 1)

        @lru_cache(maxsize=1)
        def recent(width, height):
            rows = deque(transcript.rows(width, focus=bool(panel and panel.live and panel.live.focus)), maxlen=height)
            fragments = []
            for row, _ in rows:
                if fragments:
                    fragments.append(('', '\n'))
                fragments.extend(row)
            return fragments

        def chat():
            size = self.get_size()
            return recent(chat_width(), max(1, size.rows - detail_height() - 9))

        def sidebar():
            sections = panel.live.sidebar() if panel.live else ()
            return ANSI(panel.sidebar(side_width(), self.get_size().rows - 1, sections))

        def detail_height():
            rows = self.get_size().rows
            return max(1, min(rows - 9, rows // 2))
        if details in ('{}', '[]'):
            details = 'No arguments supplied.'
        selected = 0
        scroll = 0
        keys = KeyBindings()

        @keys.add('left')
        @keys.add('right')
        @keys.add('tab')
        @keys.add('s-tab')
        def move(event):
            nonlocal selected
            delta = -1 if event.key_sequence[0].key in ('left', 's-tab') else 1
            selected = (selected + delta) % len(choices)

        @keys.add('y')
        @keys.add('n')
        @keys.add('a')
        @keys.add('d')
        def select(event):
            nonlocal selected
            key = event.key_sequence[0].key
            if key == 'y':
                selected = [i for i, (v, _) in enumerate(choices) if v == 'yes'][0] if any(v == 'yes' for v, _ in choices) else 0
            elif key == 'n':
                selected = [i for i, (v, _) in enumerate(choices) if v == 'no'][0] if any(v == 'no' for v, _ in choices) else 0
            elif key == 'a':
                selected = [i for i, (v, _) in enumerate(choices) if v == 'session'][0] if any(v == 'session' for v, _ in choices) else 0
            elif key == 'd':
                selected = [i for i, (v, _) in enumerate(choices) if v == 'never'][0] if any(v == 'never' for v, _ in choices) else 0

        @keys.add('up')
        @keys.add('down')
        @keys.add('pageup')
        @keys.add('pagedown')
        def page(event):
            nonlocal scroll
            key = event.key_sequence[0].key
            step = max(1, detail_height() - 1) if key in ('pageup', 'pagedown') else 1
            scroll = max(0, scroll + (-step if key in ('up', 'pageup') else step))

        @keys.add('enter')
        def accept(event):
            event.app.exit(result=choices[selected][0])

        @keys.add('escape', eager=True)
        @keys.add('c-d')
        @keys.add('c-c')
        def decline(event):
            event.app.exit(result='no')

        def click(index):
            def handler(event):
                if event.event_type == MouseEventType.MOUSE_UP and event.button == MouseButton.LEFT:
                    get_app().exit(result=choices[index][0])
            return handler

        def options():
            return [('class:choice' if i == selected else '', f'  {label}  ', click(i))
                    for i, (_, label) in enumerate(choices)]

        @lru_cache(maxsize=1)
        def wrapped(width):
            from jebat_cli_new.repl_console import _wrap_fragments
            rows = []
            for line in details.splitlines():
                style = 'class:added' if line.startswith('+') else 'class:removed' if line.startswith('-') else ''
                if line.startswith(('@@', '+++ ', '--- ')):
                    style = 'class:accent'
                for row, _ in _wrap_fragments([(style, line)], width):
                    rows.append((style, '  ' + (row[0][1] if row else '')))
            return rows

        def body():
            nonlocal scroll
            rows = wrapped(max(1, chat_width() - 3))
            count = detail_height()
            if len(rows) > count:
                count = max(1, count - 1)
            scroll = min(scroll, max(0, len(rows) - count))
            visible = [(style, text + '\n') for style, text in rows[scroll:scroll + count]]
            if len(rows) > count:
                visible.append(('class:accent', f'  ↑↓ details · {scroll + 1}–{scroll + count} of {len(rows)}'))
            elif visible:
                visible[-1] = rows[-1]
            return visible

        class ReviewControl(FormattedTextControl):
            def mouse_handler(self, event):
                nonlocal scroll
                if event.event_type in (MouseEventType.SCROLL_UP, MouseEventType.SCROLL_DOWN):
                    scroll = max(0, scroll + (-3 if event.event_type == MouseEventType.SCROLL_UP else 3))
                    get_app().invalidate()
                    return None
                return super().mouse_handler(event)

        def rule():
            return [('class:accent', '  ╭─ Permission requested ' + '─' * max(0, chat_width() - 27))]

        main = []
        if transcript is not None:
            main.append(Window(FormattedTextControl(chat), wrap_lines=False))
        main.extend([
            Window(FormattedTextControl(rule), height=1, wrap_lines=False),
            Window(FormattedTextControl([('bold', '  ' + title)]), dont_extend_height=True, wrap_lines=True),
            Window(ReviewControl(body), height=lambda: min(detail_height(), max(1, len(wrapped(max(1, chat_width()-3))))), wrap_lines=False),
            Window(FormattedTextControl(options, focusable=True), always_hide_cursor=True, dont_extend_height=True, wrap_lines=True),
            Window(FormattedTextControl('  ← → select   Y/N/A/D   Enter confirm   Esc deny'), height=1, wrap_lines=False),
            Window(FormattedTextControl([('class:placeholder', '▎  ' + (draft or 'Waiting for approval…'))]),
                   height=1, style='class:composer', wrap_lines=False),
        ])
        layout = Layout(HSplit([
            Window(FormattedTextControl(self._header), height=1, wrap_lines=False, style='class:composer'),
            VSplit([HSplit(main), ConditionalContainer(Window(FormattedTextControl(sidebar),
                    width=side_width, wrap_lines=False), filter=Condition(lambda: side_width() > 0))]),
        ]))
        app = Application(layout=layout, output=self, full_screen=True, erase_when_done=True,
                          mouse_support=True, key_bindings=keys, style=_style())
        result = app.run()
        if result == 'session':
            from jebat_cli_new.safety import _STAGE_APPROVED, _STAGE_WHERE
            for stage, where in _STAGE_WHERE.items():
                if where > 0:
                    _STAGE_APPROVED.add(stage)
        if result == 'never':
            pass  # handled by caller
        return result

    def reveal(self, value):
        keys = KeyBindings()

        @keys.add('escape', eager=True)
        @keys.add('enter')
        @keys.add('c-c')
        @keys.add('c-d')
        def close(event):
            event.app.exit()

        layout = Layout(HSplit([
            Window(FormattedTextControl(self._header), height=1),
            Window(FormattedTextControl('  Private value · Enter or Esc to hide'), height=2),
            Window(FormattedTextControl(value, focusable=True), wrap_lines=True, always_hide_cursor=True),
        ]))
        Application(layout=layout, output=self, full_screen=True, erase_when_done=True,
                    key_bindings=keys, style=_style()).run()

    def edit_commit_message(self, message):
        keys = KeyBindings()

        @keys.add('escape', eager=True)
        def cancel(event):
            event.app.exit(result='')

        session = PromptSession(output=self, key_bindings=keys, erase_when_done=True,
                                enable_open_in_editor=False, style=_style())
        session.app.full_screen = session.app.renderer.full_screen = True
        layout = session.app.layout
        layout.container = HSplit([
            Window(FormattedTextControl(self._header), height=1),
            Window(FormattedTextControl('  Edit commit message'), height=2),
            layout.container,
            Window(FormattedTextControl('  Enter review   Ctrl+U clear   Esc cancel'), height=1),
        ])
        try:
            return session.prompt('  ', default=message)
        except (EOFError, KeyboardInterrupt):
            return ''

    def masked_input(self, title, hint):
        keys = KeyBindings()

        @keys.add('escape', eager=True)
        def cancel(event):
            event.app.exit(exception=KeyboardInterrupt())

        session = PromptSession(output=self, is_password=True, key_bindings=keys, erase_when_done=True,
                                enable_open_in_editor=False, style=_style())
        session.app.full_screen = session.app.renderer.full_screen = True
        layout = session.app.layout
        layout.container = HSplit([
            Window(FormattedTextControl(self._header), height=1),
            Window(FormattedTextControl([('class:accent', '  Local secrets')]), height=2),
            Window(FormattedTextControl('  ' + title), height=2, wrap_lines=True),
            layout.container,
            Window(FormattedTextControl('  ' + hint), wrap_lines=True),
            Window(FormattedTextControl('  Enter continue   Esc cancel'), height=1),
        ])
        return session.prompt('  ')


def _style():
    return Style.from_dict({'accent': 'fg:#73d7ed bold' if USE_COLOR else 'bold',
                            'action': 'fg:#73d7ed' if USE_COLOR else 'underline',
                            'success': 'fg:#7ad99a' if USE_COLOR else 'bold',
                            'failed': 'fg:#ff9494 bold' if USE_COLOR else 'bold',
                            'literal': 'fg:#e9c475' if USE_COLOR else 'italic',
                            'placeholder': 'fg:#bcbcbc' if USE_COLOR else 'italic',
                            'composer': 'bg:#303030 fg:#eeeeee' if USE_COLOR else '',
                            'added': 'fg:#7ad99a' if USE_COLOR else 'bold',
                            'removed': 'fg:#ff9494' if USE_COLOR else 'italic',
                            'choice': 'bg:#164454 fg:#c6f6ff bold' if USE_COLOR else 'reverse bold'})
