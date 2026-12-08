"""Routine tests: schedule parse, due logic, once-per-day, fire loop."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness import routines  # noqa: E402

ROOT = Path(tempfile.mkdtemp(prefix="routines-test-"))
import os as _os
_os.environ["ROUTINES_TEST_ROOT"] = str(ROOT)


def test_load_empty_when_no_file():
    assert routines.load(ROOT) == []


def test_valid_shapes():
    good = {"name": "daily", "schedule": "08:00", "task": "report",
            "channel": "wa", "target": "601170162506"}
    assert routines.valid(good)
    assert not routines.valid({**good, "schedule": "8am"})      # bad schedule
    assert not routines.valid({**good, "task": ""})             # no task
    assert not routines.valid({**good, "channel": "sms"})       # unknown channel
    assert not routines.valid({**good, "target": ""})           # no target


def test_due_matches_time_and_once_per_day():
    e = {"name": "x", "schedule": "08:00", "task": "t",
         "channel": "wa", "target": "60"}
    now = time.struct_time((2026, 12, 1, 8, 0, 0, 0, 0, -1))
    assert routines.due(e, now)
    # already fired today
    e["last_fire"] = "2026-12-01 08:00"
    assert not routines.due(e, now)
    # wrong minute
    e2 = dict(e)
    e2.pop("last_fire")
    now2 = time.struct_time((2026, 12, 1, 8, 1, 0, 0, 0, -1))
    assert not routines.due(e2, now2)
    # tomorrow fires again
    e["last_fire"] = "2026-11-30 08:00"
    assert routines.due(e, now)


def test_runner_fires_and_persists():
    p = routines.routines_path(ROOT)
    p.write_text(json.dumps([
        {"name": "t1", "schedule": "23:59", "task": "do it",
         "channel": "wa", "target": "60"}]))
    fired = []

    rx = routines.RoutineRunner(ROOT, lambda e: fired.append(e["name"]))
    # fire manually with a fabricated "now" — run() loops, so call the
    # internals directly for determinism
    entries = routines.load(ROOT)
    fake_now = time.struct_time((2026, 12, 1, 23, 59, 0, 0, 0, -1))
    for e in entries:
        if routines.valid(e) and routines.due(e, fake_now):
            rx.fire(e)
            e["last_fire"] = "2026-12-01 23:59"
    rx._persist(entries)
    assert fired == ["t1"]
    saved = json.loads(p.read_text())
    assert saved[0]["last_fire"].startswith("2026-12-01")
    # second same-day check: not due anymore
    assert not routines.due(saved[0], fake_now)


def test_start_runner_none_without_file():
    fresh = Path(tempfile.mkdtemp(prefix="routines-empty-"))
    assert routines.start_runner_if_routines(fresh, lambda e: None) is None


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
