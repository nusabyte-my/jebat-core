"""Behavioral coverage for the canonical console command palette."""

import builtins
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from jebat_cli_new.command_palette import (
    _chat_words,
    _word_ending,
    choose_command,
    filter_commands,
    fuzzy_match,
    interactive_palette,
    pick_from_list,
)


def test_inline_word_completion_respects_chat_history_and_token_boundaries():
    words = _chat_words(["compare skylines", "Review skyboxes.", "!echo secretvalue"], [])
    assert _word_ending("add click tab to finish the word , sin", words) == "ce"
    assert _word_ending("review sky", words) == "boxes"
    assert _word_ending("Please EXPL", words) == "AIN"
    for text in ("since", "sky ", "si", "/agent sky", "!echo sky", "open @sky", "./sky", "secretv"):
        assert not _word_ending(text, words)


@pytest.mark.unit
def test_interactive_toolbars_render_literal_labels_and_usage(monkeypatch) -> None:
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    monkeypatch.setenv("TERM", "xterm-256color")
    output = []

    class CaptureOutput(DummyOutput):
        def write(self, data):
            output.append(data)

    with create_pipe_input() as keys, create_app_session(input=keys, output=CaptureOutput()):
        keys.send_text("\x1b[B\r")
        items = [("a", "A & B <local>"), ("b", "Other")]
        assert pick_from_list(items, "Select a provider", interactive=True) == "b"
        assert "❯ A & B <local>" in "".join(output)

        keys.send_text("mode auto\r")
        assert interactive_palette([("/mode", "Read & write")]) == "/mode auto"
        assert "❯ /mode <mode> — Read & write" in "".join(output)


@pytest.mark.unit
def test_palette_filters_and_completes_argument_commands() -> None:
    entries = [("/model", "Switch model"), ("/tool", "Call a shared tool")]
    assert fuzzy_match("/mdl", "/model")
    selected = filter_commands(entries, "/tool")
    assert [item.name for item in selected] == ["/tool"]
    assert selected[0].needs_argument


@pytest.mark.unit
def test_noninteractive_palette_returns_selected_command() -> None:
    selected = choose_command(
        [("/help", "Help"), ("/version", "Version")],
        interactive=False,
        input_fn=lambda _prompt: "2",
    )
    assert selected == ("/version", "")


@pytest.mark.unit
def test_repl_executes_palette_selection_through_normal_handler(monkeypatch) -> None:
    """Regression: picker selections used to fall through without executing."""
    from jebat_cli_new import jebat

    registry = SimpleNamespace(get_active=lambda: None)
    taskdb = SimpleNamespace()
    agent = SimpleNamespace(messages=[], mode="auto")
    inputs = iter(["/", "/exit"])

    monkeypatch.setattr(jebat, "_auto_mimpi_check", lambda _taskdb: None)
    monkeypatch.setattr(jebat, "_interactive_command_picker", lambda: ("/version", ""))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(inputs))
    # The console is its own module now; patch where its names are bound.
    from jebat_cli_new import repl_console

    with patch.object(repl_console, "cprint") as output:
        jebat.repl(registry, taskdb, SimpleNamespace(), agent=agent, persist_session=False)

    assert any("JEBAT v" in str(call.args[0]) for call in output.call_args_list)
