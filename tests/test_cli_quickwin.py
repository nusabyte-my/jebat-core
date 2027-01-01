"""Quick-win batch: status row tool segment, /context, /remember, swarm board,
budget parsing, percent compaction, aliases, quickstart."""

from __future__ import annotations

import pytest

import jebat_cli_new.jebat  # binds repl_console's helpers (cprint, C, ...)
from jebat_cli_new import status_line, swarm
from jebat_cli_new.repl_console import ReplState, _cmd_remember, _context_breakdown
from jebat_cli_new.repl_console import _cmd_swarm, _cmd_stop


class _Registry:
    def get_active(self):
        return None


class _Agent:
    system_prompt = "you are jebat"
    active_skill_names = []
    messages = []

    def _estimate_context_tokens(self, messages):
        return 10


def _state(tmp_path, monkeypatch, arg="", cmd="/remember"):
    monkeypatch.chdir(tmp_path)
    return ReplState(agent=_Agent(), registry=_Registry(), taskdb=None, skills=None,
                     arg=arg, cmd=cmd)


def test_status_row_shows_active_tool_with_progress():
    line = status_line.render({"model": "m1", "tool": "terminal", "tool_done": 3, "tool_total": 10})
    assert "terminal [███" in line and "3/10" in line
    assert "terminal" not in status_line.render({"model": "m1"})


def test_update_merges_and_drops_none():
    state = {}
    status_line.update(state, model="m1", tool="bash")
    status_line.update(state, tool=None)
    assert state == {"model": "m1"}


def test_remember_appends_to_memory_md(tmp_path, monkeypatch):
    st = _state(tmp_path, monkeypatch, "project the API lives in /srv/rog")
    _cmd_remember(st)
    text = (tmp_path / "MEMORY.md").read_text()
    assert "## Project" in text and "the API lives in /srv/rog" in text
    # second call keeps the same section (no duplicate header)
    _cmd_remember(_state(tmp_path, monkeypatch, "reference https://example.com"))
    assert (tmp_path / "MEMORY.md").read_text().count("## Project") == 1


def test_remember_requires_text(tmp_path, monkeypatch, capsys):
    _cmd_remember(_state(tmp_path, monkeypatch, ""))
    assert not (tmp_path / "MEMORY.md").exists()
    assert "Usage" in capsys.readouterr().out


def test_context_breakdown_lists_parts(tmp_path, monkeypatch):
    (tmp_path / "AGENTS.md").write_text("# rules\n" + "x" * 400)
    st = _state(tmp_path, monkeypatch)
    text = _context_breakdown(st)
    assert "AGENTS.md" in text and "history" in text and "tokens" in text


def test_swarm_board_and_budget_parse(monkeypatch):
    assert swarm.parse_budget("50k") == 50000
    assert swarm.parse_budget("1.5m") == 1500000
    assert swarm.parse_budget("") == 0
    run = swarm.SwarmRun(budget_tokens=1000, label="t")
    run.launch(["one"], task_builder=lambda p: "printf 'data data data'")
    import time
    time.sleep(0.3)
    board = run.board()
    assert "t1" in board and "TOTAL" in board
    assert run.status()["budget_exceeded"] is False
    run.budget_tokens = 1
    assert run.status()["budget_exceeded"] is True
    assert "budget exceeded" in run.board()


def test_swarm_stop_and_repl_swarm_status(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    st = _state(tmp_path, monkeypatch, "status", cmd="/swarm")
    _cmd_swarm(st)
    assert "No swarm run" in capsys.readouterr().out

    run = swarm.SwarmRun(budget_tokens=0, label="x")
    run.launch(["a", "b"], task_builder=lambda p: "sleep 5")
    swarm.set_current(run)
    try:
        _cmd_swarm(_state(tmp_path, monkeypatch, "status", cmd="/swarm"))
        out = capsys.readouterr().out
        assert "Swarm Board" in out and "t1" in out
        _cmd_swarm(_state(tmp_path, monkeypatch, "stop", cmd="/swarm"))
        assert "Stopped" in capsys.readouterr().out
        assert run.stopped is True
    finally:
        swarm.set_current(None)
    # /stop with no run is a clear message
    _cmd_stop(_state(tmp_path, monkeypatch, "", cmd="/stop"))
    assert "No swarm run" in capsys.readouterr().out


def test_percent_compaction_threshold_uses_model_window(monkeypatch):
    import jebat_cli_new.jebat as jj

    calls = {}

    def fake_window(agent):
        return 100000

    monkeypatch.setattr(jj, "_model_window_tokens", fake_window)
    def fake_compact(agent, msgs, keep_recent=0):
        calls["keep"] = keep_recent
        return msgs[:1]

    monkeypatch.setattr(jj, "_compact_messages", fake_compact)
    msgs = [type("M", (), {"role": "user", "content": "x" * 400})() for _ in range(10)]
    agent = type("A", (), {"messages": msgs, "_estimate_context_tokens": lambda self, m: 85000})()
    assert jj._maybe_auto_compact(agent) is True  # 85% > 80% triggers compaction
    assert calls["keep"] >= jj.AUTO_COMPACT_KEEP


def test_jobs_pty_write_stdin():
    """A pty job streams output and accepts stdin (interactive programs)."""
    import time

    from jebat_cli_new import jobs

    job_id = jobs.start(
        "python3 -c \"import sys; print('ready', flush=True); line = sys.stdin.readline(); print('got:', line.strip(), flush=True)\"",
        pty=True,
    )
    deadline = time.time() + 8
    out = ""
    while time.time() < deadline:
        out = jobs.output(job_id)
        if "ready" in out:
            break
        time.sleep(0.1)
    assert "ready" in out
    assert "wrote" in jobs.write_stdin(job_id, "hello pty\n")
    deadline = time.time() + 8
    while time.time() < deadline:
        out = jobs.output(job_id)
        if "got: hello pty" in out:
            break
        time.sleep(0.1)
    assert "got: hello pty" in out
    jobs.stop(job_id)


def test_auto_orchestrator_parallel_returns_swarm_run(monkeypatch):
    import jebat_cli_new.jebat as jj
    from jebat_cli_new import swarm

    monkeypatch.setattr(jj, "_analyze_codebase", lambda root: {"languages": {"py": 1}, "frameworks": []})
    monkeypatch.setattr(jj, "_split_task_into_subtasks", lambda t: ["build the parser", "write the tests"])
    monkeypatch.setattr(swarm.SwarmRun, "launch", lambda self, prompts, **kw: self.tasks.extend(
        [swarm.SwarmTask("t1", prompts[0], job_id="<none>"), swarm.SwarmTask("t2", prompts[1], job_id="<none>")]))
    orch = jj.AutoOrchestrator(lambda: None)
    run = orch.run("build the parser and write the tests", parallel=True, budget=1000)
    assert isinstance(run, swarm.SwarmRun)
    assert run.budget_tokens == 1000
    assert swarm.current() is run
    swarm.set_current(None)
