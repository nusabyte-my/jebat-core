"""Interactive session state shared by the composer, activity panel and slash commands."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass

from jebat.repl.redact import redact
from jebat_cli_new import swarm
from jebat_cli_new.auto_skills import AutoSkills
from jebat_cli_new.theme import C, _fit_label, cprint, theme
from jebat_cli_new.workspace import atomic_file, safe_text


@dataclass(frozen=True)
class Action:
    label: str
    text: str
    draft: bool = False


FEATURES = {'/menu': 'Quick menu', '/studio': 'Studio', '/cyber': 'Cyber menu',
            '/context': 'Context', '/skills': 'Skills', '/help': 'Help', '/agents': 'Agents'}


def release_actions(notes):
    # Only local, non-mutating commands may become buttons, not arbitrary release text.
    return [Action(label, cmd) for cmd, label in FEATURES.items()
            if any(re.search(r'(?<!\w)' + re.escape(cmd) + r'(?![\w/-])', note) for note in notes)][:3]


def confirm(text):
    from jebat_cli_new.session_screen import current_screen
    screen = current_screen.get()
    if screen and screen.active:
        title, _, detail = text.partition('\n')
        return screen.question(title, detail) == 'yes'
    try:
        return input(f'  {text} [y/N] ').strip().lower() in ('y', 'yes')
    except (EOFError, KeyboardInterrupt):
        return False


TODO_TOOL = {
    'name': 'todo',
    'description': 'Track multi-step work. Add a task with task text; start, complete (done), or reopen your own task by id.',
    'parameters': {'type': 'object', 'required': ['action'], 'properties': {
        'action': {'type': 'string', 'enum': ['list', 'add', 'start', 'done', 'reopen']},
        'task': {'type': 'string'}, 'id': {'type': 'integer'},
    }},
}


def speaker(role, user_name=''):
    if role == 'user':
        return f'  {theme.accent}◉ {user_name or "You"}{C.RESET}'
    return f'  {theme.success}◆ JEBAT{C.RESET}'


def clean_reply(text):
    return re.sub(r'^\s*\[(?:B|assistant|JEBAT)\][ \t]*\r?\n', '', text, count=1, flags=re.I)


def skill_card(skills, name, reason, log, width):
    path, source = skills._find_skill(name)
    body = next((text for _, text in skills.context_skills([name])), '')
    if not path or not body:
        return
    lines = [redact(_fit_label(line, 2048)) for line in body.splitlines()]
    detail = f'{source} · {path}'
    title = f'Loaded skill://{name}'
    log.append({'name': f'skill://{name}', 'args': {}, 'result': '\n'.join([detail, *lines]), 'ms': 0})
    del log[:-50]
    cprint(f'  ╭─ {theme.success}✓ {C.RESET}{theme.accent}{_fit_label(title, width - 9)}{C.RESET}')
    cprint(f'  │  {_fit_label(reason, width - 6)}')
    for line in lines[:3]:
        cprint(f'  │  {theme.muted}{_fit_label(line, width - 6)}{C.RESET}')
    extra = f'{len(lines) - 3} more lines · ' if len(lines) > 3 else ''
    cprint(f'  ├─ {_fit_label(extra + "Ctrl+O expand", width - 6)}')
    cprint(f'  ╰─ {_fit_label(detail, width - 6)}')


class LiveConsole:
    def __init__(self, taskdb, status):
        from jebat_cli_new import jebat as cli
        from jebat_cli_new.workspace import Workspace
        self.workspace = Workspace(cli._JEBAT_HOME)
        from jebat_cli_new.console_session import Composer, Usage
        self.composer = Composer(self.workspace.home)
        self.usage = Usage()
        self.report = []
        self.file_chars = 0
        self.reader = None
        self.recovery = None
        self.open_view = self.draft = ''
        self.agent = self.manager = None
        self.catalog = ()
        self.model = ''
        self.taskdb = taskdb
        self.status = status
        self.skills = AutoSkills()
        self.team = swarm.AutoSwarm()
        self.actions = []
        self.activity = None
        self.summary = ''
        self.foreground = []
        self.agent_tasks = set()
        self.last_prompt = ''
        self.focus = self.sidebar_hidden = False
        self.autofold = True
        self.rounds = 120
        self.card_mode = 'preview'
        self.handoff = ''
        self.paused_task = ''
        self.retry = self.failure = ''
        self.pin_file = self.workspace.home / 'instructions.txt'
        self.pins = []
        if not self.pin_file.is_symlink() and self.pin_file.is_file():
            try:
                if self.pin_file.stat().st_size <= 16384:
                    self.pins = self.pin_file.read_text(encoding='utf-8').splitlines()
            except (OSError, UnicodeError) as exc:
                cprint(f'  Could not load pinned instructions: {exc}')
        self.recalled = 0
        self.display_file = self.workspace.home / 'display.json'
        self.motion = True
        if self.display_file.is_file() and not self.display_file.is_symlink():
            try:
                prefs = json.loads(self.display_file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                prefs = None
            if isinstance(prefs, dict):
                for key in ('focus', 'motion', 'sidebar_hidden', 'autofold'):
                    if type(prefs.get(key)) is bool:
                        setattr(self, key, prefs[key])
                if prefs.get('card_mode') in ('compact', 'preview', 'full'):
                    self.card_mode = prefs['card_mode']
                if type(prefs.get('rounds')) is int and 1 <= prefs['rounds'] <= 500:
                    self.rounds = prefs['rounds']
        self.reduced_motion = os.environ.get('JEBAT_REDUCED_MOTION') == '1'
        if self.reduced_motion:
            self.motion = False
        self.settings = cli._JEBAT_HOME / 'onboarding.json'
        if self.settings.is_file():
            try:
                saved = json.loads(self.settings.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                saved = None
            if isinstance(saved, dict):
                if saved.get('skills') in ('on', 'off', 'ask'):
                    self.skills.mode = saved['skills']
                if saved.get('swarm') in ('on', 'off', 'ask'):
                    self.team.mode = saved['swarm']
        self.refresh()

    def save_display(self):
        from jebat_cli_new.workspace import atomic_file
        keys = ('focus', 'sidebar_hidden', 'card_mode', 'rounds', 'autofold', 'motion')
        prefs = {key: getattr(self, key) for key in keys}
        try:
            if self.reduced_motion:
                prefs.pop('motion')
                if self.display_file.is_file() and not self.display_file.is_symlink():
                    saved = json.loads(self.display_file.read_text(encoding='utf-8'))
                    if isinstance(saved, dict) and type(saved.get('motion')) is bool:
                        prefs['motion'] = saved['motion']
            atomic_file(self.display_file, json.dumps(prefs).encode())
        except (OSError, ValueError):
            return 'Could not save preferences. Changes apply to this session only.'
        return ''

    def attach(self, agent, manager, persist):
        from jebat_cli_new.chat_agents import ChatAgents
        from jebat_cli_new.workspace import Recovery
        self.agent, self.manager = agent, manager
        self.chat_agents = ChatAgents(agent, self.workspace.home)
        self.recovery = Recovery(self.workspace.home, persist and not agent.ghost_mode)
        if self.recovery.enabled:
            self.workspace.load_checks()
        for message in agent.messages:
            self.workspace.record(message.role.title(), message.content)

    def save(self, pending=''):
        if not self.recovery:
            return
        try:
            self.recovery.save(self.agent, self.workspace.events, pending)
        except OSError as exc:
            cprint(f'  Recovery unavailable: {exc}')

    def pin(self, arg):
        text = arg.strip()
        if not text:
            return '\n'.join(f'  {i}. {safe_text(s)}' for i, s in enumerate(self.pins, 1)) or 'No pins. Use /pin <instruction>.'
        pins = self.pins.copy()
        if text == '--clear':
            pins.clear()
        elif text.startswith('--remove '):
            index = text[9:].strip()
            if not index.isdecimal() or len(index) > 3 or not 1 <= int(index) <= len(pins):
                return 'Use /pin to check the instruction number.'
            pins.pop(int(index) - 1)
        elif text.startswith('--') or not text.isprintable() or len(text) > 400 or safe_text(text) != text:
            return 'Use /pin <instruction> (400 characters, no secrets), /pin --remove N or /pin --clear.'
        elif text in pins:
            return 'Already pinned.'
        elif len(pins) >= 10:
            return 'Ten pins saved. Remove one with /pin --remove N.'
        else:
            pins.append(text)
        if pins:
            atomic_file(self.pin_file, '\n'.join(pins).encode())
        else:
            self.pin_file.unlink(missing_ok=True)
        self.pins = pins
        return f'Pinned instructions: {len(pins)} · /pin to review'

    def handoff_summary(self):
        rows = []
        goal = self.last_prompt or next((m.content for m in reversed(self.agent.messages) if m.role == 'user'), '')
        if goal:
            rows.append('Request: ' + _fit_label(safe_text(goal), 300))
        rows.extend('Decision: ' + _fit_label(s, 180) for s in self.workspace.decisions()[-3:])
        rows.extend('Open: ' + row for row in self.task_rows[:5])
        if self.workspace.changes:
            paths = list(self.workspace.changes)[-6:]
            rows.append('Edited: ' + ', '.join(safe_text(p.relative_to(self.workspace.root)) for p in paths))
        rows.extend('Test: ' + text for text in self.workspace.tests[-3:])
        rows.extend(f'{title}: {detail[:320]}' for title, detail in self.report if detail != 'none observed')
        if self.failure:
            rows.append('Recovery: ' + self.retry)
        if self.paused_task:
            rows.append('Paused tool run · /more to resume')
        return '\n'.join(rows)

    def reset_turn(self):
        self.last_prompt = self.handoff = self.paused_task = self.retry = self.failure = ''
        self.report = []
        self.usage.context = {}
        self.workspace.recalled = {}
        self.workspace.phase = ''
        self.actions = []

    def is_continuation(self, task):
        return bool(self.paused_task) and (
            task.strip().casefold().rstrip('.') in ('continue', 'continue the previous task')
            or (self.failure and task == self.retry))

    def pause(self, task, log):
        from jebat_cli_new.tool_cards import _label
        rows = [self.paused_task or ('Original request: ' + safe_text(task)[:4000])]
        for item in log[-20:]:
            result = safe_text(item['out'])
            state = 'ok' if item['ok'] else 'failed'
            rows.append(f"{_label(item)} [{state}]: {result}")
        text = '\n'.join(rows)
        self.paused_task = text if len(text) <= 18000 else text[:4000] + '\n… earlier results omitted …\n' + text[-13500:]

    def set_model(self, model):
        if model != self.model:
            from jebat_cli_new import jebat as cli
            self.model = model
            self.catalog = next((row for rows in cli.MODEL_CATALOG.values() for row in rows
                                 if row[0].casefold() == model.casefold()), ())
            self.workspace.speed = ''

    def model_info(self, panel):
        used, limit = panel.context_tokens, panel.context_limit
        rows = [self.model or 'Not configured']
        if limit:
            rows.append(f'~{max(0, limit-used):,} tokens left')
            if used >= limit * .7:
                rows.append('Low context · /compact')
        else:
            rows.append('Context limit unknown')
        if len(self.catalog) >= 7:
            _, _, _, maximum, price_in, price_out, caps = self.catalog
            rows += [', '.join(caps), f'${price_in:g} in / ${price_out:g} out per 1M', f'{maximum:,} max output']
        else:
            rows.append('Capabilities & rates unknown')
        if self.workspace.speed:
            rows.insert(1, self.workspace.speed)
            if self.workspace.usage:
                rows.append(self.workspace.usage)
        return rows

    def refresh(self):
        from jebat_cli_new.resume import _age_label, _sessions
        self.refresh_tasks()
        self.recent = None
        for session in _sessions():
            if session['turns'] and re.fullmatch(r'session_[\w.-]+', session['name']):
                age = _age_label(session['age_s'])
                self.recent = Action(f'Resume · {age}', f"/resume {session['name']}")
                break
        self.refresh_memory()

    def refresh_tasks(self):
        self.tasks = self.taskdb.todos() if self.taskdb else []
        self.pending = [row for row in self.tasks if row[2] != 'done']
        self.task_rows = tuple(self._task_row(*row) for row in self.pending)

    @staticmethod
    def _task_row(key, prompt, state):
        return f"#{key} {state} · {_fit_label(redact(prompt), 120)}"

    def tree(self, limit=5):
        if not self.tasks:
            return []
        completed = len(self.tasks) - len(self.pending)
        lines = [f'TODO · Tasks {completed}/{len(self.tasks)}']
        visible = self.tasks
        if len(visible) > limit:
            visible = sorted(visible, key=lambda row: (row[2] == 'done', row[2] not in ('running', 'in_progress')))[:limit]
        for i, (key, prompt, state) in enumerate(visible):
            mark = {'done': '✓', 'running': '●', 'in_progress': '●', 'blocked': '×'}.get(state, '□')
            branch = '└─' if i == len(self.tasks) - 1 else '├─'
            lines.append(f'  {branch} {mark} #{key} {_fit_label(redact(prompt), 110)}')
        if len(visible) < len(self.tasks):
            lines.append(f'  └─ … {len(self.tasks)-len(visible)} more · /todo')
        return lines

    def refresh_memory(self):
        from jebat_cli_new import jebat as cli
        self.memories = len(cli.memory_list())
        self.dream = cli._load_dream_state().get('last_dream')
        self.dream_result = ''

    def dream_status(self):
        job = self.status.get('dream_job')
        if not job:
            return 'Mimpi · ' + (str(self.dream)[:10] if self.dream else 'idle')
        state = job.status()
        if state == 'done' and not self.dream_result:
            from jebat_cli_new import jobs
            output = jobs.output(job.id)
            counts = re.findall(r'(Processed|Patterns|Pruned):\s*(\d+)', output)
            self.dream_result = ' · '.join(f'{n} {k.lower()}' for k, n in counts) or 'done'
        return 'Mimpi · ' + (self.dream_result or state)

    def first_run(self, registry):
        return (not registry.configs and not self.settings.exists() and not self.recent
                and not (self.recovery and self.recovery.previous)
                and os.getenv('JEBAT_NO_ONBOARDING') != '1')

    def onboard(self, registry):
        from jebat_cli_new.command_palette import pick_from_list
        from jebat_cli_new import jebat as cli
        cfg = registry.get_active()
        choices = [('keep', f'Use {cfg.name} · {cfg.model}')] if cfg else []
        choices += [('ollama', 'Local model · Ollama'), ('add', 'Choose another provider and model'),
                    ('later', 'Explore without connecting'), ('skip', 'Skip setup')]
        provider = pick_from_list(choices, title='◆ Welcome to JEBAT    1/3 · Connect a model    Esc skips setup')
        if provider in ('ollama', 'add'):
            cli._interactive_add_provider(registry, 'ollama' if provider == 'ollama' else None)
        if provider not in (None, 'skip'):
            mode = pick_from_list([
                ('guided', 'Guided · load matching skills, ask before parallel work'),
                ('ask', 'Ask before loading skills or starting a swarm'),
                ('off', 'Manual · choose skills and agents yourself'),
            ], title='◆ JEBAT    2/3 · How should I help?    Tool approval stays unchanged')
            if mode:
                self.skills.mode = 'on' if mode == 'guided' else mode
                self.team.mode = 'off' if mode == 'off' else 'ask'
                first = pick_from_list([('menu', 'Explore commands'), ('skills', 'Choose a skill'),
                                        ('chat', 'Start a conversation')],
                                       title='◆ JEBAT    3/3 · First step    / commands · @ files · Ctrl+B sidebar')
                self.actions = [Action('Open menu', '/menu'), Action('Choose a skill', '/skills')]
                if first == 'skills':
                    self.actions.reverse()
                if first == 'chat':
                    self.actions = [Action('Explain project', 'Explain this project and where to start.', True)]
        try:
            self.settings.write_text(json.dumps({'skills': self.skills.mode, 'swarm': self.team.mode}), encoding='utf-8')
        except OSError:
            cprint('  Setup preferences apply to this session only. Could not save the profile.')
        if not registry.get_active():
            self.actions.insert(0, Action('Connect model', '/provider add'))
            if len(self.actions) == 1:
                self.actions.append(Action('Quick menu', '/menu'))
        cprint('  Setup closed. Use /onboard to revisit your choices.')

    def suggestions(self, home, configured):
        if self.recovery and (self.recovery.pending or (home and self.recovery.previous)):
            return [Action('Smart Continue', '/recover'), *self.actions[:2]]
        if self.actions:
            return self.actions
        actions = []
        if home and self.recent:
            actions.append(self.recent)
        if self.pending:
            actions.append(Action('Unfinished tasks', '/unfinished'))
        if not configured:
            actions.append(Action('Connect model', '/provider add'))
        if home:
            actions += [Action('Quick menu', '/menu'), Action('What’s new', '/changelog')]
        else:
            actions += [Action('Review diff', '/diff'), Action('Save session', '/session')]
        return actions[:4]

    def complete(self, step, elapsed, truncated):
        activity = self.activity
        errors = activity.finished.count(False)
        failed = step.response.text.lower().startswith('error:')
        status = 'Paused' if truncated else 'Request failed' if failed else 'Turn complete'
        parts = [status, f'{elapsed:.1f}s', f'{step.tokens:,} tokens']
        if activity.finished:
            count = len(activity.finished)
            parts.append(f"{count} tool" if count == 1 else f"{count} tools")
        if errors:
            parts.append(f'{errors} failed')
        self.summary = ' · '.join(parts)
        from jebat_cli_new.console_session import completion_report
        self.report = completion_report(activity, step, failed, truncated)
        self.workspace.speed = f'{step.tokens / elapsed:.1f} tokens/s · turn avg' if elapsed > 0 and step.tokens else ''
        self.workspace.usage = ''
        if step.tokens and len(self.catalog) >= 7:
            low, high = sorted(self.catalog[4:6])
            scale = step.tokens / 1_000_000
            self.workspace.usage = f'Last turn · ${low*scale:.5f}–${high*scale:.5f} at list rates'
        self.workspace.phase = 'Failed' if failed else 'Paused' if truncated else 'Deliver · tool errors' if errors else 'Deliver'
        self.workspace.record(self.workspace.phase, self.summary + '\n' + clean_reply(step.response.text))
        self.save(self.last_prompt if failed else '')
        self.recalled = activity.recalled
        self.activity = None
        self.refresh_memory()
        self.retry = self.failure = ''
        if failed or errors:
            failure = next((item for item in reversed(getattr(step, 'tool_log', ())) if not item['ok']), None)
            if failed:
                self.provider_failure(step.response.text)
            else:
                self.failure_actions(failure)
        elif truncated:
            self.actions = [Action('Review diff', '/changes')]
        elif any(item['tool'] in {'write_file','patch','file_patch','terminal'} for item in step.tool_log):
            self.actions = [Action('Review diff', '/changes'), Action('Run tests', 'Run the tests for the changes you just made.', True),
                            Action('Commit…', '/commit ', True)]
        else:
            self.actions = [Action('Explain more', 'Explain the last answer in more detail.', True), Action('Save session', '/session')]
        if truncated:
            self.actions.insert(0, Action('Continue', '/more'))
        return failed or errors or truncated

    def provider_failure(self, error):
        from jebat_cli_new.console_session import recovery_hint
        label, hint, command = recovery_hint(error)
        self.failure = f'{label}: {safe_text(error)[:500]}\n{hint}'
        self.retry = self.last_prompt
        self.actions = [Action(label + ' · ' + command, command), Action('Retry…', self.retry, True)]
        return hint

    def rewind(self, index):
        from jebat_cli_new import jebat as cli
        messages = self.agent.messages
        if self.recovery.enabled:
            cli._fork_session(messages, self.model)
        self.agent.messages = messages[:index]
        self.reset_turn()
        self.workspace.events.clear()
        for message in self.agent.messages:
            self.workspace.record(message.role.title(), message.content)
        self.reader.busy['transcript'].reset(self.agent.messages)
        self.save()

    def briefing(self):
        ws = self.workspace
        if self.recovery and self.recovery.previous:
            yield 'Interrupted turn · /recover'
        if self.pending:
            yield f'{len(self.pending)} unfinished · {self.task_rows[0]}'
        if ws.recent_failure:
            yield 'Last test failed · ' + ws.recent_failure
        if ws.git:
            yield safe_text(f'{len(ws.git)} changes · ' + ', '.join(row[3:] for row in ws.git[:3]) + ' · /review')

    def failure_actions(self, failure=None):
        if not failure:
            self.failure = ''
            self.retry = self.last_prompt
            self.actions = [Action('Inspect tools', '/tool log'), Action('Retry…', self.retry, True),
                            Action('Explain error', 'Explain the last failure and suggest a fix.', True)]
            return
        name = failure['tool']
        out = failure['out'].lower()
        from jebat_cli_new.console_session import recovery_hint
        category, suggestion, _ = recovery_hint(out)
        if name.startswith('mcp_') and category != 'Request failed':
            hint = f'{category}: check this server with /mcp check before retrying.'
        elif category != 'Request failed' and category != 'Network':
            hint = suggestion
        elif any(word in out for word in ('denied', 'rejected', 'cancelled', 'blocked', 'permission')):
            hint = 'Explain the restriction and propose a permitted alternative. Do not retry the blocked operation.'
        elif 'timeout' in out or 'timed out' in out:
            hint = 'Check for partial results and narrow the request before retrying.'
        elif 'no such file' in out or 'not found' in out:
            hint = 'Check the working directory and locate the missing path or dependency before retrying.'
        elif name.startswith('mcp_'):
            hint = 'Check the server connection before retrying.'
        elif 'schema' in out or 'argument' in out:
            hint = 'Check the tool schema and correct the arguments before retrying.'
        else:
            hint = 'Diagnose the error and retry only the failed step if safe. Do not repeat successful changes.'
        from jebat_cli_new.tool_cards import _label
        self.retry = f'Recover from the failed step: {_label(failure)}. {hint}'
        self.actions = [Action('Inspect failure', '/failure'), Action('Recover…', self.retry, True)]
        self.failure = f"{name} · {failure['ms']} ms\n{safe_text(failure['out'])}\n{hint}"
        if name.startswith('mcp_'):
            self.actions.append(Action('MCP status', '/mcp'))
        elif name in ('terminal', 'shell_exec', 'execute_code'):
            self.actions.append(Action('Diagnostics', '/pulse'))

    def update_tasks(self, args):
        operation = args.get('action')
        if operation == 'list':
            return self.todo('')
        if operation == 'add':
            text = args.get('task')
            if not isinstance(text, str) or not text.strip() or len(text) > 240 or not text.isprintable():
                return 'Error: provide one task of up to 240 printable characters.'
            key = self.taskdb.add_task(redact(text.strip()), status='pending', tag='todo')
            self.agent_tasks.add(key)
            return self.todo('')
        key = args.get('id')
        if operation not in ('start', 'done', 'reopen') or type(key) is not int or key not in self.agent_tasks:
            return 'Error: only tasks added by this session can be updated by the agent.'
        return self.todo(f'{operation} {key}')

    def todo(self, arg):
        operation, _, text = arg.strip().partition(' ')
        states = {'start': 'running', 'done': 'done', 'reopen': 'pending'}
        if operation == 'add' and text.strip():
            self.taskdb.add_task(text.strip(), status='pending', tag='todo')
        elif operation in states and text.isdecimal() and len(text) < 18:
            if not self.taskdb.update_todo(int(text), states[operation]):
                return 'Unknown task. Use /unfinished for the active list.'
        elif operation:
            return 'Usage: /todo add <task> | /todo start|done|reopen <id>'
        self.refresh_tasks()
        return '\n'.join(self.tree(len(self.tasks))) or 'No tasks yet. Use /todo add <task>.'

    def run_specialist(self, agent, role, task):
        from jebat_cli_new.tool_cards import TurnActivity

        cfg = agent.registry.get_active()
        label = _fit_label(redact(f"{role} · {cfg.model if cfg else 'no provider'} · {task}"), 240)
        self.foreground.append(('running', label))
        agent.spinner = self.reader
        self.reader.busy['interrupt'] = False
        busy = self.reader.busy
        busy['activity'] = self.activity = TurnActivity(busy['panel'], self.motion, busy['transcript'])
        state = 'failed'
        try:
            result = agent.step(task, activity=self.activity)
            if not result.response.text.lower().startswith('error:') and not agent.truncated:
                state = 'done'
            return result
        except KeyboardInterrupt:
            state = 'cancelled'
            raise
        finally:
            self.foreground[-1] = (state, label)
            self.activity = None

    def agents(self):
        rows = list(self.foreground)
        run = swarm.current()
        if run:
            for task in run.tasks:
                label = ' · '.join(x for x in (task.id, task.role, task.model, task.prompt) if x)
                rows.append((task.state(), _fit_label(redact(label), 240)))
        return tuple(rows)

    def sidebar(self):
        sections = []
        if self.activity:
            sections.append(('Pencak Live', (self.workspace.phase or 'Working', *self.activity.short_status())))
        elif self.workspace.phase:
            sections.append(('Pencak Live', (self.workspace.phase,)))
        if agents := self.agents():
            active = sum(state == 'running' for state, _ in agents)
            sections.append((f'Subagents · {active} running', tuple(
                f'{state} · {name.split(" · ", 2)[0]}' for state, name in agents if state != 'done'
            ) or ('Finished',)))
        if self.pending:
            sections.append((f'TODO · {len(self.pending)} open', self.task_rows[:3]))
        if self.reader and self.reader.busy.get('panel'):
            sections.append(('Model', tuple(self.model_info(self.reader.busy['panel']))))
        recalled = ', '.join(self.workspace.recalled) or f'{self.recalled} recalled last turn'
        sections.append(('Session', (f'Memory · {self.memories} stored', recalled, self.dream_status(),
                                    f'Skills {self.skills.mode} · Swarm {self.team.mode}')))
        sections.append(('Workspace Pulse', self.workspace.pulse() + (', '.join(self.skills.stack),)))
        return tuple(sections)
