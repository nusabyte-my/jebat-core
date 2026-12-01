"""Routines: cron-shaped missions that fold verdicts to a channel.

The W3-4 revenue wedge (WARKAH-GTM / STRATEGY): "every 8am, pull
yesterday's numbers, write the report, WhatsApp the boss."

A routine is a data file (workspace/routines.json), one entry:
    {"name": "daily-report", "schedule": "08:00",
     "task": "...", "channel": "wa", "target": "601170162506",
     "mission_class": "structured", "token_budget": 30000}

Schedule format: "HH:MM" daily (v0 — the 80% case). The runner thread
in the daemon ticks every minute; on match, it starts a run with
initiator="routine" and folds the verdict to the channel target.
Fires once per day per routine (last-fire stamp in the entry).
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

TICK_S = 60
SCHEDULE_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def routines_path(root: Path) -> Path:
    return Path(root) / "routines.json"


def load(root: Path) -> list[dict[str, Any]]:
    p = routines_path(root)
    try:
        data = json.loads(p.read_text())
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def valid(entry: dict) -> bool:
    """A routine is runnable when its shape is complete and its
    schedule parses. Malformed entries are skipped, never crash."""
    return (bool(entry.get("name")) and bool(entry.get("task"))
            and bool(SCHEDULE_RE.match(str(entry.get("schedule", ""))))
            and entry.get("channel") in ("wa", "tg")
            and bool(entry.get("target")))


def due(entry: dict, now: time.struct_time) -> bool:
    """True when the entry's HH:MM matches the current time AND it has
    not already fired today (last_fire date guard)."""
    m = SCHEDULE_RE.match(str(entry.get("schedule", "")))
    if not m:
        return False
    hh, mm = int(m.group(1)), int(m.group(2))
    today = time.strftime("%Y-%m-%d", now)
    fired_on = str(entry.get("last_fire", "") or "")[:10]
    if fired_on == today:
        return False
    return now.tm_hour == hh and now.tm_min == mm


class RoutineRunner(threading.Thread):
    """Daemon thread: tick, match, fire. The fire callback is the
    daemon's start_run with reply routing — never raises into the
    loop."""

    def __init__(self, root: Path,
                 fire: Callable[[dict], Any]) -> None:
        super().__init__(daemon=True, name="warkah-routines")
        self.root = Path(root)
        self.fire = fire
        self.stop_flag = threading.Event()

    def _persist(self, entries: list[dict]) -> None:
        p = routines_path(self.root)
        p.write_text(json.dumps(entries, indent=2))

    def run(self) -> None:
        while not self.stop_flag.is_set():
            try:
                entries = load(self.root)
                changed = False
                now = time.localtime()
                for e in entries:
                    if valid(e) and due(e, now):
                        try:
                            self.fire(e)
                        except Exception:  # noqa: BLE001 — never kill the loop
                            pass
                        e["last_fire"] = time.strftime("%Y-%m-%d %H:%M")
                        changed = True
                if changed:
                    self._persist(entries)
            except Exception:  # noqa: BLE001
                pass
            self.stop_flag.wait(TICK_S)


def start_runner_if_routines(root: Path,
                             fire: Callable[[dict], Any]) -> RoutineRunner | None:
    """Start the runner only when routines exist (no file = no thread)."""
    entries = load(root)
    if not entries:
        return None
    rx = RoutineRunner(root, fire)
    rx.start()
    return rx
