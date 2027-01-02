"""Shared keyboard navigator for the full-screen prompt. No command runs on focus."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from jebat_cli_new import swarm
from jebat_cli_new.theme import _fit_label
from jebat_cli_new.workspace import safe_text


@dataclass
class Item:
    section: str
    label: str
    action: str = 'show'
    value: object = ''


TITLES = {'menu': 'Quick menu', 'search': 'Search workspace', 'history': 'Conversation history',
          'git': 'Review changes', 'tasks': 'Task inspector', 'agents': 'Pendekar · Subagents',
          'skills': 'Skill inspector', 'mcp': 'MCP inspector', 'timeline': 'Session timeline',
          'memory': 'Mimpi Recall', 'model': 'Model & context', 'pulse': 'Workspace Pulse',
          'phases': 'Pencak Live', 'file': 'File preview', 'queue': 'Message queue',
          'suggest': 'Suggestions', 'favorites': 'Favorites', 'shortcuts': 'Keyboard shortcuts',
          'pastes': 'Pasted text', 'rewind': 'Rewind conversation', 'sources': 'Research sources'}


def menu_items(sections):
    direct = {'/agent', '/agent new', '/context', '/memory', '/help', '/sessions', '/status', '/swarm board', '/tool list', '/studio tools',
              '/changes', '/timeline', '/pulse', '/mimpi-recall', '/pendekar', '/pencak-live', '/search'}
    for section, rows in sections:
        for label in rows:
            command = label.partition(' — ')[0]
            prefix = re.split(r'[<\[]', command, maxsplit=1)[0]
            yield Item(section, label, 'run' if command in direct else 'draft', prefix)


def file_target(root, reference):
    match = re.fullmatch(r'(.+?)(?::(\d+)(?:-\d+)?)?', reference)
    if not match:
        raise ValueError('No file selected.')
    path = (root / match[1]).resolve()
    if not path.is_relative_to(root) or any(p.startswith('.') for p in path.relative_to(root).parts):
        raise ValueError('Preview is limited to non-hidden workspace files.')
    if not path.is_file():
        raise ValueError('Not a regular workspace file.')
    return path, max(1, int(match[2] or 1))


def preview_file(root, reference):
    path, line_number = file_target(root, reference)
    start = max(1, line_number - 4)
    lines = []
    with path.open(encoding='utf-8', errors='replace') as stream:
        for number, line in enumerate(stream, 1):
            if number < start:
                continue
            if len(lines) >= 500:
                lines.append('… preview limited to 500 lines')
                break
            lines.append(f'{number:5}  {line.rstrip()[:500]}')
    return safe_text('\n'.join(lines)) or 'Empty file.'


class Inspector:
    def __init__(self, live, panel, commands, busy):
        self.live, self.panel, self.commands = live, panel, commands
        self.ws, self.busy = live.workspace, busy
        self.kind = ''
        self.saved = None
        self.items = []
        self.notice = ''
        self.index = self.offset = 0
        self.query = self.detail = ''
        self.pending = None

    def open(self, kind, reference=''):
        self.kind = kind
        self.index = self.offset = 0
        self.notice = self.detail = self.query = ''
        self.pending = None
        self.items = list(self._items(kind))
        self.matches = self.items
        if kind == 'file':
            self.matches = self.items = [Item('Files', reference, 'file', reference)]
            self.select()
        elif reference and kind in ('git', 'sources'):
            for index, item in enumerate(self.matches):
                if ((item.action == 'hunk' and item.value[0] is reference[0] and item.value[1] == reference[1]) or
                        (item.action == 'citation' and item.value[0] == reference)):
                    self.index = index
                    self.select()
                    break

    def favorite_key(self, item):
        if item.section in ('Skills', 'Loaded skills'):
            return '/skill ' + item.value.split(' ', 1)[1]
        if item.section == 'Commands':
            return item.value.strip()
        return ''

    def pin(self):
        if not self.matches or self.detail:
            return
        item = self.matches[self.index]
        key = self.favorite_key(item)
        if not key:
            self.notice = 'Select a command or skill first.'
            return
        try:
            self.live.composer.toggle(key)
        except OSError:
            self.notice = 'Cannot save favorites in this profile.'
            return
        query = self.query
        self.open(self.kind)
        self.filter(query)
        self.notice = ('Pinned ' if key in self.live.composer.favorites else 'Unpinned ') + key

    def move_queue(self, delta):
        if not self.matches or self.matches[self.index].action != 'queued':
            return
        queue = self.live.reader.busy['queued']
        index = self.matches[self.index].value
        dest = max(0, min(len(queue) - 1, index + delta))
        text = queue.pop(index)
        if delta:
            queue.insert(dest, text)
        query = self.query
        self.open('queue')
        self.filter(query)
        self.index = next((i for i, row in enumerate(self.matches) if row.action == 'queued' and row.value == dest), 0)
        if not delta:
            self.notice = 'Removed queued message.'

    def _favorites(self):
        favorites = self.live.composer.favorites
        for name, description in self.commands:
            if name in favorites:
                yield Item('Commands', f'{name}  {description}', 'draft', name + ' ')
        if any(key.startswith('/skill ') for key in favorites):
            for name, source in self.live.manager.list_skills():
                if '/skill ' + name in favorites:
                    yield Item('Skills', f'{name} · {source}', 'draft', '/skill ' + name)

    def _items(self, kind):
        from jebat_cli_new.command_palette import _project_files
        from jebat_cli_new.resume import _sessions
        from jebat_cli_new import jebat as cli
        live, ws = self.live, self.ws
        if kind == 'shortcuts':
            from jebat_cli_new.console_session import SHORTCUTS
            for group, keys in SHORTCUTS.items():
                for key, description in keys:
                    yield Item(group, f'{key:<17} {description}', 'show', key + ' · ' + description)
        if kind in ('suggest', 'favorites'):
            if kind == 'suggest':
                for name, reason in live.skills.preview(self.saved.text, live.agent, live.manager):
                    yield Item('AutoSkill preview', f'{name} · {reason}', 'show', f'{name}: {reason}\nEsc to return to your draft. /autoskill ask to confirm before loading.')
                for action in live.suggestions(not live.agent.messages, bool(live.agent.registry.get_active())):
                    yield Item('Next steps', action.label, 'draft', action.text)
            yield from self._favorites()
            if kind == 'suggest':
                for name in ('/skill ', '/model', '/resume', '/agent', '/review', '/context', '/shortcuts'):
                    yield Item('Commands', name, 'draft', name)
        if kind == 'pastes':
            for key, value in reversed(live.composer.pastes.items()):
                yield Item('Attachment', key, 'show', value)
        if kind == 'queue':
            for i, text in enumerate(live.reader.busy['queued']):
                yield Item('Queued', f'{i+1}. ' + safe_text(' '.join(text.split())), 'queued', i)
            for i, text in enumerate(live.composer.drafts):
                yield Item('Saved draft', safe_text(' '.join(text.split())), 'drafted', i)
        if kind == 'rewind':
            for i in range(len(live.agent.messages) - 1, -1, -1):
                msg = live.agent.messages[i]
                if msg.role == 'user':
                    yield Item(f'Before #{i+1}', safe_text(' '.join(msg.content.split())[:180]), 'rewind', i)
        if kind == 'menu':
            yield from menu_items(live.menu)
        if kind == 'search':
            for name, description in self.commands:
                yield Item('Commands', f'{name}  {description}', 'draft', name + ' ')
            for session in _sessions():
                if re.fullmatch(r'session_[\w.-]+', session['name']):
                    yield Item('Sessions', session['name'] + ' · ' + safe_text(session['preview']), 'draft', '/resume ' + session['name'])
            for path in _project_files(ws.root, limit=20000):
                relative = str(path.relative_to(ws.root))
                yield Item('Files', relative, 'file', relative)
        if kind in ('skills', 'search'):
            for name, source in live.manager.list_skills():
                active = name in self.panel.skills
                label = live.skills.reasons.get(name, 'loaded') if active else source
                yield Item('Loaded skills' if active else 'Skills', f'{name} · {label}', 'draft',
                           ('/unskill ' if active else '/skill ') + name)
        if kind == 'mcp':
            for server in self.panel.servers or []:
                if server.startswith('(disabled) '):
                    yield Item('Disabled', server, 'show', 'Disabled in the MCP configuration.')
                else:
                    mcp = self.panel.mcp
                    health = getattr(mcp, 'health', None)
                    state = mcp.summary() if mcp and server == mcp.name else (
                        health.states.get(server, 'check connection') if health else 'check connection')
                    yield Item('MCP servers', f'{server} · {state}', 'draft', f'/mcp check {server}')
        if kind == 'history':
            from jebat_cli_new.preferred_name import read_name
            user_name = read_name() or 'You'
            for msg in reversed(live.agent.messages):
                if msg.role in ('user', 'assistant'):
                    yield Item(user_name if msg.role == 'user' else 'JEBAT', safe_text(msg.content), 'draft' if msg.role == 'user' else 'show', msg.content)
        if kind == 'sources' and live.reader:
            for number, source in live.reader.busy['transcript'].research():
                yield Item(f'[{number}]', source.title + ' · ' + source.url, 'citation', (number, source))
        if kind == 'timeline':
            for number, (event, text) in enumerate(reversed(ws.events)):
                yield Item(event, f'#{len(ws.events)-number}  ' + text.partition('\n')[0], 'show', text)
        if kind == 'tasks':
            for key, prompt, state in live.tasks:
                verb = 'reopen' if state == 'done' else 'done' if state == 'running' else 'start'
                yield Item('Tasks', f'#{key} · {state} · {safe_text(prompt)}', 'draft', f'/todo {verb} {key}')
            yield Item('Tasks', 'Add task', 'draft', '/todo add ')
        if kind == 'agents':
            for state, label in live.foreground:
                yield Item('Foreground', f'{state} · {label}', 'show', label)
            run = swarm.current()
            if run:
                for task in run.tasks:
                    yield Item('Subagents', safe_text(task.assignment()), 'job', task)
        if kind == 'memory':
            entries = cli._load_global_memory()
            for key, value in ws.recalled.items():
                prompt = live.last_prompt.lower()
                source = (key + ' ' + str(value)).lower()
                shared = sorted(set(prompt.split()) & set(source.split()))
                reason = 'Matched the request' if prompt in source else 'Shared terms: ' + ', '.join(shared[:6])
                entry = entries.get(key)
                current = entry.get('value') if isinstance(entry, dict) else entry
                detail = f'{reason}\nIncluded in the prompt.\n\n{value}'
                if current != value:
                    detail += f'\n\nCurrent saved value: {current}'
                yield Item('Used this turn', safe_text(key), 'memory', (key, safe_text(detail), entry))
            for key in sorted(entries, key=lambda k: str(entries[k].get('updated', '')) if isinstance(entries[k], dict) else '', reverse=True):
                entry = entries[key]
                value = entry.get('value', '') if isinstance(entry, dict) else entry
                if key not in ws.recalled:
                    yield Item('Recent memory', safe_text(f'{key} · {value}'), 'memory', (key, safe_text(value), entry))
        if kind == 'git':
            for path, change in ws.changes.items():
                status = 'Kept' if change.accepted else 'Session edits'
                label = safe_text(path.relative_to(ws.root))
                yield Item(status, label, 'edit', path)
                if not change.accepted:
                    for span, diff in change.hunks():
                        yield Item('Hunk', f'{label}:{span[2]+1}  {diff.partition(chr(10))[0]}', 'hunk', (change, span, diff))
            ws.git = ws.git_files()
            for row in ws.git or ():
                yield Item('Git · view only', row, 'diff', row[3:])
        if kind == 'pulse':
            for title, rows in [('Git', ws.git or ()), ('Jobs', ws.services()), ('Tests', ws.tests), ('Diagnostics', ws.diagnostics)]:
                for row in rows or ['None observed']:
                    yield Item(title, row, 'show', row)
        if kind == 'model':
            for text in live.model_info(self.panel):
                yield Item('Model', text, 'show', text)
            yield Item('Context', 'Compact conversation', 'draft', '/compact ')
        if kind == 'phases':
            for name, value in reversed(ws.events):
                if name in ('Plan', 'Execute', 'Verify', 'Deliver', 'Failed', 'Cancelled', 'Edit', 'Skipped', 'Paused', 'Deliver · tool errors', 'Review'):
                    yield Item(name, value.split('\n')[0], 'show', value)

    def filter(self, text):
        if self.query == text:
            return
        from jebat_cli_new.command_palette import fuzzy_match
        self.index = self.offset = 0
        self.query = text
        self.pending = None
        self.detail = self.notice = ''
        query = text.strip().casefold()
        if not query:
            self.matches = self.items
        else:
            exact, other = [], []
            for item in self.items:
                label = item.label.casefold()
                if query in label:
                    exact.append(item)
                elif fuzzy_match(query, label) or query in item.section.casefold():
                    other.append(item)
            self.matches = exact + other
        self.index = min(self.index, max(0, len(self.matches) - 1))

    def move(self, delta, section=False):
        if self.detail and section and self.kind in ('timeline', 'sources'):
            self.index = (self.index + delta) % len(self.matches)
            self.select()
            return
        if self.detail:
            self.offset = max(0, self.offset + delta)
        elif self.matches:
            if section:
                heads = [i for i, row in enumerate(self.matches) if not i or row.section != self.matches[i-1].section]
                current = max(i for i, pos in enumerate(heads) if pos <= self.index)
                self.index = heads[(current + delta) % len(heads)]
            else:
                if abs(delta) == 1:
                    self.index = (self.index + delta) % len(self.matches)
                else:
                    self.index = min(len(self.matches) - 1, max(0, self.index + delta))
        self.pending = None
        self.notice = ''

    def select(self):
        self.filter(self.query)
        if not self.matches:
            return
        item = self.matches[self.index]
        op, value = item.action, item.value
        self.offset = 0
        try:
            if self.pending:
                if self.pending == 'reject':
                    message = self.ws.review_hunk(*value[:2], reject=True) if op == 'hunk' else self.ws.review(value, reject=True)
                elif self.pending == 'rewind':
                    self.live.rewind(value)
                    message = 'Conversation restored. Files unchanged. Esc to return.'
                elif self.pending == 'forget':
                    from jebat_cli_new import jebat as cli
                    entries = cli._load_global_memory()
                    if value[0] not in entries or entries[value[0]] != value[2]:
                        raise ValueError('Memory changed. Reopen Mimpi Recall.')
                    del entries[value[0]]
                    cli._save_global_memory(entries)
                    self.ws.recalled.pop(value[0], None)
                    self.live.refresh_memory()
                    message = 'Removed from memory. Previous chat messages are unchanged.'
                elif self.pending == 'stop':
                    stopped = swarm.current().stop(value.id)
                    message = 'Stopped ' + value.id if stopped else 'Already finished.'
                self.open(self.kind)
                self.notice = message
                return
            if op in ('queued', 'drafted'):
                queue = self.live.reader.busy['queued'] if op == 'queued' else self.live.composer.drafts
                return Item('Edit', 'Return to composer', 'draft', queue.pop(value))
            if op == 'rewind':
                messages = self.live.agent.messages
                preview = '\n'.join(f'{m.role}: {safe_text(m.content)[:300]}' for m in messages[value:value+2])
                self.detail = f'Keep {value} messages · remove {len(messages)-value}. Files stay unchanged.\n\nFirst removed:\n{preview}'
                self.pending = 'rewind'
                self.notice = 'Enter restores conversation only · Esc cancels'
                return
            if op in ('draft', 'run'):
                if self.busy:
                    self.notice = 'Finish the current turn before choosing this command.'
                else:
                    return item
            elif op == 'file':
                self.detail = preview_file(self.ws.root, value)
            elif op == 'edit':
                self.detail = safe_text(self.ws.changes[value].diff())
            elif op == 'hunk':
                self.detail = safe_text(value[2])
            elif op == 'diff':
                self.detail = safe_text(self.ws.git_diff(value))
            elif op == 'job':
                self.detail = safe_text(value.details())
            elif op == 'citation':
                number, source = value
                self.detail = f'[{number}] {source.url}\n\n{source.excerpt or "No excerpt returned."}'
            elif op == 'memory':
                self.detail = value[1] or '(empty)'
            else:
                self.detail = safe_text(value) or '(empty)'
        except (ValueError, OSError, RuntimeError) as error:
            self.notice = safe_text(error)
            self.pending = None

    def action(self, key):
        if not self.detail or not self.matches:
            return
        item = self.matches[self.index]
        if self.busy and item.action not in ('job', 'file'):
            return
        if item.action == 'file' and key == 'o':
            import subprocess
            try:
                path, line = file_target(self.ws.root, item.value)
                subprocess.Popen(['code-insiders', '--goto', f'{path}:{line}'], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.notice = 'Sent to VS Code Insiders.'
            except (ValueError, OSError) as error:
                self.notice = safe_text(error)
        elif item.action == 'hunk' or (item.action == 'edit' and not self.ws.changes[item.value].accepted):
            if key == 'r':
                self.pending = 'reject'
                unit = 'hunk' if item.action == 'hunk' else 'file edit'
                self.notice = f'Reject this {unit}? Enter restores it · Esc cancels'
            if key == 'a':
                try:
                    message = self.ws.review_hunk(*item.value[:2]) if item.action == 'hunk' else self.ws.review(item.value)
                    self.open('git')
                    self.notice = message
                except (ValueError, OSError) as error:
                    self.notice = safe_text(error)
        elif item.action == 'job' and key == 'x' and item.value.state() in ('waiting', 'running'):
            self.pending = 'stop'
            self.notice = f'Stop {item.value.id}? Enter confirms · Esc cancels'
        elif item.action == 'memory' and key == 'x':
            self.pending = 'forget'
            self.notice = 'Forget this memory? Enter confirms · Esc cancels'
        elif item.action == 'memory' and key == 'e':
            name = item.value[0]
            if re.fullmatch(r'[\w:.-]+', name):
                return Item('Memory', name, 'draft', f'/mem+ {name} ')
            self.notice = 'This memory key cannot be edited with /mem+.'

    def render(self, width, height, text, click):
        self.filter(text)
        width = max(8, width - 4)
        limit = max(1, height - 4)
        header = f'{TITLES[self.kind]}   {self.index + 1 if self.matches else 0}/{len(self.matches)}'
        if self.kind == 'agents' and self.items:
            agents = [item.value for item in self.items if item.action == 'job']
            if agents:
                completed = sum(task.state() == 'done' for task in agents)
                header = f'{TITLES[self.kind]} · {completed}/{len(agents)} succeeded'
        out = [('class:action bold', '  ' + _fit_label(header, width))]
        hint = '↑↓ move · ←→ section · type to filter · Enter select · Esc close'
        if self.matches and width <= 46:
            header = f'{TITLES[self.kind]} · {self.matches[self.index].section}'
            out[0] = ('class:action bold', '  ' + _fit_label(header, width))
            hint = '↑↓ move · Enter select · Esc back'
        if self.kind == 'queue':
            hint = 'Enter edit in composer · Ctrl+↑↓ move · Delete remove · Esc back'
        if self.kind in ('search', 'skills', 'favorites', 'suggest'):
            hint = 'Ctrl+F pin/unpin · ' + hint
        if self.detail:
            item = self.matches[self.index]
            hint = '↑↓ scroll · PgUp/PgDn · Esc back'
            if self.kind in ('timeline', 'sources'):
                hint = '←→ previous/next · ' + hint
            if not self.busy or item.action in ('file', 'job'):
                if item.action == 'file':
                    hint = 'O open in VS Code Insiders · ' + hint
                elif item.action == 'hunk' or (item.action == 'edit' and not self.ws.changes[item.value].accepted):
                    hint = 'A keep · R reject · ' + hint
                elif item.action == 'job':
                    hint = 'X stop · Enter refresh · ' + hint
                elif item.action == 'memory':
                    hint = 'E correct · X forget · ' + hint
            out.append(('bold', '\n  ' + _fit_label(item.label, width)))
            import textwrap
            lines = [chunk for line in self.detail.splitlines() for chunk in (textwrap.wrap(line, width, replace_whitespace=False, drop_whitespace=False) or [''])]
            self.offset = min(self.offset, max(0, len(lines) - limit))
            for line in lines[self.offset:self.offset + limit]:
                style = 'class:success' if line.startswith('+') else 'class:failed' if line.startswith('-') else ''
                out.append((style, '\n  ' + _fit_label(line, width)))
        elif not self.matches:
            empty = {'favorites': 'Ctrl+K to search, Ctrl+F to pin a command or skill.', 'queue': 'Queue empty. Enter during a turn adds a message.', 'pastes': 'Paste a long block to attach it.'}
            out.append(('', '\n  No matches.' if text else '\n  ' + empty.get(self.kind, 'Nothing here yet.')))
        else:
            start = max(0, min(self.index - limit // 2, len(self.matches) - limit))
            for i in range(start, min(len(self.matches), start + limit)):
                item = self.matches[i]
                first = i == start or self.matches[i - 1].section != item.section
                section = _fit_label(item.section, 19) if first else ''
                key = self.favorite_key(item)
                star = '★ ' if key and key in self.live.composer.favorites else ''
                text_label = star + item.label.partition('\n')[0]
                label = f'{section:<19}  {text_label}' if width > 46 else text_label
                if item.action == 'job':
                    import time
                    task = item.value
                    label = f'{task.state()} · {int((task.finished or time.time())-task.started)}s  {text_label}'
                prefix = '● ' if i == self.index else '  '
                out.append(('', '\n  '))
                selected = i == self.index
                if selected:
                    from prompt_toolkit.utils import get_cwidth
                    line = _fit_label(prefix + label, width)
                    out.append(('class:selection', line + ' ' * (width - get_cwidth(line)), click(i)))
                elif width > 46 and item.action != 'job':
                    out.append(('class:placeholder', prefix + f'{section:<19}  ', click(i)))
                    style = ''
                    if self.kind == 'phases':
                        if ' · failed · ' in label or item.section == 'Failed':
                            style = 'class:failed'
                        elif item.section in ('Skipped', 'Paused', 'Cancelled', 'Deliver · tool errors'):
                            style = 'class:literal'
                        elif item.section == 'Verify':
                            style = 'class:success'
                    out.append((style, _fit_label(text_label, width - 23), click(i)))
                else:
                    out.append(('', _fit_label(prefix + label, width), click(i)))
        out.append(('class:action', '\n\n  ' + _fit_label(self.notice or hint, width)))
        return out
