"""Sessions -- one conversation store for the CLI, the desktop and mobile.

SQLite (WAL) under the JEBAT home, one row per message and one per session.
Any surface can open a session by id and continue it: the CLI resumes what the
desktop started, the desktop resumes what the CLI started, and a phone client
picks up the same thread. Titles are derived from the first user message so a
session list reads like a chat list without extra bookkeeping.

    sessions(id, title, surface, cwd, created_at, updated_at, meta)
    messages(id, session_id, role, text, ts, meta)
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

SURFACES = ("cli", "desktop", "mobile", "mcp", "bot", "acp")
HISTORY_LIMIT = 40


def _db_path() -> Path:
    root = Path(os.environ.get("JEBAT_WORKBENCH_HOME") or Path.home() / ".jebat" / "workbench")
    root.mkdir(parents=True, exist_ok=True)
    return root / "sessions.db"


class SessionStore:
    """Thread-safe enough: each call opens its own connection (WAL)."""

    def __init__(self, path: Optional[str | Path] = None) -> None:
        self.path = Path(path) if path else _db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS sessions "
                "(id TEXT PRIMARY KEY, title TEXT, surface TEXT, cwd TEXT, "
                "created_at REAL, updated_at REAL, meta TEXT)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS messages "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, "
                "text TEXT, ts REAL, meta TEXT)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON messages (session_id, ts)")

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    # ── sessions ────────────────────────────────────────────────────────────

    def create(self, title: str = "", surface: str = "cli", cwd: str = "", meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if surface not in SURFACES:
            raise ValueError(f"surface must be one of {SURFACES}")
        now = time.time()
        session = {
            "id": uuid.uuid4().hex[:16],
            "title": (title or "untitled").strip()[:120],
            "surface": surface,
            "cwd": cwd or os.getcwd(),
            "created_at": now,
            "updated_at": now,
            "meta": meta or {},
        }
        with self._connect() as db:
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (session["id"], session["title"], surface, session["cwd"], now, now,
                        json.dumps(session["meta"])))
        return session

    def get(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute("SELECT id, title, surface, cwd, created_at, updated_at, meta "
                             "FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return None
        return {"id": row[0], "title": row[1], "surface": row[2], "cwd": row[3],
                "created_at": row[4], "updated_at": row[5], "meta": json.loads(row[6] or "{}")}

    def list(self, limit: int = 20, surface: Optional[str] = None) -> List[Dict[str, Any]]:
        query = "SELECT id, title, surface, cwd, created_at, updated_at, meta FROM sessions"
        args: list = []
        if surface:
            query += " WHERE surface = ?"
            args.append(surface)
        query += " ORDER BY updated_at DESC LIMIT ?"
        args.append(limit)
        with self._connect() as db:
            rows = db.execute(query, args).fetchall()
        return [{"id": r[0], "title": r[1], "surface": r[2], "cwd": r[3], "created_at": r[4],
                 "updated_at": r[5], "meta": json.loads(r[6] or "{}")} for r in rows]

    def rename(self, session_id: str, title: str) -> Dict[str, Any]:
        with self._connect() as db:
            db.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                       (title.strip()[:120], time.time(), session_id))
        session = self.get(session_id)
        if session is None:
            raise KeyError(f"unknown session: {session_id}")
        return session

    def delete(self, session_id: str) -> bool:
        with self._connect() as db:
            db.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            cur = db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return cur.rowcount > 0

    # ── messages ────────────────────────────────────────────────────────────

    def append(self, session_id: str, role: str, text: str, meta: Optional[Dict[str, Any]] = None) -> None:
        if role not in ("user", "assistant", "system", "tool"):
            raise ValueError("role must be user, assistant, system or tool")
        text = (text or "").strip()
        if not text:
            return
        now = time.time()
        with self._connect() as db:
            db.execute("INSERT INTO messages (session_id, role, text, ts, meta) VALUES (?, ?, ?, ?, ?)",
                       (session_id, role, text[:20000], now, json.dumps(meta or {})))
            db.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
            if role == "user":
                # First user message titles the session, once.
                db.execute("UPDATE sessions SET title = ? WHERE id = ? AND (title IS NULL OR title = '' OR title = 'untitled')",
                           (text.replace("\n", " ")[:60], session_id))

    def history(self, session_id: str, limit: int = HISTORY_LIMIT) -> List[Dict[str, Any]]:
        """LLM-history shaped messages, oldest first."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT role, text, ts, meta FROM messages WHERE session_id = ? "
                "ORDER BY ts DESC, id DESC LIMIT ?", (session_id, limit)).fetchall()
        return [{"role": r[0], "content": r[1], "ts": r[2], "meta": json.loads(r[3] or "{}")}
                for r in reversed(rows)]

    def export(self, session_id: str) -> Dict[str, Any]:
        """Everything about one session, portable to another surface."""
        session = self.get(session_id)
        if session is None:
            raise KeyError(f"unknown session: {session_id}")
        with self._connect() as db:
            rows = db.execute("SELECT role, text, ts, meta FROM messages WHERE session_id = ? ORDER BY ts, id",
                              (session_id,)).fetchall()
        session["messages"] = [{"role": r[0], "text": r[1], "ts": r[2], "meta": json.loads(r[3] or "{}")}
                               for r in rows]
        return session

    def resume(self, session_id: str, surface: str) -> Dict[str, Any]:
        """Open a session from another surface: records who picked it up."""
        session = self.get(session_id)
        if session is None:
            raise KeyError(f"unknown session: {session_id}")
        meta = dict(session["meta"])
        meta.setdefault("resumed_from", []).append({"surface": surface, "at": time.time()})
        with self._connect() as db:
            db.execute("UPDATE sessions SET meta = ?, updated_at = ? WHERE id = ?",
                       (json.dumps(meta), time.time(), session_id))
        return self.export(session_id)
