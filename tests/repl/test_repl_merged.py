"""Tests for the merged REPL (jebat.repl): dispatch, commands, session, tool guard."""

import os
import tempfile

import pytest

from jebat.repl import ReplLoop
from jebat.repl.tool_handler import handle_tool_call, parse_kv

pytestmark = pytest.mark.unit


def make_repl(handler=None) -> ReplLoop:
    td = tempfile.mkdtemp()
    repl = ReplLoop(db_path=os.path.join(td, "sessions.db"))
    repl.set_handler(handler or (lambda m: f"echo: {m}"))
    return repl


def dispatch(repl: ReplLoop, line: str):
    import asyncio

    return asyncio.run(repl.dispatch(line))


def test_message_is_persisted_and_answered() -> None:
    repl = make_repl()
    dispatch(repl, "hello")
    history = repl.session.load_history()
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[1]["content"] == "echo: hello"


def test_ephemeral_saves_nothing() -> None:
    repl = make_repl()
    repl.ephemeral = True
    dispatch(repl, "hello")
    assert repl.session.message_count() == 0


def test_unknown_command_does_not_crash() -> None:
    repl = make_repl()
    dispatch(repl, "/bogus")


def test_quit_stops_the_loop() -> None:
    repl = make_repl()
    dispatch(repl, "/quit")
    assert repl.running is False


def test_model_and_safety_commands() -> None:
    repl = make_repl()
    dispatch(repl, "/model anthropic/claude-x")
    assert repl.provider == "anthropic" and repl.model == "claude-x"
    dispatch(repl, "/safety dangerous")
    assert repl.safety_mode == "dangerous"
    dispatch(repl, "/safety nonsense")
    assert repl.safety_mode == "dangerous"


def test_reset_clears_history() -> None:
    repl = make_repl()
    dispatch(repl, "hello")
    dispatch(repl, "/reset")
    assert repl.session.message_count() == 0


def test_tool_guard_reports_unknown_tool() -> None:
    assert handle_tool_call("definitely.not.a.tool", {}).startswith("Unknown tool")


def test_tool_guard_catches_tool_errors(monkeypatch) -> None:
    import jebat.repl.tool_handler as th

    def boom(**kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(th, "get_tool", lambda name: {"handler": boom})
    assert "kaboom" in handle_tool_call("x", {})


def test_parse_kv() -> None:
    assert parse_kv("a=1 b=two bare") == {"a": "1", "b": "two", "bare": ""}


def test_session_picker_non_interactive_starts_new() -> None:
    from jebat.repl.picker import choose

    # Not a TTY under pytest: the picker never blocks, it starts a new session.
    assert choose([{"id": "x", "title": "t", "msg_count": 1}]) == ""
    assert choose([]) == ""


def test_session_picker_rows() -> None:
    from jebat.repl.picker import rows

    lines = rows([{"id": "a", "title": "one", "msg_count": 2, "updated_at": 0}])
    assert any("one" in line for line in lines)
    assert any(line.strip().startswith("n") for line in lines)  # the new-session option


def test_bare_start_resumes_via_picker(monkeypatch) -> None:
    import jebat.repl.repl_loop as rl

    repl = make_repl()
    first = repl.session_id
    monkeypatch.setattr(rl, "choose", lambda sessions: first)  # the picker picks the existing one
    repl2 = rl.ReplLoop(db_path=repl.session._sm.db_path)
    assert repl2.session_id == first


def test_stream_tokens_are_written_in_order(capsys) -> None:
    import asyncio

    repl = make_repl()
    for token in ("Hello", ", ", "world"):
        asyncio.run(repl._stream_token(token))
    assert capsys.readouterr().out == "Hello, world"


def test_agents_command_lists_without_creating() -> None:
    repl = make_repl()
    repl.say = lambda text, style="": None  # silence
    from jebat.repl.ui import COMMANDS

    entry = COMMANDS.get("agents")
    assert entry is not None
    entry.handler(repl, "")  # no goal: only explains, never spawns


def test_agents_command_confirm_refusal() -> None:
    repl = make_repl()
    said: list[str] = []
    repl.say = lambda text, style="": said.append(text)
    repl._confirm = lambda prompt: False
    from jebat.repl.ui import COMMANDS

    COMMANDS["agents"].handler(repl, "summarize the repo")
    assert any("cancelled" in line for line in said)
