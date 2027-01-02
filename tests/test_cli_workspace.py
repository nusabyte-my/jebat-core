import io
from types import SimpleNamespace as NS

import pytest

from jebat_cli_new import jebat as cli
from jebat_cli_new.auto_skills import AutoSkills
from jebat_cli_new.chat_render import linked_row, render_answer
from jebat_cli_new.inspectors import Inspector, preview_file
from jebat_cli_new.repl_console import _Transcript, _cmd_menu
from jebat_cli_new.theme import SessionPanel
from jebat_cli_new.tool_cards import ToolCard
from jebat_cli_new.workspace import Recovery, Workspace


def test_keyboard_menu_arrows_skip_headings_and_never_submit_a_template(tmp_path):
    panel = SessionPanel('local', [], [])
    live = NS(workspace=Workspace(tmp_path), reader=NS(busy={'panel': panel}))
    _cmd_menu(NS(status_state={'live': live}))
    picker = Inspector(live, panel, [], False)
    picker.open(live.open_view)
    picker.move(1)
    assert picker.select().value == '/studio spec '
    picker.move(-1)
    assert picker.select().value == '/studio build '
    picker.move(-1, True)
    assert picker.select().value == '/help'
    picker.move(1, True)
    picker.filter('rollback')
    item = picker.select()
    assert (item.action, item.value) == ('draft', '/rollback')
    picker.filter('no-matching-command')
    assert picker.select() is None


def test_review_restores_only_this_sessions_changes_and_keeps_backup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ws = Workspace(tmp_path / 'profile')
    path = tmp_path / 'test.txt'
    path.write_text('unsaved local change')
    args = {'path': path.name}
    for text in ('edit 1', 'edit 2'):
        snapshot = ws.snapshot('write_file', args)
        path.write_text(text)
        ws.observe('write_file', args, '', True, snapshot)
    assert '-unsaved local change' in ws.changes[path].diff()
    path.write_text('later user edit')
    with pytest.raises(ValueError, match='outside'):
        ws.review(path, reject=True)
    assert path.read_text() == 'later user edit'
    path.write_text('edit 2')
    ws.review(path, reject=True)
    assert path.read_text() == 'unsaved local change'
    assert next((ws.home / 'rejected').iterdir()).read_text() == 'edit 2'
    snapshot = ws.snapshot('write_file', args)
    path.write_text('accepted')
    ws.observe('write_file', args, '', True, snapshot)
    ws.review(path)
    with pytest.raises(ValueError, match='already accepted'):
        ws.review(path, reject=True)
    assert path.read_text() == 'accepted'


def test_undo_tracks_individual_writes_and_rechecks_after_confirmation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ws = Workspace(tmp_path / 'profile')
    path = tmp_path / 'draft'
    args = {'path': str(path)}
    for text in ('one', 'two'):
        snapshot = ws.snapshot('write_file', args)
        path.write_text(text)
        ws.observe('write_file', args, '', True, snapshot)
    ws.undo_edit(lambda _: False)
    assert path.read_text() == 'two'
    ws.undo_edit(lambda _: True)
    assert path.read_text() == 'one' and ws.changes[path].after == b'one'
    with pytest.raises(ValueError, match='outside'):
        ws.undo_edit(lambda _: path.write_text('manual'))
    assert path.read_text() == 'manual'
    path.write_text('one')
    ws.undo_edit(lambda _: True)
    assert not path.exists() and not ws.changes


def test_focus_retains_failures_and_restores_successful_calls():
    transcript = _Transcript(io.StringIO())
    for label, ok in [('first', True), ('second', False), ('third', True)]:
        transcript.add_card(ToolCard(label, 'result', 3, ok, name='terminal'))
    assert [card.label for _, card in transcript.rows(80, focus=True)] == ['second']
    assert '3 commands' in next(transcript.rows(80))[0][0][1]


def test_recovery_never_replays_commands_or_stores_secrets(tmp_path):
    agent = NS(messages=[cli.AgentMessage('user', 'API_KEY=private-value')])
    journal = Recovery(tmp_path, False)
    journal.save(agent, [], 'pending')
    assert not journal.path.exists()
    journal = Recovery(tmp_path, True)
    journal.save(agent, [('Prompt', 'review')], '!exit 1')
    assert journal.path.stat().st_mode & 0o077 == 0
    assert 'private-value' not in journal.path.read_text()
    agent.messages.clear()
    events, draft = journal.restore(agent)
    assert draft == '!exit 1' and events == [['Prompt', 'review']]
    assert len(agent.messages) == 1
    journal.close()
    assert journal.path.exists()
    journal.save(agent, events)
    journal.close()
    assert not journal.path.exists()


def test_stack_changes_release_only_automatic_skills(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'artisan').touch()
    skills = AutoSkills()
    monkeypatch.setattr(skills, '_trusted', lambda *_: True)
    manager = NS(list_skills=lambda: [('laravel', 'installed')], context_skills=lambda names: [(n, '') for n in names])
    agent = NS(active_skill_names=['manual'])
    skills.apply('Fix login', agent, manager, None)
    assert 'artisan' in skills.reasons['laravel']
    skills.apply('continue', agent, manager, None)
    assert 'laravel' in agent.active_skill_names
    skills.apply('Calculate the total', agent, manager, None)
    assert agent.active_skill_names == ['manual']


def test_compaction_retains_decisions_and_tasks_beyond_recent_turns(tmp_path):
    ws = Workspace(tmp_path)
    ws.record('Decision', 'Keep SQLite')
    agent = NS(live_console=NS(workspace=ws, task_rows=['Verify migration']), chat=lambda _: 'Earlier work')
    turns = [cli.AgentMessage('user', f'prompt {n}') for n in range(14)]
    agent.messages = cli._compact_messages(agent, turns, keep_recent=9, reload_rules=False)
    history = list(cli.Agent._prompt_history(agent))
    assert 'Keep SQLite' in history[0]['content'] and 'Verify migration' in history[0]['content']
    assert history[-1]['content'] == 'prompt 13'
    panel = SessionPanel('version', [], [], context_tokens=700, context_limit=1000)
    assert '/compact' in panel.context_rows(32)[0]


def test_group_disclosure_and_file_reference_preview(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    log = _Transcript(io.StringIO())
    for n in range(12):
        log.add_card(ToolCard(str(n), 'file contents', 3, True, name='read_file'))
    [(header, group)] = log.rows(80)
    assert 'Read 12 files' in header[0][1]
    group.expanded = True
    rows = list(log.rows(80))
    assert rows[1][1].label == '0' and rows[-1][1].label == '11'
    path = tmp_path / 'code.py'
    path.write_text('x = 1\ny = 2')
    log.lines.extend(render_answer('See `code.py:2`\n\n```py\nx = 1\n```\n\n|key|value|\n|---|---|\n|count|2|', 80))
    rendered = [chunk for row, _ in log.rows(80) for chunk in linked_row(row, lambda ref: ref, {})]
    assert any(part[-1] == 'code.py:2' and len(part) == 3 for part in rendered)
    plain = ''.join(part[1] for part in rendered)
    assert 'count' in plain and '```' not in plain
    assert 'y = 2' in preview_file(tmp_path, 'code.py:2')
    with pytest.raises(ValueError):
        preview_file(tmp_path, '../outside')
