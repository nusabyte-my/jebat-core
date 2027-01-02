"""Full-screen agent chooser, separate from conversation history and draft input."""
from __future__ import annotations

from textwrap import wrap

from prompt_toolkit import Application
from prompt_toolkit.application import get_app
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import BufferControl, ConditionalContainer, FormattedTextControl, HSplit, Layout, Window
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth

from jebat_cli_new.chat_agents import ACCESS, ChatAgents
from jebat_cli_new.theme import USE_COLOR, _fit_label


def choose_agent(agents: ChatAgents, *, create=False):
    keys = KeyBindings()
    field = Buffer(multiline=False)
    step = 1 if create else 0
    name = instructions = error = ''
    access = 'read'
    index = offset = 0
    titles = ['Switch agent', 'Name your agent', 'Give it instructions', 'Choose tool access', 'Review agent']
    hints = ['Filter by name or task', 'Start with a letter. Spaces, numbers, - and _ are allowed.',
             'Describe its job and how it should respond. Do not include secrets.',
             'These limits apply to model tool calls. Session restrictions still apply.',
             'Save locally and use this agent for the next message.']
    items = [('new', 'Create agent', 'Set up a reusable chat agent')]
    for key, profile in agents.profiles.items():
        label = profile.name + ('  (active)' if key == agents.current else '')
        if key not in agents.builtins:
            kind = 'Custom'
        else:
            kind = 'Mode' if key == profile.mode else 'Specialist'
        items.append((key, label, f'{kind:11}  {profile.description}'))
    items[1:] = sorted(items[1:], key=lambda row: (row[0] != agents.current, row[0] in agents.builtins))
    choices = [(key, title, detail) for key, (title, detail, _) in ACCESS.items()]

    def matches():
        if step == 3:
            return choices
        query = field.text.strip().casefold()
        return [row for row in items if query in ' '.join(row).casefold()]

    def changed(_):
        nonlocal index, error
        error = ''
        index = 0

    field.on_text_changed += changed
    editable = Condition(lambda: step < 3)
    moving = Condition(lambda: step in (0, 3, 4))

    def go(target):
        nonlocal step, index, offset, error
        step, offset, error = target, 0, ''
        text = {1: name, 2: instructions}.get(step, '')
        field.reset(Document(text, len(text)))
        index = list(ACCESS).index(access) if step == 3 else 0
        get_app().layout.focus(editor if editable() else content)

    @keys.add('escape', eager=True)
    def back(event):
        if step == 0 or (create and step == 1):
            event.app.exit()
        else:
            go(step - 1)

    @keys.add('c-c')
    @keys.add('c-d')
    def cancel(event):
        event.app.exit()

    @keys.add('up', filter=moving)
    @keys.add('down', filter=moving)
    @keys.add('s-tab', filter=moving)
    @keys.add('tab', filter=moving)
    @keys.add('pageup', filter=moving)
    @keys.add('pagedown', filter=moving)
    def move(event):
        nonlocal index, offset, error
        key = event.key_sequence[0].key
        delta = -1 if key in ('up', 's-tab', 'pageup') else 1
        if key in ('pageup', 'pagedown'):
            delta *= max(1, event.app.output.get_size().rows - 9)
        if step == 4:
            offset = max(0, offset + delta)
        else:
            count = max(1, len(matches()))
            index = (index + delta) % count if abs(delta) == 1 else min(count - 1, max(0, index + delta))
        error = ''

    def accept():
        nonlocal name, instructions, access, error
        try:
            if step == 0:
                rows = matches()
                if not rows:
                    return
                key = rows[index][0]
                if key != 'new':
                    get_app().exit(result=key)
                    return
            elif step == 1:
                name = ' '.join(field.text.split())
                agents.key(name)
            elif step == 2:
                instructions = field.text.strip()
                agents.validate_instructions(instructions)
            elif step == 3:
                access = choices[index][0]
            else:
                get_app().exit(result=agents.create(name, instructions, access))
                return
            go(step + 1)
        except (ValueError, OSError) as exc:
            error = str(exc)

    @keys.add('enter', eager=True)
    @keys.add('tab', filter=~moving)
    def next_step(event):
        accept()

    def click(row=None):
        def handler(event):
            nonlocal index
            if event.event_type == MouseEventType.MOUSE_UP and event.button == MouseButton.LEFT:
                if row is not None:
                    index = row
                accept()
                get_app().invalidate()
        return handler

    def width():
        return max(1, get_app().output.get_size().columns - 4)

    def title():
        progress = f'    {step}/4' if step else '    F4'
        return [('class:accent bold', '  ' + _fit_label(titles[step] + progress, width())),
                ('', '\n  ' + _fit_label(hints[step], width()))]

    def tool_summary(tools):
        allowed = agents.permissions(tools)
        return 'Session defaults' if allowed is None else ', '.join(sorted(allowed)) or 'None'

    def body():
        nonlocal offset
        cols = width()
        height = max(1, get_app().output.get_size().rows - 9)
        if step in (1, 2):
            note = 'Example: Docs reviewer' if step == 1 else 'Example: Review setup guides. Flag missing steps and suggest exact fixes.'
            return [('', '  ' + _fit_label(note, cols))]
        if step == 4:
            scope = tool_summary(ACCESS[access][2])
            lines = [f'Name: {name}', f'Access: {ACCESS[access][0]}', f'Tools: {scope}', '', 'Instructions', instructions]
            lines = [chunk for line in lines for chunk in (wrap(line, cols) or [''])]
            offset = min(offset, max(0, len(lines) - height))
            return [('', '\n'.join('  ' + _fit_label(line, cols) for line in lines[offset:offset + height]))]
        rows = matches()
        if not rows:
            return [('', '  ' + _fit_label('No matches. Edit the filter or press Esc.', cols))]
        start = max(0, min(index - height // 2, len(rows) - height))
        result = []
        for i in range(start, min(len(rows), start + height)):
            _, label, desc = rows[i]
            prefix = '● ' if i == index else '  '
            line = _fit_label(prefix + (f'{label:<26}  {desc}' if cols > 55 else f'{label}  {desc}'), cols)
            result.append(('', '\n  ' if i != start else '  '))
            result.append(('class:selected' if i == index else '', line.ljust(len(line) + cols - get_cwidth(line)), click(i)))
        return result

    def footer():
        label = ['Select', 'Next', 'Next', 'Next', 'Save and switch'][step]
        note = error
        if not note and step in (0, 3):
            rows = matches()
            if rows:
                key = rows[index][0]
                if step == 3:
                    note = 'Tools: ' + tool_summary(ACCESS[key][2])
                elif key != 'new':
                    note = 'Tools: ' + tool_summary(agents.profiles[key].tools)
                elif agents.invalid:
                    note = f'Skipped invalid profile: {agents.invalid[0]}'
                else:
                    note = 'Choose a name, instructions and tool access. Review before saving.'
        hint = 'Esc close' if not step or (step == 1 and create) else 'Esc back'
        if moving():
            hint += '   ↑↓ ' + ('scroll' if step == 4 else 'move')
        primary = _fit_label('Enter ' + label, width())
        remaining = width() - len(primary) - 3
        return [('bold', '  ' + _fit_label(note, width()) + '\n'),
                ('class:accent bold', '  ' + primary, click()),
                ('', '   ' + _fit_label(hint, remaining) if remaining > 0 else '')]

    editor = Window(BufferControl(buffer=field), height=lambda: 3 if step == 2 else 1,
                    style='class:input', wrap_lines=True)
    content = Window(FormattedTextControl(body, focusable=True), wrap_lines=False, always_hide_cursor=True)
    layout = Layout(HSplit([
        Window(FormattedTextControl(title), height=2, wrap_lines=False),
        ConditionalContainer(editor, filter=editable),
        Window(height=1), content,
        Window(FormattedTextControl(footer), height=2, wrap_lines=False),
    ]), focused_element=editor)
    style = Style.from_dict({
        'accent': 'fg:#73d7ed' if USE_COLOR else 'bold',
        'input': 'bg:#303030 fg:#eeeeee' if USE_COLOR else 'underline',
        'selected': 'bg:#164454 fg:#c6f6ff bold' if USE_COLOR else 'reverse bold',
    })
    return Application(layout=layout, key_bindings=keys, full_screen=True, mouse_support=True, style=style).run()
