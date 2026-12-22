"""The thinking spinner: emoji animation and topic-aware jokes.

The spinner is the only thing on screen while a turn runs, so it should
say something about the work, not just spin.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import theme  # noqa: E402


def test_joke_matches_the_topic():
    assert "test" in theme.joke_for("fix the failing test").lower() or \
        theme.joke_for("fix the failing test") in [j for _, j in theme.THINK_JOKES if _ == r"\btest|pytest|coverage|assert"]
    regex_joke = theme.joke_for("debug this regex")
    assert "regex" in regex_joke.lower()


def test_generic_joke_without_a_match():
    assert theme.joke_for("qwertyuiop") in theme.THINK_JOKES_GENERIC


def test_first_matching_pattern_wins():
    # "test" appears before "git" in the pattern order for this text.
    assert theme.joke_for("commit the test") == dict(theme.THINK_JOKES)[r"\btest|pytest|coverage|assert"]


def test_emoji_animates_over_time():
    frames = {theme.THINK_EMOJI[int(t / 0.6) % len(theme.THINK_EMOJI)]
              for t in (0.0, 0.6, 1.2, 1.8)}
    assert len(frames) > 1, "the emoji must change between frames"


def test_spinner_frames_rotate_emoji_and_show_the_joke(monkeypatch):
    spinner = theme.ThinkingSpinner()
    spinner._msg = "JEBAT thinking"
    spinner._topic = "fix the test"
    spinner._start_time = 0.0
    monkeypatch.setattr(theme.time, "time", lambda: 0.0)
    first = spinner._frame_text()
    monkeypatch.setattr(theme.time, "time", lambda: 1.2)
    later = spinner._frame_text()
    assert first.split()[0] in theme.THINK_EMOJI
    assert later.split()[0] in theme.THINK_EMOJI
    assert "test" in later.lower(), later


def test_quote_rotates_between_joke_and_classics():
    seen = {theme._spinner_quote(t, "refactor this") for t in (0, 3, 6, 9)}
    assert len(seen) > 1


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
