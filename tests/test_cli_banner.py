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
