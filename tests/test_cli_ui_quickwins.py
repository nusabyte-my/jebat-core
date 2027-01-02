"""UI quick wins: semantic themes, status line, approvals, tool log, autocomplete.

Each piece is tested where it can be: rendering functions directly, and
the interactive prompts through their non-interactive seams.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import status_line, theme  # noqa: E402


# ── semantic themes ─────────────────────────────────────────────────────
def test_theme_roles_resolve_for_every_theme():
    original = theme.active_theme()
    try:
        for name in theme.theme_names():
            assert theme.set_theme(name)
            for role in theme.ROLES:
                # every role resolves to a string (possibly empty when colour is off)
                assert isinstance(getattr(theme.theme, role), str), f"{name}.{role}"
    finally:
        theme.set_theme(original)


def test_unknown_theme_is_refused():
    original = theme.active_theme()
    try:
        assert theme.set_theme("no-such-theme") is False
        assert theme.active_theme() == original
    finally:
        theme.set_theme(original)


def test_unknown_role_raises():
    try:
        theme.theme.not_a_role
        raise AssertionError("unknown roles must raise AttributeError")
    except AttributeError:
        pass


# ── status line ────────────────────────────────────────────────────────
def test_status_line_segments():
    line = status_line.render({"model": "gpt-x", "mode": "code", "tokens": 500,
                               "ctx_max": 1000, "cost_usd": 0.5})
    assert "gpt-x" in line and "code" in line
    assert "ctx 50%" in line
    assert "$0.5000" in line


def test_status_line_unknown_window_shows_tokens_not_percent():
    line = status_line.render({"tokens": 1234, "ctx_max": 0})
    assert "1,234 tok" in line and "%" not in line


def test_status_line_segments_are_configurable():
    line = status_line.render({"model": "m", "mode": "plan", "cost_usd": 1},
                              segments=["model"])
    assert "m" in line and "plan" not in line and "$" not in line


def test_status_line_never_raises_on_bad_state():
    line = status_line.render({"tokens": "not-a-number"})
    assert isinstance(line, str)


# ── approvals ─────────────────────────────────────────────────────────
def test_command_approval_is_remembered(monkeypatch):
    from jebat_cli_new import tools

    tools._ALLOWED_COMMANDS.clear()
    answers = iter(["c"])
    monkeypatch.setattr("builtins.input", lambda _p="": next(answers))
    from jebat_cli_new import safety

    monkeypatch.setattr(safety, "CONFIRM_HOOK", None)
    verdict = tools.prompt_tool_approval("terminal", "preview", command="git status")
    assert verdict == "always_command"
    assert tools.command_allowed("git status")
    assert not tools.command_allowed("git push")
    tools._ALLOWED_COMMANDS.clear()


def test_command_option_only_offered_with_a_command(monkeypatch):
    from jebat_cli_new import tools, safety

    monkeypatch.setattr(safety, "CONFIRM_HOOK", None)
    seen = {}

    def fake_input(prompt):
        seen["prompt"] = prompt
        return "n"

    monkeypatch.setattr("builtins.input", fake_input)
    tools.prompt_tool_approval("write_file", "preview")
    assert "c = always this command" not in seen["prompt"]


# ── tool log ──────────────────────────────────────────────────────────
def test_live_tool_activity_tracks_failures_and_folds_output(capsys):
    from jebat_cli_new.tool_cards import TurnActivity, tool_failed

    activity = TurnActivity()
    activity.begin_batch([{"tool": "read_file", "args": {"path": "a.py"}},
                          {"tool": "terminal", "args": {"command": "test"}}])
    activity.start()
    activity.finish("read_file", "file body", 3, True)
    activity.start()
    result = "out\n" * 20 + "API_KEY=private-value\n[exit 2]"
    assert tool_failed("terminal", result)
    assert not tool_failed("terminal", "Error count: 0\n[exit 0]")
    activity.finish("terminal", result, 40, False)
    out = capsys.readouterr().out
    assert "0/2" in out and "a.py" in out and "earlier lines" in out and "exit 2" in out
    assert "file body" not in out and "private-value" not in out
    progress = activity.thinking(90, 36)
    assert "2/2" in progress and "✗" in progress and "✓" in progress
    activity.expanded = True
    assert "exit 2" in activity.thinking(90, 36)


def test_tool_log_reopens_folded_output(capsys):
    from jebat_cli_new import jebat as J
    from jebat_cli_new import repl_console

    J._TOOL_LOG.clear()
    J._TOOL_LOG.append({"name": "read_file", "args": {}, "result": "line one\nline two", "ms": 3})
    st = repl_console.ReplState(agent=object(), registry=object(), taskdb=object(),
                                skills=object(), arg="log")
    repl_console._cmd_tool(st)
    out = capsys.readouterr().out
    assert "read_file" in out and "line one" in out and "line two" in out
    J._TOOL_LOG.clear()


# ── tool cards ───────────────────────────────────────────────────────
def test_tool_card_collapsed_and_expanded():
    from jebat_cli_new.tool_cards import render_cards

    entries = [{"name": "read_file", "ms": 12, "result": "alpha\nbeta"},
               {"name": "terminal", "ms": 3, "result": "ok"}]
    collapsed = render_cards(entries, selected=1, expanded=set())
    assert len(collapsed) == 2  # one header row per card
    assert "read_file" in collapsed[0] and "▸" in collapsed[0]
    assert "❯" in collapsed[1]  # the selected card

    expanded = render_cards(entries, selected=0, expanded={0})
    assert "alpha" in "\n".join(expanded) and "beta" in "\n".join(expanded)
    assert any("▾" in row for row in expanded)


def test_tool_card_truncates_long_output():
    from jebat_cli_new.tool_cards import render_cards

    entries = [{"name": "x", "ms": 1, "result": "\n".join(f"line {i}" for i in range(50))}]
    rows = render_cards(entries, selected=0, expanded={0}, max_lines=5)
    body = "\n".join(rows)
    assert "line 4" in body and "line 5" not in body
    assert "more lines" in body


def test_tool_card_html_escaping():
    from jebat_cli_new.tool_cards import _escape

    assert _escape("<script>&") == "&lt;script&gt;&amp;"


# ── key hints ────────────────────────────────────────────────────────
def test_hint_is_honest_about_ctrl_c():
    from jebat_cli_new import status_line

    text = status_line.hint_text()
    # Ctrl+C exits at the prompt; it cancels a run, so the label must say so.
    assert "Ctrl+C cancel run" in text
    assert "Ctrl+D exit" in text


def test_hint_fits_a_narrow_width_by_dropping_from_the_right():
    from jebat_cli_new import status_line

    wide = status_line.fit_hint(200)
    narrow = status_line.fit_hint(60)
    assert len(narrow) <= len(wide)
    assert len(narrow) <= 60 - 3
    assert narrow.startswith("/ commands"), "the most useful hints survive"
    assert "Ctrl+D" not in narrow, "the least useful hint gives way first"


def test_status_text_survives_narrowing():
    from jebat_cli_new import status_line

    status = "model │ code"
    fitted = status_line.fit_hint(70, status)
    assert len(status) + len(fitted) + 3 <= 70
    assert status_line.fit_hint(len(status), status) == ""


def test_rendered_hint_has_key_chips():
    from jebat_cli_new import status_line

    plain = status_line.render_hint(use_color=False)
    assert "Tab complete" in plain and "\033[" not in plain


# ── tool arg summaries ──────────────────────────────────────────────
def test_write_file_summary_is_not_the_file_body():
    from jebat_cli_new import jebat as J

    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    content = "#!/usr/bin/env python3\n" + "print('x')\n" * 100
    summary = agent._summarize_tool_args(
        "write_file", {"path": "game.py", "content": content})
    assert summary.startswith("game.py")
    assert "print" not in summary, "the file body must not leak into the card"
    assert "101 lines" in summary


def test_generic_summary_shortens_each_value():
    from jebat_cli_new import jebat as J

    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    summary = agent._summarize_tool_args(
        "some_tool", {"path": "a.py", "blob": "z" * 5000})
    assert "a.py" in summary
    assert len(summary) <= 60
    assert "zzzz" in summary and "z" * 5000 not in summary
    assert "5000 B" in summary


def test_terminal_summary_is_the_command():
    from jebat_cli_new import jebat as J

    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    assert agent._summarize_tool_args("terminal", {"command": "pytest -q"}) == "pytest -q"


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    sys.exit(1 if failures else 0)
