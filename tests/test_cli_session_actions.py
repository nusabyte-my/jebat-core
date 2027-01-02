import io
import sys
from types import SimpleNamespace as NS

import pytest

from jebat_cli_new import jebat as cli, resume, swarm
from jebat_cli_new.console_session import Composer, Usage, completion_report, recovery_hint
from jebat_cli_new.inspectors import Inspector
from jebat_cli_new.live_console import LiveConsole
from jebat_cli_new.repl_console import _Transcript, _context_breakdown, ReplState
from jebat_cli_new.session_screen import ConsoleScreen, patch_preview
from jebat_cli_new.theme import SessionPanel, _clean
from jebat_cli_new.workspace import Change, Workspace


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, '_JEBAT_HOME', tmp_path)
    monkeypatch.setattr(cli, 'SESSIONS_DIR', tmp_path / 'sessions')
    monkeypatch.setattr(cli, 'MEMORY_FILE', tmp_path / 'memory.json')
    monkeypatch.setattr(cli, '_load_dream_state', lambda: {})
    monkeypatch.setattr(cli.SkillManager, '_WORKSPACE_DIR', tmp_path)
    console = LiveConsole(None, {})
    agent = cli.Agent(NS(get_active=lambda: None))
    console.attach(agent, cli.SkillManager(), True)
    console.reader = NS(busy={'queued': [], 'transcript': _Transcript(io.StringIO())})
    return console


def test_queue_filter_moves_actual_item_and_preserves_unsent_text(live):
    queue = live.reader.busy['queued']
    queue.extend(['review', 'test', 'compile'])
    view = Inspector(live, None, [], True)
    view.open('queue')
    view.filter('compile')
    view.move_queue(-1)
    assert queue == ['review', 'compile', 'test']
    assert view.select().value == 'compile'
    view.open('queue')
    view.move_queue(0)
    assert queue == ['test']
    live.composer.protect('unfinished text')
    view.open('queue')
    view.move(1)
    assert view.select().value == 'unfinished text'
    assert queue == ['test']


def test_paste_roundtrip_and_profile_favorites(live):
    composer = live.composer
    text = '!not a command\n' + 'message\n' * 40
    key = composer.paste(text)
    assert '\n' not in key and not key.startswith('!')
    other = composer.paste(key + text)
    assert composer.expand('Explain ' + other) == 'Explain ' + key + text
    composer.toggle('/skill database')
    restarted = Composer(live.workspace.home)
    assert '/skill database' in restarted.favorites and restarted.expand(key) == key
    restarted.toggle('/skill database')
    assert not Composer(live.workspace.home).favorites


def test_rewind_is_previewed_and_checkpoints_original_without_touching_disk_edits(live, tmp_path):
    file = tmp_path / 'script.py'
    file.write_text('keep')
    live.agent.messages = [cli.AgentMessage('user', 'first'), cli.AgentMessage('assistant', 'one'),
                           cli.AgentMessage('user', 'second'), cli.AgentMessage('assistant', 'two')]
    live.model = 'original'
    view = Inspector(live, None, [], False)
    view.open('rewind')
    view.select()
    assert 'second' in view.detail and len(live.agent.messages) == 4
    view.select()
    assert live.agent.messages[-1].content == 'one' and file.read_text() == 'keep'
    saved = resume._sessions()[0]
    assert saved['turns'] == 4 and resume.model_of(saved['file']) == 'original'
    assert cli._load_session_by_id(saved['name'])[-1].content == 'two'


def test_branch_resume_outranks_newer_other_projects(live, monkeypatch):
    for branch in [('one', 'main'), ('one', 'test'), ('two', 'main')]:
        monkeypatch.setattr(resume, '_location', lambda: branch)
        cli._fork_session([cli.AgentMessage('user', ' '.join(branch))])
    monkeypatch.setattr(resume, '_location', lambda: ('one', 'main'))
    assert [row['preview'] for row in resume._sessions()] == ['one main', 'one test', 'two main']


def test_review_keep_insert_reject_delete_and_refuse_stale_hunk(tmp_path):
    path = tmp_path / 'a'
    ws = Workspace(tmp_path)
    middle = b''.join(f'{n}\r\n'.encode() for n in range(20))
    path.write_bytes(b'new\r\n' + middle)
    change = ws.changes[path] = Change(path, middle + b'old', path.read_bytes())
    (insert, _), (delete, _) = change.hunks()
    ws.review_hunk(change, insert)
    with pytest.raises(ValueError):
        ws.review_hunk(change, delete, True)
    current = ws.changes[path]
    (span, _), = current.hunks()
    path.write_bytes(b'external')
    with pytest.raises(ValueError):
        ws.review_hunk(current, span, True)
    assert path.read_bytes() == b'external'
    path.write_bytes(current.after)
    ws.review_hunk(current, span, True)
    assert path.read_bytes() == b'new\r\n' + middle + b'old'
    assert next((tmp_path / 'rejected').iterdir()).read_bytes() == current.after


def test_multiline_patch_discloses_scope_and_newline_changes():
    preview = patch_preview(dict(path='app.js', old_string='run()\nstop()\n',
                                 new_string='run()\nclose()', replace_all=True))
    assert 'app.js · all matches' in preview
    assert '\n-stop()\n+close() [no newline]' in preview
    assert 'old_string' not in preview and '\\n' not in preview
def test_exact_approval_scope_and_no_persistent_grant(tmp_path, monkeypatch):
    screen = ConsoleScreen(None)
    answers = iter(['inspect', 'session', 'no', 'no', 'no'])
    screen.question = lambda *args, **kw: next(answers)
    assert screen.approve('shell_exec', {'command': 'echo yes'})
    assert screen.approve('shell_exec', {'command': 'echo yes'})
    assert not screen.approve('shell_exec', {'command': 'echo no'})
    assert not screen.approve('terminal', {'command': 'echo yes'})
    monkeypatch.chdir(tmp_path)
    assert not screen.approve('shell_exec', {'command': 'echo yes'})
    assert not ConsoleScreen(None).grants


def test_health_never_hides_an_unchecked_or_failed_server():
    health = NS(states={'docs': 'checking'}, failures=[])
    mcp = NS(status='connected', name='local', count=3, health=health)
    panel = SessionPanel('v', ['local', 'docs', '(disabled) other'], [], mcp=mcp)
    assert not panel.connected_summary()
    health.states['docs'] = '2 tools'
    assert '2/2 connected' in _clean(panel.sidebar(35, 14))
    health.failures.append('docs')
    health.states['docs'] = 'timeout'
    assert 'docs · timeout' in _clean(panel.sidebar(35, 14))
    assert 'Failed: docs' in _clean(panel.welcome(40, 12, compact=True))


def test_skill_preview_does_not_change_agent_or_reasons(live):
    (live.manager.skills_dir / 'database.md').write_text('SQL guidance')
    preview = live.skills.preview('inspect SQL query', live.agent, live.manager)
    assert 'tokens' in preview[0][1] and 'sql' in preview[0][1]
    assert not live.skills.reasons and 'database' not in live.agent.active_skill_names


def test_memory_forget_checks_revision(live):
    cli.memory_store('favorite', 'blue')
    live.workspace.recalled['favorite'] = 'blue'
    live.last_prompt = 'blue'
    picker = Inspector(live, None, [], False)
    picker.open('memory')
    picker.select()
    assert 'Included in the prompt' in picker.detail
    assert picker.action('e').value == '/mem+ favorite '
    picker.action('x')
    cli.memory_store('favorite', 'new')
    picker.select()
    assert cli.memory_list()['favorite'] == 'new'
    picker.open('memory')
    picker.select()
    picker.action('x')
    picker.select()
    assert 'favorite' not in cli.memory_list()


def test_usage_keeps_provider_rounds_separate_and_does_not_invent_rates(live, monkeypatch):
    monkeypatch.setattr(cli, 'MODEL_CATALOG', {'models': [('known', '', 8192, 1024, 1, 3, '')]})
    usage = Usage()
    for provider, tokens, model in [('a', 7, 'known'), ('a', 13, 'known'), ('b', 10, 'other')]:
        usage.add(NS(provider=provider, tokens_used=tokens), None, model)
    rows = '\n'.join(usage.rows())
    assert 'a / known · 20 tokens · est. $0.00002–$0.00006' in rows
    assert 'b / other · 10 tokens · price unknown' in rows
    live.usage.context = {'Attached files': 1200, 'Memory': 400}
    st = ReplState(live.agent, live.agent.registry, None, live.manager, status_state={'live': live})
    report = _context_breakdown(st)
    assert '1,600' in report and '75%' in report and '25%' in report


def test_only_successful_check_commands_count_as_verification(live):
    result = NS(tool_log=[{'tool': 'terminal', 'args': {'command': cmd}, 'ok': ok, 'out': out}
                          for cmd, ok, out in [('pytest', False, 'failed'), ('echo pytest', True, 'pytest'),
                                               ('npm test', False, 'denied'), ('go test ./...', True, 'ok')]])
    report = dict(completion_report(NS(tasks=[], finished=[]), result, False, False))
    assert report['Verified'] == 'go test ./...'
    assert report['Blocked'] == 'terminal' and report['Skipped'] == 'terminal'
    live.workspace.observe('terminal', {'command': 'pytest'}, '4 failed', False, None)
    other = Workspace(live.workspace.home)
    other.load_checks()
    assert other.recent_failure == '4 failed'
    assert [recovery_hint(s)[0] for s in ('401', '429', 'connection refused', 'no provider configured')] == [
        'Authentication', 'Rate limit', 'Network', 'Configuration']


def test_dependency_blocks_failed_prerequisite_without_launching_child(live):
    run = swarm.SwarmRun()
    with pytest.raises(ValueError):
        run.launch(['first', 'after:t3 invalid'])
    assert not run.tasks
    a, b = run.launch(['inspect @one.py', 'after:t1 inspect @two.py'],
                      task_builder=lambda _: [sys.executable, '-c', 'raise SystemExit(1)'])
    assert b.launched.wait(3)
    assert b.state() == 'blocked' and not b.job_id
    assert 'after t1' in b.details() and 'two.py' in b.files
    assert a.state() == 'exited(1)'
