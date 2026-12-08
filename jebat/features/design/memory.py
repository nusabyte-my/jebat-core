"""Design memory: approved and rejected decisions, scoped and durable.

Section 9 of the design plan, in its local-first cut: every decision the
person makes about a design is kept with its scope, provenance, status and
time, so a later task can retrieve what was approved and what was rejected
-- and why -- instead of guessing.

- One SQLite file under ~/.jebat/design/memory.db (the same local-first
  pattern as findings and sessions).
- A decision is project-scoped (a repo path or a name), has a kind
  (direction, token, component, reference, pattern), a status (approved or
  rejected), the rationale, and optional provenance (a reference URL, a
  commit, the skill that proposed it).
- Rejections keep their reason and are never served as examples.

It is deliberately not wired to Ghost.db or PostgreSQL yet: the plan says to
inspect their schemas first, and this store's API is small enough to move.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

KINDS = ("direction", "token", "component", "reference", "pattern", "copy")
STATUSES = ("approved", "rejected", "superseded")


@dataclass
class Decision:
    project: str
    kind: str
    subject: str          # what it is about: "accent color", "hero layout", "card component"
    decision: str         # what was decided, in one sentence
    rationale: str = ""
    status: str = "approved"
    provenance: str = ""  # a reference URL, a commit, the skill that proposed it
    tags: tuple = ()
    at: float = field(default_factory=time.time)
    id: Optional[int] = None

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown kind {self.kind!r} (have: {', '.join(KINDS)})")
        if self.status not in STATUSES:
            raise ValueError(f"unknown status {self.status!r} (have: {', '.join(STATUSES)})")


class DesignMemory:
    """The decisions store: one SQLite table, scoped reads, export and delete."""

    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        self.db_path = Path(db_path).expanduser() if db_path else Path.home() / ".jebat" / "design" / "memory.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL,
                decision TEXT NOT NULL, rationale TEXT, status TEXT NOT NULL,
                provenance TEXT, tags TEXT, at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_decisions_project ON decisions(project, status);
            """
        )

    def record(self, d: Decision) -> int:
        cur = self.conn.execute(
            "INSERT INTO decisions (project, kind, subject, decision, rationale, status, provenance, tags, at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (d.project, d.kind, d.subject, d.decision, d.rationale, d.status,
             d.provenance, json.dumps(list(d.tags)), d.at),
        )
        self.conn.commit()
        d.id = int(cur.lastrowid)
        return d.id

    def retrieve(
        self,
        project: str,
        kind: str = "",
        status: str = "approved",
        query: str = "",
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """A project's decisions, newest first. Rejected ones only when asked for.

        [query] matches the subject, the decision or the rationale, case-insensitive.
        """
        where, params = ["project = ?"], [project]
        if status:
            where.append("status = ?")
            params.append(status)
        if kind:
            where.append("kind = ?")
            params.append(kind)
        if query:
            where.append("(subject LIKE ? OR decision LIKE ? OR rationale LIKE ?)")
            params += [f"%{query}%"] * 3
        sql = "SELECT * FROM decisions WHERE " + " AND ".join(where) + " ORDER BY at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 200)))
        return [
            {**dict(row), "tags": json.loads(row["tags"] or "[]")}
            for row in self.conn.execute(sql, params)
        ]

    def supersede(self, decision_id: int, by: str = "") -> bool:
        """Mark a decision superseded (a newer one replaced it), keeping the record."""
        cur = self.conn.execute(
            "UPDATE decisions SET status = 'superseded', rationale = TRIM(rationale || ' ' || ?) WHERE id = ?",
            (f"(superseded {by})" if by else "(superseded)", decision_id),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def export(self, project: str = "") -> list[dict[str, Any]]:
        """Every decision (of one project, or all) as plain dicts, for a backup or a report."""
        sql = "SELECT * FROM decisions" + (" WHERE project = ?" if project else "") + " ORDER BY at"
        rows = self.conn.execute(sql, (project,) if project else ())
        return [{**dict(r), "tags": json.loads(r["tags"] or "[]")} for r in rows]

    def delete_project(self, project: str) -> int:
        """Forget one project entirely (the plan's deletion requirement)."""
        cur = self.conn.execute("DELETE FROM decisions WHERE project = ?", (project,))
        self.conn.commit()
        return cur.rowcount

    def close(self) -> None:
        self.conn.close()


__all__ = ["Decision", "DesignMemory", "KINDS", "STATUSES"]
