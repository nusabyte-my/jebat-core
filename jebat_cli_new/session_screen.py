"""Share one alternate screen across the prompt, tool loop and local dialogs."""
from __future__ import annotations

from contextvars import ContextVar
from threading import current_thread

from prompt_toolkit import Application, PromptSession
from prompt_toolkit.application import get_app
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import FormattedTextControl, HSplit, Layout, Window
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.styles import Style

from jebat_cli_new.theme import USE_COLOR, _fit_label


current_screen = ContextVar('jebat_screen', default=None)


class ConsoleScreen:
    """Delegate output to prompt_toolkit; the REPL, not each reader, owns screen lifetime."""

    def __init__(self, output):
        self.output = output
        self.active = False
        self.owner = current_thread()
        self.status = ''
        self.reader = None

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

    def question(self, title, details='', *, choices=(('no', 'Deny'), ('yes', 'Allow once'))):
        if current_thread() is not self.owner:
            return 'no'
        from jebat_cli_new.workspace import safe_text
        title = safe_text(title).replace('\n', ' ')
        details = safe_text(details).expandtabs(4).strip()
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
        def select(event):
            nonlocal selected
            selected = int(event.data == 'y')

        @keys.add('up')
        @keys.add('down')
        @keys.add('pageup')
        @keys.add('pagedown')
        def page(event):
            nonlocal scroll
            key = event.key_sequence[0].key
            step = max(1, self.get_size().rows - 8) if key in ('pageup', 'pagedown') else 1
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

        def body():
            nonlocal scroll
            from textwrap import wrap
            size = self.get_size()
            count = max(1, size.rows - 8)
            width = max(1, size.columns - 6)
            rows = []
            for line in details.splitlines():
                style = 'class:added' if line.startswith('+') else 'class:removed' if line.startswith('-') else ''
                if line.startswith(('@@', '+++ ', '--- ')):
                    style = 'class:accent'
                for chunk in wrap(line, width, replace_whitespace=False, drop_whitespace=False) or ['']:
                    rows.append((style, '  ' + chunk + '\n'))
            scroll = min(scroll, max(0, len(rows) - count))
            visible = rows[scroll:scroll + count]
            if len(rows) > count:
                visible.append(('class:accent', f'  ↑↓ details · {scroll + 1}–{scroll + count} of {len(rows)}'))
            return visible

        layout = Layout(HSplit([
            Window(FormattedTextControl(self._header), height=1, wrap_lines=False),
            Window(FormattedTextControl([('class:accent', '  Permission requested')]), height=1),
            Window(FormattedTextControl([('bold', '  ' + title)]), height=2, wrap_lines=True),
            Window(FormattedTextControl(body), wrap_lines=True),
            Window(FormattedTextControl(options, focusable=True), always_hide_cursor=True, height=2, wrap_lines=True),
            Window(FormattedTextControl('  ← → select   Y/N   Enter confirm   Esc deny'), height=1, wrap_lines=False),
        ]))
        app = Application(layout=layout, output=self, full_screen=True, erase_when_done=True,
                          mouse_support=True, key_bindings=keys, style=_style())
        return app.run()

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
                            'added': 'fg:#7ad99a' if USE_COLOR else 'bold',
                            'removed': 'fg:#ff9494' if USE_COLOR else 'italic',
                            'choice': 'bg:#164454 fg:#c6f6ff bold' if USE_COLOR else 'reverse bold'})
