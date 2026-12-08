"""Per-chat conversation sessions: the admiral remembers.

SQLite (WAL), one row per turn. History feeds the fast-path prompt so
follow-ups, pronouns, and corrections ("speak Malay") work. Missions
keep their own context in the ledger; sessions are for chat only.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

HISTORY_TURNS = 12


class ChatSessions:
    def __init__(self, root: str | Path):
        self.path = Path(root) / "state" / "chat_sessions.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL");
            db.execute(
                "CREATE TABLE IF NOT EXISTS turns "
                "(chat TEXT, role TEXT, text TEXT, ts REAL)")
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_turns_chat "
                "ON turns (chat, ts)")

    def history(self, chat: str) -> list[dict]:
        """Last HISTORY_TURNS turns, oldest first, LLM-history shaped."""
        with sqlite3.connect(self.path) as db:
            rows = db.execute(
                "SELECT role, text FROM turns WHERE chat = ? "
                "ORDER BY ts DESC LIMIT ?", (chat, HISTORY_TURNS)).fetchall()
        return [{"role": r, "content": t} for r, t in reversed(rows)]

    def append(self, chat: str, role: str, text: str) -> None:
        text = (text or "").strip()[:2000]
        if not text or role not in ("user", "assistant"):
            return
        cutoff = time.time() - 60 * 86400
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM turns WHERE ts < ?", (cutoff,))
            db.execute("INSERT INTO turns VALUES (?, ?, ?, ?)",
                       (chat, role, text, time.time()))
            db.execute(
                "DELETE FROM turns WHERE chat = ? AND ts NOT IN "
                "(SELECT ts FROM turns WHERE chat = ? "
                "ORDER BY ts DESC LIMIT ?)",
                (chat, chat, HISTORY_TURNS))
