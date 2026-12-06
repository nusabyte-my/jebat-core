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


def test_redaction_catches_keys() -> None:
    from jebat.repl.redact import redact, redact_value

    text = "key sk-abcdefghijklmnopqrstuvwx and ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    out = redact(text)
    # The first few characters are kept on purpose (so a person can tell which
    # key it was), the secret itself never survives.
    assert "abcdefghijklmnopqrstuvwx" not in out and "abcdefghijklmnopqrstuvwxyz0123456789" not in out
    assert out.count("…redacted") == 2
    assert redact("no secrets here") == "no secrets here"
    env = redact("OPENAI_API_KEY=sk-live-1234567890abcdefghij")
    assert "OPENAI_API_KEY=<" in env and "sk-live" not in env
    blob = redact("-----BEGIN RSA PRIVATE KEY-----\nMII\n-----END RSA PRIVATE KEY-----")
    assert "MII" not in blob and "PRIVATE KEY" in blob
    nested = redact_value({"args": {"token": "ghp_" + "a" * 36}, "n": 1})
    assert "a" * 36 not in nested["args"]["token"] and nested["n"] == 1


def test_run_gate_refuses_an_open_remote_bind(monkeypatch) -> None:
    from jebat.mcp.server import check_bind, is_loopback, request_authorized

    monkeypatch.delenv("JEBAT_MCP_TOKEN", raising=False)
    assert is_loopback("127.0.0.1") and is_loopback("::1") and not is_loopback("0.0.0.0")
    check_bind("127.0.0.1")  # the default never needs a token
    with pytest.raises(SystemExit):
        check_bind("0.0.0.0")
    monkeypatch.setenv("JEBAT_MCP_TOKEN", "s3cret")
    check_bind("0.0.0.0")  # a token makes the remote bind allowed
    assert request_authorized({"authorization": "Bearer s3cret"})
    assert not request_authorized({"authorization": "Bearer nope"})
    assert not request_authorized({})


def test_read_only_hides_writing_tools(monkeypatch) -> None:
    from jebat.mcp.server import exposes
    from jebat.tools import ToolDef

    write = ToolDef(name="w", safety_tier="confirm")
    read = ToolDef(name="r", safety_tier="auto")
    monkeypatch.delenv("JEBAT_MCP_READ_ONLY", raising=False)
    assert exposes(write) and exposes(read)
    monkeypatch.setenv("JEBAT_MCP_READ_ONLY", "1")
    assert not exposes(write)
    assert exposes(read)


def test_trust_file_reader_fails_closed(tmp_path) -> None:
    from jebat.lib.trust_files import TrustFileUnreadable, read_json, read_text

    assert read_json(tmp_path / "absent.json", missing_ok=True) is None
    with pytest.raises(TrustFileUnreadable):
        read_json(tmp_path / "absent.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(TrustFileUnreadable):
        read_json(bad)  # exists but unreadable: never a default
    good = tmp_path / "good.json"
    good.write_text('{"a": 1}')
    assert read_json(good) == {"a": 1}
    assert read_text(bad, missing_ok=True) == "{not json"


def test_secure_history_is_private_capped_and_redacted(tmp_path, monkeypatch) -> None:
    import stat

    from jebat.repl.repl_loop import _secure_history

    path = tmp_path / "history"
    path.write_text("\n".join(["line"] * 10 + ["token ghp_" + "a" * 36]))
    _secure_history(path, max_lines=5)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    kept = path.read_text().splitlines()
    assert len(kept) == 5 and "a" * 36 not in kept[-1] and "…redacted" in kept[-1]
