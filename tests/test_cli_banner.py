"""Startup and prompt polish: banner styles, model shortening, the footer.

Covers the default welcome card (JEBAT, version, NUSABYTE and its site, no
ASCII art), the opt-in art wordmark, and the honest context bar.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new import repl_console, theme  # noqa: E402


def _capture(fn):
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        fn()
    return buf.getvalue()


def test_startup_checks_even_with_fresh_cache_and_labels_offline(tmp_path, monkeypatch):
    import json
    import time
    from jebat_cli_new import load_jebat as loader

    cache = tmp_path / "release.json"
    cache.write_text(json.dumps({"version": J.VERSION, "checked_at": time.time()}))
    monkeypatch.setattr(loader, "cache_path", lambda: cache)
    monkeypatch.setattr(loader, "fetch_latest_release", lambda: {"version": "999.0.0"})
    assert loader.latest_release()["version"] == J.VERSION
    assert loader.latest_release(refresh=True)["version"] == "999.0.0"

    def offline():
        raise OSError("offline")

    monkeypatch.setattr(loader, "fetch_latest_release", offline)
    release = loader.latest_release(refresh=True)
    assert release["cached"] and release["version"] == "999.0.0"
    cache.unlink()
    assert loader.latest_release(refresh=True) is None


def test_release_preview_prefers_cli_and_keeps_other_topics(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from jebat_cli_new import load_jebat as loader

    monkeypatch.setattr(loader, "__file__", str(tmp_path / "cli" / "load_jebat.py"))
    monkeypatch.setenv("JEBAT_NO_UPDATE_CHECK", "1")
    (tmp_path / "CHANGELOG.md").write_text(
        f"## {J.VERSION} (current)\nWebsite copy\n### News feed\n- Feed refresh\n"
        "### CLI interface\n- `/menu` opens shortcuts.\n- Updated picker\n"
        "## 1.0.0\n### CLI\n- Old commands\n"
    )
    loader.release_notes.cache_clear()
    try:
        startup = loader.Startup(SimpleNamespace(summary=lambda: "connected"))
        home = theme._clean(startup.report(90))
        assert "/menu opens shortcuts." in home and "Website copy" not in home
        narrow = theme._clean(startup.report(35))
        assert "2 CLI changes" in narrow and "/changelog" in narrow
        assert all(len(row) <= 35 for row in narrow.splitlines())
        st = repl_console.ReplState(None, None, None, None, cmd="/changelog")

        def show():
            return _capture(lambda: repl_console._dispatch_command(st))

        default = show()
        assert "Updated picker" in default and "Feed refresh" not in default
        assert "news-feed" in repl_console._arg_completers(None)["/changelog"]()
        st.arg = "news-feed"
        section = show()
        assert "Feed refresh" in section and "Updated picker" not in section
        st.arg = "all"
        full = show()
        assert "Website copy" in full and "Feed refresh" in full and "Old commands" not in full
    finally:
        loader.release_notes.cache_clear()


def test_compact_header_has_both_marks():
    out = _capture(lambda: theme.banner(version="9.0.1", style="compact"))
    assert "JEBAT" in out and "NUSABYTE" in out
    assert "v9.0.1" in out
    # one identity line, not six rows of block art
    assert "██" not in out


def test_default_banner_is_the_pixel_identity():
    """Default startup: block JEBAT + Nusabyte mark, framed, no giant art."""
    out = _capture(lambda: theme.banner(version="9.2.0"))
    assert "Welcome to Nusabyte" in out
    assert "CLI Version 9.2.0" in out
    # block-letter wordmark and the half-block Nusabyte mark, side by side
    assert "██╗" in out, "expected the block JEBAT wordmark"
    assert "▀" in out or "▄" in out, "expected the half-block Nusabyte mark"
    assert "⌜" in out and "⌝" in out and "⌞" in out and "⌟" in out
    # never wider than a conservative 80-column terminal
    for line in out.splitlines():
        assert len(theme._clean(line)) <= 80, line


def test_home_shows_config_and_budgeted_skills_only(tmp_path, monkeypatch):
    from types import SimpleNamespace

    config = tmp_path / "config.yaml"
    config.write_text("mcp:\n  docs:\n    url: https://private.test\n  local:\n    enabled: false\n")
    monkeypatch.setenv("JEBAT_MCP_CONFIG", str(config))
    manager = J.SkillManager()
    manager.skills_dir = tmp_path
    manager.BUDGET_CHARS = 5
    (tmp_path / "notes.md").write_text("hello")
    (tmp_path / "large.md").write_text("longer")
    agent = J.Agent(registry=SimpleNamespace(), skills=manager)
    agent.active_skill_names = ["large"]
    st = repl_console.ReplState(agent, None, None, manager, arg="notes")
    repl_console._cmd_skill(st)
    panel = theme._clean(repl_console._session_panel(agent, manager).sidebar(35, 13))
    assert "MCP servers" in panel
    assert "docs" in panel and "(disabled) local" in panel and "private.test" not in panel
    assert "Loaded skills" in panel and "notes" in panel and "large" not in panel
    assert manager.render_context(agent.active_skill_names) == '<skill name="notes">\nhello\n</skill>'


def test_home_fits_small_terminals_and_long_lists():
    from prompt_toolkit.utils import get_cwidth

    servers = ["docs", "資料" * 40] + [str(i) for i in range(20)]
    skills = ["notes", "long" * 40] + [f"skill-{i}" for i in range(20)]
    panel = theme.SessionPanel("9.4.0", servers, skills)
    for width, height in [(35, 18), (80, 30), (120, 30), (180, 42)]:
        side = panel.width(width, height)
        screen = theme._clean(panel.sidebar(side, 13) if side else panel.welcome(width, height, compact=True))
        assert all(get_cwidth(line) <= (side or width) for line in screen.splitlines())
        assert "docs" in screen and "notes" in screen
        if width >= 120:
            assert screen.count("more") == 2
    assert "None configured" in theme.SessionPanel("9.4.0", [], []).sidebar(35, 13)
    assert "Config unreadable" in theme.SessionPanel("9.4.0", None, []).sidebar(35, 13)


def test_context_meter_uses_prompt_history_and_known_window(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("JEBAT_MCP_CONFIG", str(tmp_path / "missing.yaml"))
    monkeypatch.setattr(J, "MODEL_CATALOG", {"test": [("small", "Small", 2000)]})
    manager = J.SkillManager()
    agent = J.Agent(registry=SimpleNamespace(), skills=manager)
    agent.active_skill_names = []
    agent._tools_prompt = lambda: ""
    agent.messages = [J.AgentMessage(role="user", content="a" * 6000)]
    panel = repl_console._session_panel(agent, manager, "small")
    assert "50%" in panel.sidebar(35, 13)
    assert "~1,000/2,000" in panel.sidebar(35, 13)
    assert "%" not in repl_console._session_panel(agent, manager, "unknown").sidebar(35, 13)
    agent.messages.clear()
    assert "~0/2,000" in repl_console._session_panel(agent, manager, "small").sidebar(35, 13)


def test_bare_skill_opens_picker_and_loads_selection(tmp_path, monkeypatch):
    from types import SimpleNamespace

    manager = J.SkillManager()
    manager.skills_dir = tmp_path
    manager._WORKSPACE_DIR = tmp_path
    (tmp_path / "notes.md").write_text("my notes")
    agent = SimpleNamespace(active_skill_names=[])
    monkeypatch.setattr("jebat_cli_new.command_palette.pick_from_list", lambda rows, title: rows[0][0])
    st = repl_console.ReplState(agent, None, None, manager)
    repl_console._cmd_skill(st)
    assert agent.active_skill_names == ["notes"]
    assert "my notes" in manager.render_context(agent.active_skill_names)
    st.cmd = "/unskill"
    st.arg = "unknown"
    repl_console._dispatch_command(st)
    assert agent.active_skill_names == ["notes"]
    st.arg = "notes"
    repl_console._dispatch_command(st)
    assert manager.render_context(agent.active_skill_names) == ""
    assert (tmp_path / "notes.md").exists()


def test_welcome_card_style():
    out = _capture(lambda: theme.banner(version="9.0.1", style="card",
                                        subtitle="openai-compat · m · host · ready"))
    assert "JEBAT" in out and "NUSABYTE" in out and "nusabyte.my" in out
    assert "╭" in out and "╯" in out
    # subtitle wraps on separators: no line starts with a dangling dot
    assert not any(l.strip().startswith("│ ·") for l in out.splitlines())


def test_art_banner_shows_the_full_wordmark_centered():
    out = _capture(lambda: theme.banner(version="9.0.1", style="art"))
    # The wordmark rows are the block-art lines (the last row is all
    # double-line corners, so filter on the art characters, not "██").
    art_lines = [l for l in out.splitlines() if l.strip() and set(l.strip()) <= set("█╗║╔═╝╚ ")]
    assert len(art_lines) == 6, f"expected the six-row wordmark, got {len(art_lines)} rows"
    # centered: the widest row is indented toward the middle. Rows may start
    # further left (the J's hook sticks out), so compare the widest row.
    widest = max(art_lines, key=lambda l: len(l.rstrip()))
    indent = len(widest) - len(widest.lstrip())
    assert indent > 2, "wordmark should sit toward the middle, not the left edge"


def test_banner_attributes_nusabyte_with_its_site():
    out = _capture(lambda: theme.banner(version="9.0.1", style="card"))
    line = next(l for l in out.splitlines() if "NUSABYTE" in l)
    assert "nusabyte.my" in line, f"brand missing its site: {line}"


def test_compact_header_centers_version_between_marks():
    out = _capture(lambda: theme.banner(version="9.0.1", style="compact"))
    line = next(l for l in out.splitlines() if "JEBAT" in l and "NUSABYTE" in l)
    assert line.index("JEBAT") < line.index("v9.0.1") < line.index("NUSABYTE")


def test_art_style_still_renders_wordmark():
    out = _capture(lambda: theme.banner(version="9.0.1", style="art"))
    assert "██" in out


def test_none_style_is_silent():
    assert _capture(lambda: theme.banner(style="none")) == ""


def test_setup_line_is_one_line():
    out = _capture(lambda: theme.show_setup("openai-compat", "m", "https://h/v1"))
    lines = [l for l in out.splitlines() if l.strip()]
    assert len(lines) == 1
    assert "openai-compat" in lines[0] and "Ready" in lines[0]
    assert "╭" not in out, "setup must not draw a box"


def test_short_model_bounds_length():
    long = "nvidia/nemotron-3-ultra-550b-a55b"
    short = repl_console._short_model(long)
    assert len(short) <= 28, short
    assert short.endswith(long[-4:]), "the identifying tail must survive"
    assert repl_console._short_model("qwen2.5-coder:7b") == "qwen2.5-coder:7b"


def test_context_window_known_and_unknown():
    rows = next(iter(J.MODEL_CATALOG.values()))
    known = rows[0][0]
    assert repl_console._context_window(known) == int(rows[0][2])
    assert repl_console._context_window("no-such-model-anywhere") == 0


def test_footer_without_window_shows_no_percentage():
    out = _capture(lambda: theme.bottom_bar("openai", "m", tokens=1234, ctx_max=0))
    assert "1,234 tok" in out
    assert "%" not in out, "no fake percentage when the window is unknown"


def test_footer_with_window_shows_percentage():
    out = _capture(lambda: theme.bottom_bar("openai", "m", tokens=50000, ctx_max=200000))
    assert "50,000/200,000 tok" in out
    assert "25%" in out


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
