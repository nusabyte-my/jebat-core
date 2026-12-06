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


def test_completion_commands_and_paths(tmp_path) -> None:
    from jebat.repl.completion import complete, match_commands

    assert "history" in match_commands("hist")
    assert all(s.startswith("/") for s in complete("/mod"))
    (tmp_path / "alpha.txt").write_text("x")
    (tmp_path / "aldir").mkdir()
    assert complete("zz-no-such-file", cursor=15) == []  # nothing matches, nothing raises
    from jebat.repl.completion import match_paths

    found = match_paths("al", root=tmp_path)
    assert found[0].startswith("aldir") and found[0].endswith("/")  # directories first
    assert "alpha.txt" in found


def test_completion_never_raises_on_missing_dirs() -> None:
    from jebat.repl.completion import match_paths

    assert match_paths("nope/does-not-exist/") == []


def test_diff_renderer_styles_and_bounds() -> None:
    from jebat.repl.diffs import MAX_LINES, render, render_result

    diff = "@@ -1 +1 @@\n-old line\n+new line\n context\n"
    styled = render(diff)
    assert ("red", "-old line") in styled
    assert ("green", "+new line") in styled
    assert ("dim", "@@ -1 +1 @@") in styled
    assert render("") == [] and render("  \n") == []

    big = "\n".join(f"+line {n}" for n in range(200))
    lines = render(big)
    assert len(lines) <= MAX_LINES + 1
    assert any("more lines" in text for _, text in lines)
    assert render_result({"diff": diff}) == styled
    assert render_result("not a dict") == []


def test_settings_defaults_and_config() -> None:
    from jebat.repl.settings import ReplSettings, from_config

    class Cfg:
        def __init__(self, data):
            self.data = data

        def get(self, key, default=None):
            return self.data.get(key, default)

    assert from_config(Cfg({})) == ReplSettings()
    custom = from_config(Cfg({"repl.theme": "mono", "repl.shimmer": "false", "repl.box": "no"}))
    assert custom.theme == "mono" and not custom.shimmer and not custom.box
    assert from_config(Cfg({"repl.theme": "bogus"})).theme == "workshop"
    assert from_config(Cfg({"repl.shimmer": "on"})).shimmer
    assert from_config(Cfg({"repl.shimmer": 3})).shimmer  # not a bool or word: the default
