"""Session resume: listing, age labels and id matching.

resume.py reads the session store for /resume, and had no direct tests.
Each test points SESSIONS_DIR at a temp directory, so the real store is
never read or written.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat, resume  # noqa: E402


def _session_dir():
    d = Path(__file__).parent / "_tmp_resume"
    d.mkdir(exist_ok=True)
    for f in d.glob("*.json"):
        f.unlink()
    return d


def _with_sessions(fn):
    d = _session_dir()
    old = jebat.SESSIONS_DIR
    jebat.SESSIONS_DIR = d
    try:
        return fn(d)
    finally:
        jebat.SESSIONS_DIR = old


def test_sessions_listed_newest_first():
    def body(d):
        for i, name in enumerate(["session_1.json", "session_2.json"]):
            (d / name).write_text(json.dumps(
                [{"role": "user", "content": f"task {i}"},
                 {"role": "assistant", "content": "done"}]))
            time.sleep(0.01)
        sessions = resume._sessions()
        assert [s["file"].name for s in sessions] == ["session_2.json", "session_1.json"]
        assert sessions[0]["turns"] == 2
        assert sessions[0]["preview"] == "task 1"
    _with_sessions(body)


def test_malformed_sessions_are_skipped():
    def body(d):
        (d / "session_bad.json").write_text("{not json")
        (d / "session_notlist.json").write_text('{"a": 1}')
        (d / "session_ok.json").write_text(json.dumps([{"role": "user", "content": "hi"}]))
        sessions = resume._sessions()
        assert [s["file"].name for s in sessions] == ["session_ok.json"]
    _with_sessions(body)


def test_age_labels():
    assert resume._age_label(90) == "1m ago"
    assert resume._age_label(7200) == "2h ago"
    assert resume._age_label(2 * 86400) == "2d ago"


def test_load_by_id_partial_match():
    def body(d):
        (d / "session_20261222_120000_123.json").write_text(json.dumps(
            [{"role": "user", "content": "find me"},
             {"role": "assistant", "content": "found"},
             {"not_a_message": True}]))
        hit = resume.load_by_id("20261222")
        assert hit is not None
        path, messages = hit
        assert path.name.startswith("session_20261222")
        assert len(messages) == 2, "entries without a role are dropped"
        assert resume.load_by_id("nope") is None
    _with_sessions(body)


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
