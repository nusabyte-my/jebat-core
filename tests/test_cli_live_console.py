import json
from types import SimpleNamespace

import pytest

from jebat_cli_new import jebat as cli, swarm
from jebat_cli_new._swarm_worker import Specialist
from jebat_cli_new.auto_skills import AutoSkills
from jebat_cli_new.live_console import LiveConsole, clean_reply, skill_card, release_actions
from jebat_cli_new.tool_cards import TurnActivity, tool_failed


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, '_JEBAT_HOME', tmp_path)
    monkeypatch.setattr(cli, 'TASKS_DB', tmp_path / 'tasks.db')
    monkeypatch.setattr(cli, 'SESSIONS_DIR', tmp_path / 'sessions')
    monkeypatch.setattr(cli, 'MEMORY_FILE', tmp_path / 'memory.json')
    monkeypatch.setattr(cli, '_load_dream_state', lambda: {})
    monkeypatch.setattr(cli.SkillManager, '_WORKSPACE_DIR', tmp_path)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('JEBAT_NO_ONBOARDING', raising=False)
    monkeypatch.chdir(tmp_path)
    db = cli.TaskDB()
    try:
        yield db
    finally:
        db.conn.close()


def test_profile_name_requires_confirmation_and_never_edits_project(profile, monkeypatch, tmp_path):
    from jebat_cli_new.preferred_name import preference, read_name
    from jebat_cli_new import safety
    monkeypatch.setattr(safety, 'CONFIRM_HOOK', lambda *_: False)
    args = {'action': 'set', 'name': 'Nur Éva'}
    cli.execute_tool('preferred_name', args, yolo=True)
    assert read_name() == ''
    monkeypatch.setattr(safety, 'CONFIRM_HOOK', lambda *_: True)
    cli.execute_tool('preferred_name', args)
    assert read_name() == 'Nur Éva'
    assert not (tmp_path / 'AGENTS.md').exists()
    for value in ['bad\nname', '\x1b[H', 'a' * 49]:
        assert preference('set', value, explicit=True).startswith('Error:')
        assert read_name() == 'Nur Éva'
    monkeypatch.setattr(cli, '_JEBAT_HOME', tmp_path / 'other')
    assert not read_name()
    monkeypatch.setattr(cli, '_JEBAT_HOME', tmp_path)
    cli.execute_tool('preferred_name', {'action': 'clear'})
    assert not read_name()


def test_deny_edit_or_unreadable_preview_never_writes(profile, tmp_path, monkeypatch):
    from jebat_cli_new import safety
    previews = []
    monkeypatch.setattr(safety, 'CONFIRM_HOOK', lambda action, detail: previews.append(detail) or False)
    path = tmp_path / 'source.py'
    args = {'path': str(path), 'content': 'new\n'}
    path.write_text('old\n')
    assert cli.execute_tool('write_file', args).startswith('REJECTED')
    assert '-old\n+new' in previews[0]
    assert path.read_text() == 'old\n'
    path.write_bytes(b'\xff')
    assert cli.execute_tool('write_file', args).startswith('Error:')
    assert path.read_bytes() == b'\xff'


def test_agent_todos_update_only_own_tasks(profile):
    live = LiveConsole(profile, {})
    live.todo('add User task')
    live.update_tasks({'action': 'add', 'task': 'Verify changes'})
    assert 'Error' in live.update_tasks({'action': 'done', 'id': 1})
    assert '● #2' in live.update_tasks({'action': 'start', 'id': 2})
    assert '1/2' in live.update_tasks({'action': 'done', 'id': 2})
    assert 'User task' in live.task_rows[0]


def test_ranked_search_and_line_numbered_edit_cards(profile, tmp_path):
    from jebat_cli_new.repl_console import _Transcript
    from jebat_cli_new.tool_cards import ToolCard
    from jebat_cli_new.workspace import Change
    target = tmp_path / 'guide.py'
    target.write_text('def setup():\n    return "local profile"')
    (tmp_path / 'other.py').write_text('profile = 0')
    (tmp_path / 'linked.py').symlink_to(target)
    output = cli.execute_tool('find_code', {'query': 'local profile'})
    assert '1.00 guide.py:2' in output and output.index('guide.py') < output.index('other.py')
    assert 'linked.py' not in output
    log = _Transcript(None)
    change = Change(target, b'line\nremove', b'line\nadd')
    log.add_card(ToolCard('Edit: guide.py', change.diff(), 7, True, True, 'write_file'))
    rendered = [(style, text) for row, _ in log.rows(80) for style, text in row]
    assert any(style == 'class:failed' and '-   2' in line and 'remove' in line for style, line in rendered)
    assert any(style == 'class:success' and '+   2' in line and 'add' in line for style, line in rendered)


def test_vault_is_encrypted_and_wrong_passphrase_cannot_overwrite(tmp_path):
    from jebat_cli_new.local_secrets import manage
    password = 'test passphrase not a credential'
    answers = iter([password, password, 'sample-value', 'incorrect', password, password, password])
    revealed = []
    dialog = SimpleNamespace(masked_input=lambda *_: next(answers), question=lambda *a, **kw: 'yes', reveal=revealed.append)
    assert 'saved' in manage(tmp_path, 'set demo', dialog)
    data = (tmp_path / 'local-secrets.enc').read_bytes()
    assert all(value not in data for value in (b'sample-value', b'demo', password.encode()))
    assert 'unlock' in manage(tmp_path, 'set demo', dialog)
    assert 'sample-value' not in manage(tmp_path, 'show demo', dialog)
    assert revealed == ['sample-value']
    assert 'deleted' in manage(tmp_path, 'delete demo', dialog)
    assert 'demo' not in manage(tmp_path, 'list', dialog)


def test_skip_is_per_profile_and_existing_setup_is_preserved(profile, monkeypatch):
    reg = SimpleNamespace(configs={}, get_active=lambda: None)
    console = LiveConsole(profile, {})
    assert console.first_run(reg)
    assert not console.first_run(SimpleNamespace(configs={'saved': True}))
    monkeypatch.setattr('jebat_cli_new.command_palette.pick_from_list', lambda *a, **kw: None)
    console.onboard(reg)
    assert not LiveConsole(profile, {}).first_run(reg)
    answers = iter(['later', 'off', 'chat'])
    monkeypatch.setattr('jebat_cli_new.command_palette.pick_from_list', lambda *a, **kw: next(answers))
    console.onboard(reg)
    restarted = LiveConsole(profile, {})
    assert restarted.team.mode == restarted.skills.mode == 'off'


def test_matching_skills_keep_manual_selection_and_reject_symlink(profile, tmp_path):
    manager = cli.SkillManager()
    (manager.skills_dir / 'database.md').write_text('SQL plan')
    (manager.skills_dir / 'laravel.md').write_text('Laravel notes')
    (manager.skills_dir / 'ui-ux.md').symlink_to(manager.skills_dir / 'database.md')
    manager.BUDGET_CHARS = 14
    chooser = AutoSkills()
    agent = SimpleNamespace(active_skill_names=[])
    chooser.mode = 'ask'
    prompt = 'Review SQL queries and Laravel dashboard'
    assert not chooser.apply(prompt, agent, manager, lambda _: False)
    chooser.apply(prompt, agent, manager, lambda _: True)
    assert agent.active_skill_names == ['database'] and 'sql' in chooser.why(agent.active_skill_names)
    agent.active_skill_names.clear()
    chooser.removed('database')
    chooser.mode = 'on'
    chooser.apply('SQL dashboard', agent, manager, None)
    assert not agent.active_skill_names
    chooser.manual('database')
    chooser.apply('SQL dashboard', agent, manager, None)
    assert agent.active_skill_names == ['database']


def test_card_hides_secret_even_when_expanded(profile, capsys):
    manager = cli.SkillManager()
    path = manager.skills_dir / 'notes.md'
    path.write_text('---\npath: fake\n---\n# Notes\nA\nB\nAPI_KEY=private-value\nLast line')
    log = []
    skill_card(manager, 'notes', 'Selected manually', log, 120)
    output = capsys.readouterr().out
    assert 'skill://notes' in output and '2 more lines' in output
    assert str(path) in log[0]['result'] and 'Last line' in log[0]['result']
    assert 'private-value' not in str(log) and 'fake' not in str(log)


def test_todos_persist_without_reopening_completed_chat(profile):
    profile.add_task('not a todo')
    live = LiveConsole(profile, {})
    live.todo('add Check provider')
    live.todo('add Verify callback')
    assert '● #2' in live.todo('start 2')
    assert '1/2' in live.todo('done 2')
    after = LiveConsole(profile, {})
    assert 'Verify callback' in after.task_rows[0] and len(after.task_rows) == 1
    assert 'Unknown task' in live.todo('reopen 1')
    assert '0/2' in after.todo('reopen 2')
    for i in range(5):
        after.todo(f'add Check {i}')
    assert '2 more' in after.tree()[-1]


def test_independent_requests_only_and_denied_offer_never_starts_jobs(profile, monkeypatch):
    plan = 'Review routes; explain caching'
    assert swarm.independent_tasks(plan, 2) == [('reviewer', 'Review routes'), ('researcher', 'explain caching')]
    for prompt in ('Review code then explain it', 'Review api; explain api', 'Review routes; fix cache',
                   'Review auth; explain cache; inspect controllers', 'Review auth; explain cache without subagents'):
        assert not swarm.independent_tasks(prompt, 2)
    monkeypatch.setattr(swarm, '_CURRENT', None)
    agent = cli.Agent(SimpleNamespace(get_active=lambda: SimpleNamespace(model='test')))
    team = swarm.AutoSwarm()
    confirmations = []
    assert not team.offer(plan, agent, confirmations.append)
    assert len(confirmations) == 1 and '2 read-only' in confirmations[0]
    team.configure('on --budget 1 --max 5')
    assert team.mode == 'ask'
    team.configure('off --max 2 --budget 30k')
    assert not team.offer(plan, agent, None)


def test_worker_limits_without_invoking_a_model(profile, tmp_path):
    worker = Specialist(None, 'reviewer', 128)
    assert 'BLOCKED' in worker._run_tool('read_file', {'path': '../credentials'})
    assert 'BLOCKED' in worker._run_tool('terminal', {'command': 'pwd'})
    with pytest.raises(cli.ProviderError, match='budget'):
        worker._complete_with(None, 'a task', None)


def test_interactive_long_turn_and_resume_with_results(profile, monkeypatch):
    cfg = SimpleNamespace(kind='local', model='local')
    agent = cli.Agent(SimpleNamespace(get_active=lambda: cfg))
    agent.use_memory = False
    live = agent.live_console = LiveConsole(profile, {})
    prompts = []
    def respond(messages, **kwargs):
        prompts.append('\n'.join(m['content'] for m in messages))
        calls = [] if len(prompts) in (13, 16) else [
            SimpleNamespace(name='read_file', args={'path': str(len(prompts))}, id=str(len(prompts)))]
        return SimpleNamespace(model='local', text='' if calls else 'finished', tool_calls=calls,
                               tokens_used=1, latency_ms=1)
    monkeypatch.setattr(agent, '_call_llm', respond)
    monkeypatch.setattr(agent, '_run_tool', lambda name, args: 'result-' + args['path'])
    assert agent.step('long request').response.text == 'finished'
    assert 'result-12' in prompts[-1] and not agent.truncated
    live.rounds = 2
    assert '/more' in agent.step('second request').response.text
    assert agent.truncated
    assert agent.step('continue').response.text == 'finished'
    assert 'result-15' in prompts[-1] and 'second request' in prompts[-1]
    assert not live.paused_task
    live.rounds = 40
    monkeypatch.setattr(agent, '_run_tool', lambda *_: 'Error: refused')
    monkeypatch.setattr(agent, '_call_llm', lambda *_args, **_kw: SimpleNamespace(
        model='local', text='', tool_calls=[SimpleNamespace(name='read_file', args={'path': 'missing'}, id='1')],
        tokens_used=1, latency_ms=1))
    assert 'three times' in agent.step('try reading').response.text
    assert agent.iterations == 3


def test_personal_pins_and_safe_recovery_draft(profile):
    live = LiveConsole(profile, {})
    live.pin('Use concise commit subjects')
    live.pin('API_KEY=do-not-store')
    reopened = LiveConsole(profile, {})
    assert reopened.pins == ['Use concise commit subjects']
    reopened.pin('--remove 1')
    assert LiveConsole(profile, {}).pins == []
    live.failure_actions({'tool': 'terminal', 'args': {'command': 'bad'}, 'out': 'Permission denied', 'ms': 7})
    assert live.actions[1].draft and 'Do not retry' in live.retry
    assert 'Permission denied' in live.failure


def test_completion_and_memory_counts_on_failed_tool(profile):
    live = LiveConsole(profile, {})
    live.activity = activity = TurnActivity(motion=False)
    activity.recalled = 2
    activity.begin_batch([{'tool': 'terminal', 'args': {'command': 'exit 3'}}])
    activity.start()
    assert 'Working' in activity.thinking(80, 24)
    out = cli.execute_tool('terminal', {'command': 'exit 3'})
    assert tool_failed('terminal', out)
    activity.finish('terminal', out, 1, False)
    step = SimpleNamespace(response=SimpleNamespace(text='Check the command.'), tokens=12)
    assert live.complete(step, 1.2, False)
    assert '1 failed' in live.summary and live.recalled == 2
    assert live.actions[1].draft


def test_folded_tool_can_expand_without_replaying_controls_or_reexecuting():
    import io
    from jebat_cli_new.repl_console import _Transcript

    transcript = _Transcript(io.StringIO())
    activity = TurnActivity(panel=object(), transcript=transcript)
    activity.begin_batch([{'tool': 'terminal', 'args': {'command': 'list'}}])
    activity.start()
    activity.finish('terminal', 'first\n\x1b[2Jsecond\nAPI_KEY=private-value\nlast', 4, False)
    rows = list(transcript.rows(80))
    header, card = rows[0]
    assert '▾ ✗' in header[0][1] and '4 lines' in header[0][1]
    text = ''.join(text for row, _ in rows for _, text in row)
    assert 'first' in text and 'last' in text and 'private-value' not in text and '\x1b' not in text
    card.expanded = False
    assert len(list(transcript.rows(80))) == 1


def test_work_preview_preserves_code_and_tail_without_grouping_or_replay(monkeypatch):
    from jebat_cli_new.repl_console import _Transcript
    from prompt_toolkit.utils import get_cwidth

    transcript = _Transcript(None)
    activity = TurnActivity(panel=object(), transcript=transcript)
    calls = [{'tool': 'terminal', 'args': {'command': 'pytest tests'}}] * 2
    activity.begin_batch(calls)
    for call in calls:
        activity.start(call['args'])
        activity.finish('terminal', 'first line\n' + '界' * 1500 + '\n' + 'ok\n' * 10 + '12 passed', 25, True)
    rows = list(transcript.rows(54))
    lines = [''.join(chunk for _, chunk in row) for row, _ in rows]
    assert sum('╭─' in line for line in lines) == 2
    assert sum('pytest tests' in line for line in lines) == 2
    assert sum('Run tests' in line for line in lines) == 2
    assert sum('12 passed' in line and '│' in line for line in lines) == 2
    assert all(get_cwidth(line) == 54 for line in lines)
    assert len(rows) <= 24 and 'first line' not in ''.join(lines)
    card = rows[0][1]
    assert card.has_more
    card.preview = False
    full = ''.join(text for row, _ in transcript.rows(54) for _, text in row)
    assert full.count('界') == 1500 and 'first line' in full

    monkeypatch.setattr(cli, '_CARD_MODE', 'compact')
    activity.begin_batch(calls[:1])
    activity.start(calls[0]['args'])
    activity.finish('terminal', 'not shown by default', 4, True)
    assert not transcript.lines[-1].expanded


def test_research_card_shows_readable_sources_and_masks_url_credentials():
    from jebat_cli_new.repl_console import _Transcript

    transcript = _Transcript(None)
    activity = TurnActivity(panel=object(), transcript=transcript)
    args = {'query': 'git workflow'}
    activity.begin_batch([{'tool': 'search_web', 'args': args}])
    activity.start(args)
    result = {'results': [{'title': 'Git manual', 'snippet': 'Create a commit.',
                           'url': 'https://demo:private@docs.test/git?token=hidden'}]}
    activity.finish('search_web', json.dumps(result), 5, True)
    text = '\n'.join(''.join(s for _, s in row) for row, _ in transcript.rows(90))
    assert 'Research:  git workflow' in text and 'Sources' in text and 'Git manual' in text
    assert 'docs.test/git' in text and 'Create a commit.' in text
    assert 'private' not in text and 'hidden' not in text and '"snippet"' not in text


def test_git_result_does_not_claim_success_when_commit_rejected():
    from jebat_cli_new.repl_console import _Transcript

    transcript = _Transcript(None)
    activity = TurnActivity(panel=object(), transcript=transcript)
    call = {'tool': 'git_commit', 'args': {'message': 'Update settings'}}
    activity.begin_batch([call, call])
    for result in ({'success': False, 'exit_code': 1, 'stderr': 'hook rejected'},
                   {'success': True, 'commit_sha': 'abc1234', 'stdout': '1 file changed'}):
        activity.start(call['args'])
        output = json.dumps(result)
        activity.finish('git_commit', output, 30, not tool_failed('git_commit', output))
    text = '\n'.join(''.join(s for _, s in row) for row, _ in transcript.rows(90))
    assert '✗ Git commit:' in text and 'hook rejected' in text
    assert '✓ Git commit:' in text and 'abc1234' in text and '1 file changed' in text


def test_wrapped_transcript_preserves_unicode_and_anchor_on_resize():
    from jebat_cli_new.repl_console import _Transcript
    transcript = _Transcript(None)
    transcript.lines.extend(['abc界d', 'second'])
    assert [''.join(t for _, t in row) for row, _ in transcript.rows(4)] == ['abc', '界d', 'seco', 'nd']
    assert len(list(transcript.rows(10))) == 2


def test_resume_suggestion_and_safe_release_buttons(profile):
    cli.SESSIONS_DIR.mkdir()
    (cli.SESSIONS_DIR / 'session_123.json').write_text(json.dumps([{'role':'user','content':'Hello'}]))
    live = LiveConsole(profile, {})
    assert live.suggestions(True, True)[0].text == '/resume session_123'
    assert [a.text for a in release_actions(['Try /menu and /studio, not /commit or /stop'])] == ['/menu', '/studio']
    assert clean_reply('[B]\nHi') == 'Hi'
    assert clean_reply('```\n[B]\n```') == '```\n[B]\n```'
