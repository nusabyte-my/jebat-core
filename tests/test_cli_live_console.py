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
    [(header, card)] = transcript.rows(80)
    assert '▸ ✗' in header[0][1] and '4 lines' in header[0][1]
    card.expanded = True
    rows = list(transcript.rows(80))
    text = ''.join(text for row, _ in rows for _, text in row)
    assert 'first' in text and 'last' in text and 'private-value' not in text and '\x1b' not in text
    card.expanded = False
    assert len(list(transcript.rows(80))) == 1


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
