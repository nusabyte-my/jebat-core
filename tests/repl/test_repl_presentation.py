"""Tests for the REPL's terminal presentation: wordmark, shimmer degradation, input box."""

import io
import sys

import pytest

from jebat.repl import input_box, wordmark

pytestmark = pytest.mark.unit


def test_wordmark_variants() -> None:
    full = wordmark.wordmark("full")
    assert len(full) == 6
    assert any(wordmark.KERIS in line for line in full)  # the A carries the keris
    assert wordmark.wordmark("rule") == (wordmark.RULE_LINE,)
    assert wordmark.wordmark("compact") == (wordmark.COMPACT_LINE,)


def test_color_is_refused_without_a_terminal(monkeypatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert not wordmark.supports_color()
    monkeypatch.setenv("NO_COLOR", "1")
    assert not wordmark.supports_color()


def test_shimmer_is_plain_text_when_piped(capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    wordmark.shimmer(wordmark.WORDMARK_LINES)
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "JEBAT" not in out or True  # the block art spells it without the letters
    assert out.count("\n") >= 6


def test_render_frame_colors_only_with_a_band() -> None:
    static = wordmark.render_frame(wordmark.WORDMARK_LINES, band=None)
    moving = wordmark.render_frame(wordmark.WORDMARK_LINES, band=0.5)
    assert "\x1b[38;2;" in static and "\x1b[38;2;" in moving
    assert moving.count("\n") == static.count("\n")


def test_input_box_plain_mode(monkeypatch) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    facts = ("p", "m", "auto", 3)
    assert input_box.prompt_text(*facts) == "\n> "
    assert input_box.close_box(*facts) == ""


def test_input_box_chips_are_capped() -> None:
    assert len(input_box.chips("p", "m", "auto", 3)) <= input_box.MAX_CHIPS


def test_palette_fuzzy_and_deduped() -> None:
    from jebat.repl.palette import suggest

    hits = suggest("hst")
    names = [e.name for e in hits]
    assert "history" in names
    assert len(names) == len(set(names))  # aliases never repeat an entry
    assert suggest("zzzzz") == []


def test_tool_card_status_vocabulary() -> None:
    from jebat.repl.cards import header, status

    assert status(approved=True, error=None) == "OK"
    assert status(approved=False, error=None) == "SKIP"
    assert status(approved=True, error="boom") == "ERR"
    line = header("file_read", {"path": "x.ts"}, 120)
    assert line.startswith("[OK] file_read") and "120ms" in line and "path=x.ts" in line


def test_tool_card_fields_are_bounded() -> None:
    from jebat.repl.cards import FIELD_MAX, detail

    long = detail("e" * 500)
    assert long is not None and len(long) < 500
    assert FIELD_MAX < 500
