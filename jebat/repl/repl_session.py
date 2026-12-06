"""REPL session -- the conversation's durable state, one SessionManager for the whole codebase.

Wraps ``jebat.session.SessionManager`` (SQLite + FTS5) so the REPL never opens its own database.
The REPL's own rules live here: a session is created or resumed by id, messages are persisted with
their token count, and history is read in chronological order for the agent loop.
"""

from __future__ import annotations

import datetime
from typing import Any

from ..session.session_manager import SessionManager


class ReplSession:
    """High-level session API for the interactive REPL."""

    def __init__(self, db_path: str | None = None) -> None:
        self._sm = SessionManager(db_path or "~/.jebat/sessions.db")
        self.session_id: str = ""
        self.name: str = ""

    def create_or_load(self, name: str | None = None) -> str:
        """Start a new session (or resume one by id) and make it current."""
        if name and self._sm.get_session(name):
            self.session_id = name
            row = self._sm.get_session(name)
            self.name = (row or {}).get("title") or name
        else:
            title = name or f"repl-{datetime.datetime.now():%Y%m%d-%H%M%S}"
            self.session_id = self._sm.create_session(title=title)
            self.name = title
        return self.session_id

    def add_message(
        self,
        role: str,
        content: str,
        tool_calls: str | None = None,
        tokens: int = 0,
    ) -> None:
        if not self.session_id:
            raise RuntimeError("No active session -- call create_or_load first")
        self._sm.add_message(self.session_id, role, content, tool_calls, tokens)

    def load_history(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self.session_id:
            return []
        return self._sm.load_history(self.session_id, limit=limit)

    def message_count(self) -> int:
        return self._sm.message_count(self.session_id) if self.session_id else 0

    def total_tokens(self) -> int:
        return self._sm.total_tokens(self.session_id) if self.session_id else 0

    def clear(self) -> None:
        if self.session_id:
            self._sm.clear_history(self.session_id)

    def retitle(self, title: str) -> None:
        if self.session_id:
            self._sm.update_title(self.session_id, title)

    def list_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._sm.list_sessions(limit=limit)


__all__ = ["ReplSession"]
