"""Wiki / Knowledge Base — SQLite FTS5-backed CRUD and search.

Stores markdown pages with full-text search, wikilinks, and backlinks.
Data lives in .jebat/wiki/ (pages as .md files, index as SQLite DB).

Features:
  - create / read / update / delete pages
  - FTS5 full-text search
  - [[wikilink]] parsing with automatic backlinks
  - list with optional prefix filter
  - stats (page count, total size)
"""

import re
import hashlib
import json
from contextlib import closing
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Optional

from .wiki_format import page_filename, title_from_file
from jebat.project_scope import canonical_project_root, project_root_aliases


WIKI_DIR = Path.home() / ".jebat" / "wiki"
PAGES_DIR = WIKI_DIR / "pages"
DB_PATH = WIKI_DIR / "index.db"


# `learning_records.kind` is a closed set enforced by a SQLite CHECK. A new
# kind must be added HERE, in the CHECK below, and in `_migrate_learning_kinds`
# (an existing DB keeps the CHECK it was created with — SQLite cannot ALTER a
# CHECK in place, so the table is rebuilt when its CHECK is the old shape).
LEARNING_RECORD_KINDS = ("dream", "advice", "session_report")
LEARNING_KIND_CHECK_SQL = "kind TEXT NOT NULL CHECK(kind IN (" + ", ".join(f"'{k}'" for k in LEARNING_RECORD_KINDS) + "))"
# Regex for [[wikilinks]]
WIKILINK_RE = re.compile(r"\[\[([^]]+)\]\]")


class WikiStore:
    """SQLite FTS5-backed wiki with markdown file storage."""

    def __init__(self, wiki_dir: Optional[Path] = None) -> None:
        base = Path(wiki_dir) if wiki_dir else WIKI_DIR
        self._pages_dir = base / "pages"
        self._db_path = base / "index.db"
        self._pages_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()
        # Self-heal: adopt page files written without going through this index.
        adopted = self._reindex_from_files()
        if adopted:
            on_disk = len(list(self._pages_dir.glob("*.md")))
            # stdout is the MCP stdio transport — a bare print here corrupts the
            # JSON-RPC stream ("Failed to parse JSONL") on the first wiki write
            # of a process. Diagnostics belong on stderr.
            print(
                f"Wiki index migration: adopted {adopted} page(s) written outside "
                f"the index ({on_disk} on disk).",
                file=sys.stderr,
            )

    def _init_db(self) -> None:
        """Create tables if they don't exist."""
        conn = self._get_conn()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pages (
                title TEXT PRIMARY KEY,
                filename TEXT NOT NULL UNIQUE,
                content TEXT NOT NULL DEFAULT '',
                size_bytes INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(
                title, content, content='pages', content_rowid='rowid'
            )
        """)
        # Triggers to keep FTS in sync
        conn.executescript("""
            CREATE TRIGGER IF NOT EXISTS pages_ai AFTER INSERT ON pages BEGIN
                INSERT INTO pages_fts(rowid, title, content)
                VALUES (new.rowid, new.title, new.content);
            END;
            CREATE TRIGGER IF NOT EXISTS pages_ad AFTER DELETE ON pages BEGIN
                INSERT INTO pages_fts(pages_fts, rowid, title, content)
                VALUES ('delete', old.rowid, old.title, old.content);
            END;
            CREATE TRIGGER IF NOT EXISTS pages_au AFTER UPDATE ON pages BEGIN
                INSERT INTO pages_fts(pages_fts, rowid, title, content)
                VALUES ('delete', old.rowid, old.title, old.content);
                INSERT INTO pages_fts(rowid, title, content)
                VALUES (new.rowid, new.title, new.content);
            END;
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS backlinks (
                source TEXT NOT NULL,
                target TEXT NOT NULL,
                PRIMARY KEY (source, target)
            )
        """)
        # Tombstones for soft-deleted pages. `delete_page` keeps the .md file,
        # so file presence alone cannot distinguish "written by wiki.py and not
        # yet indexed" from "deleted on purpose" — without this, the reindex
        # below would resurrect every CLI-deleted page.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS deleted_pages (
                filename TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '',
                deleted_at REAL NOT NULL
            )
        """)
        # Additive migration: learning evidence shares the existing KB database.
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS learning_records (
                id INTEGER PRIMARY KEY,
                record_id TEXT NOT NULL UNIQUE,
                project_root TEXT NOT NULL,
                %s,
                source_id TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                UNIQUE(project_root, kind, source_id)
            );
            CREATE INDEX IF NOT EXISTS learning_records_scope
                ON learning_records(project_root, kind, updated_at DESC);
            CREATE VIRTUAL TABLE IF NOT EXISTS learning_fts USING fts5(
                title, content, content='learning_records', content_rowid='id'
            );
            CREATE TRIGGER IF NOT EXISTS learning_ai AFTER INSERT ON learning_records BEGIN
                INSERT INTO learning_fts(rowid, title, content) VALUES(new.id, new.title, new.content);
            END;
            CREATE TRIGGER IF NOT EXISTS learning_ad AFTER DELETE ON learning_records BEGIN
                INSERT INTO learning_fts(learning_fts, rowid, title, content)
                    VALUES('delete', old.id, old.title, old.content);
            END;
            CREATE TRIGGER IF NOT EXISTS learning_au AFTER UPDATE ON learning_records BEGIN
                INSERT INTO learning_fts(learning_fts, rowid, title, content)
                    VALUES('delete', old.id, old.title, old.content);
                INSERT INTO learning_fts(rowid, title, content) VALUES(new.id, new.title, new.content);
            END;
            CREATE TABLE IF NOT EXISTS learning_feedback (
                record_id TEXT PRIMARY KEY REFERENCES learning_records(record_id) ON DELETE CASCADE,
                outcome TEXT NOT NULL CHECK(outcome IN ('helpful', 'unhelpful', 'dismissed')),
                evidence TEXT NOT NULL,
                updated_at REAL NOT NULL
            );
        """ % LEARNING_KIND_CHECK_SQL)
        conn.commit()
        conn.close()
        self._migrate_learning_kinds()

    def _migrate_learning_kinds(self) -> None:
        """Rebuild `learning_records` when its CHECK predates the current kind set.

        `CREATE TABLE IF NOT EXISTS` never touches an existing table, so a DB
        created before `session_report` existed keeps `CHECK(kind IN
        ('dream','advice'))` forever and rejects the new kind at INSERT. SQLite
        cannot alter a CHECK; the standard rebuild applies: rename, create fresh,
        copy, drop, restore index, rebuild FTS. Idempotent — a DB already on the
        current shape is left untouched.
        """
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='learning_records'"
            ).fetchone()
            if row is None or all(f"'{kind}'" in row[0] for kind in LEARNING_RECORD_KINDS):
                return
            # legacy_alter_table=ON stops SQLite from retargeting the
            # learning_feedback FK at the renamed table during ALTER … RENAME.
            # Without it the FK follows to learning_records_old and dangles once
            # that is dropped (foreign_keys=OFF only suspends enforcement, not
            # reference rewriting).
            conn.executescript("PRAGMA foreign_keys=OFF; PRAGMA legacy_alter_table=ON;")
            conn.executescript(
                """
                ALTER TABLE learning_records RENAME TO learning_records_old;
                CREATE TABLE learning_records (
                    id INTEGER PRIMARY KEY,
                    record_id TEXT NOT NULL UNIQUE,
                    project_root TEXT NOT NULL,
                    %s,
                    source_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(project_root, kind, source_id)
                );
                INSERT INTO learning_records SELECT * FROM learning_records_old;
                DROP TABLE learning_records_old;
                CREATE INDEX learning_records_scope
                    ON learning_records(project_root, kind, updated_at DESC);
                """
                % LEARNING_KIND_CHECK_SQL
            )
            # FTS is external-content keyed on rowid; copied rows kept their ids,
            # so one rebuild restores every entry with no gaps.
            conn.execute("INSERT INTO learning_fts(learning_fts) VALUES('rebuild')")
            conn.executescript("PRAGMA legacy_alter_table=OFF; PRAGMA foreign_keys=ON;")
            conn.commit()
            print(
                "Wiki index migration: learning_records rebuilt for the current kind set.",
                file=sys.stderr,
            )
        finally:
            conn.close()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _reindex_from_files(self) -> int:
        """Adopt page files that were written without going through this index.

        `jebat.features.wiki.wiki` (the tool surface the MCP server loads) writes
        markdown straight into this same `pages/` directory and never touches
        the SQLite index, so pages created through the tools were invisible to
        FTS5. Measured on the live store: 20 page files on disk, 3 index rows —
        `inject_wiki_rag` was searching 15% of the knowledge base.

        Runs on construction, adopts only files missing from the index, and is
        idempotent. Soft-deleted pages are skipped via their tombstone, so this
        never resurrects something deleted with `delete_page`.

        Returns the number of pages adopted.
        """
        try:
            files = sorted(self._pages_dir.glob("*.md"))
        except OSError:
            return 0
        if not files:
            return 0

        conn = self._get_conn()
        try:
            known_files = {row[0] for row in conn.execute("SELECT filename FROM pages")}
            known_titles = {row[0] for row in conn.execute("SELECT title FROM pages")}
            tombstoned = {
                row[0] for row in conn.execute("SELECT filename FROM deleted_pages")
            }

            adopted = 0
            for path in files:
                filename = path.name
                if filename in known_files or filename in tombstoned:
                    continue
                try:
                    content = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                title = title_from_file(content, path.stem)
                if title in known_titles:
                    # A row already owns this title with a different filename;
                    # skip rather than violate the title primary key.
                    continue
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    mtime = time.time()
                conn.execute(
                    """INSERT OR IGNORE INTO pages
                       (title, filename, content, size_bytes, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (title, filename, content, len(content.encode("utf-8")), mtime, mtime),
                )
                known_titles.add(title)
                adopted += 1
            conn.commit()
            return adopted
        finally:
            conn.close()

    def sync_page_file(self, path: Path) -> dict[str, Any]:
        """Index one page file written by another writer.

        `jebat.features.wiki.wiki` owns the page files but not this index, so it
        calls this after every write. Doing it inline instead of relying on
        `_reindex_from_files` matters because the RAG store is a process-lifetime
        singleton: "reindex on next open" can mean "not for the rest of this
        session". Idempotent — the file is the source of truth.

        Returns a summary dict, or `{"error": ...}` when the file is unreadable.
        """
        path = Path(path)
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            return {"error": f"Read failed: {e}"}

        title = title_from_file(content, path.stem)
        filename = path.name
        size = len(content.encode("utf-8"))
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = time.time()

        conn = self._get_conn()
        try:
            # A page that exists on disk is not deleted; clear any tombstone so a
            # recreated page cannot stay permanently unindexed.
            conn.execute("DELETE FROM deleted_pages WHERE filename = ?", (filename,))
            existing = conn.execute(
                "SELECT title FROM pages WHERE filename = ?", (filename,)
            ).fetchone()
            if existing is not None and existing[0] != title:
                # Title changed, so the old row would collide on the title key.
                conn.execute("DELETE FROM pages WHERE filename = ?", (filename,))
                existing = None
            if existing is None:
                conn.execute(
                    """INSERT OR REPLACE INTO pages
                       (title, filename, content, size_bytes, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (title, filename, content, size, mtime, mtime),
                )
            else:
                conn.execute(
                    "UPDATE pages SET size_bytes = ?, updated_at = ?, content = ? "
                    "WHERE filename = ?",
                    (size, mtime, content, filename),
                )
            conn.commit()
        finally:
            conn.close()

        self._update_backlinks(title, content)
        return {"title": title, "filename": filename, "size_bytes": size}

    def unindex_page_file(self, path: Path) -> bool:
        """Drop the index row for a page file that was hard-deleted.

        `wiki_delete` unlinks the file, so there is nothing left to re-adopt and
        no tombstone is needed. Returns True when a row was removed.
        """
        filename = Path(path).name
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT title FROM pages WHERE filename = ?", (filename,)
            ).fetchone()
            removed = (
                conn.execute("DELETE FROM pages WHERE filename = ?", (filename,)).rowcount
                > 0
            )
            conn.execute("DELETE FROM deleted_pages WHERE filename = ?", (filename,))
            if row is not None:
                conn.execute("DELETE FROM backlinks WHERE source = ?", (row[0],))
            conn.commit()
            return removed
        finally:
            conn.close()

    def _extract_links(self, content: str) -> list[str]:
        """Extract [[wikilink]] targets from content."""
        return WIKILINK_RE.findall(content)

    def _update_backlinks(self, source: str, content: str) -> None:
        """Rebuild backlinks for a page."""
        conn = self._get_conn()
        # Remove old backlinks from this source
        conn.execute("DELETE FROM backlinks WHERE source = ?", (source,))
        # Insert new
        targets = self._extract_links(content)
        for target in targets:
            conn.execute(
                "INSERT OR IGNORE INTO backlinks (source, target) VALUES (?, ?)",
                (source, target),
            )
        conn.commit()
        conn.close()

    # --- CRUD ---

    def create_page(self, title: str, content: str) -> dict[str, Any]:
        """Create a new wiki page. Returns error if title exists."""
        conn = self._get_conn()
        existing = conn.execute(
            "SELECT title FROM pages WHERE title = ?", (title,)
        ).fetchone()
        if existing:
            conn.close()
            return {"error": f"Page already exists: {title}"}

        filename = page_filename(title)
        file_path = self._pages_dir / filename
        now = time.time()

        try:
            file_path.write_text(content, encoding="utf-8")
        except Exception as e:
            conn.close()
            return {"error": f"Write failed: {e}"}

        size = len(content.encode("utf-8"))
        # Re-creating a previously soft-deleted page clears its tombstone, so the
        # page is indexed again instead of being skipped as deleted.
        conn.execute("DELETE FROM deleted_pages WHERE filename = ?", (filename,))
        conn.execute(
            """INSERT INTO pages (title, filename, content, size_bytes, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (title, filename, content, size, now, now),
        )
        conn.commit()
        conn.close()

        self._update_backlinks(title, content)

        return {
            "title": title,
            "filename": filename,
            "path": str(file_path),
            "size_bytes": size,
            "created": True,
        }

    def read_page(self, title: str) -> dict[str, Any]:
        """Read a wiki page by title."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT title, filename, size_bytes, created_at, updated_at FROM pages WHERE title = ?",
            (title,),
        ).fetchone()
        conn.close()

        if not row:
            return {"error": f"Page not found: {title}"}

        file_path = self._pages_dir / row[1]
        try:
            content = file_path.read_text(encoding="utf-8")
        except Exception:
            return {"error": f"File missing for page: {title}"}

        return {
            "title": row[0],
            "filename": row[1],
            "size_bytes": row[2],
            "created_at": row[3],
            "updated_at": row[4],
            "content": content,
        }

    def update_page(self, title: str, content: str) -> dict[str, Any]:
        """Update an existing page's content."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT title, filename FROM pages WHERE title = ?", (title,)
        ).fetchone()
        if not row:
            conn.close()
            return {"error": f"Page not found: {title}"}

        file_path = self._pages_dir / row[1]
        now = time.time()
        size = len(content.encode("utf-8"))

        try:
            file_path.write_text(content, encoding="utf-8")
        except Exception as e:
            conn.close()
            return {"error": f"Write failed: {e}"}

        conn.execute(
            "UPDATE pages SET size_bytes = ?, updated_at = ?, content = ? WHERE title = ?",
            (size, now, content, title),
        )
        conn.commit()
        conn.close()

        self._update_backlinks(title, content)

        return {
            "title": title,
            "filename": row[1],
            "path": str(file_path),
            "size_bytes": size,
            "updated": True,
        }

    def delete_page(self, title: str) -> dict[str, Any]:
        """Soft-delete a page (mark as deleted, keep file)."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT title, filename FROM pages WHERE title = ?", (title,)
        ).fetchone()
        if not row:
            conn.close()
            return {"error": f"Page not found: {title}"}

        # Tombstone first: the .md file is intentionally kept, so without a
        # record of the deletion the reindex would adopt it straight back.
        conn.execute(
            "INSERT OR REPLACE INTO deleted_pages (filename, title, deleted_at) "
            "VALUES (?, ?, ?)",
            (row[1], title, time.time()),
        )
        conn.execute("DELETE FROM pages WHERE title = ?", (title,))
        conn.execute("DELETE FROM backlinks WHERE source = ?", (title,))
        conn.commit()
        conn.close()

        # Don't delete the .md file — soft delete
        return {"title": title, "deleted": True}

    def list_pages(self, prefix: str = "") -> dict[str, Any]:
        """List all page titles, optionally filtered by prefix."""
        conn = self._get_conn()
        if prefix:
            rows = conn.execute(
                "SELECT title, filename, size_bytes, updated_at FROM pages WHERE title LIKE ? ORDER BY title",
                (f"{prefix}%",),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT title, filename, size_bytes, updated_at FROM pages ORDER BY title"
            ).fetchall()
        conn.close()

        return {
            "pages": [
                {
                    "title": r[0],
                    "filename": r[1],
                    "size_bytes": r[2],
                    "updated_at": r[3],
                }
                for r in rows
            ],
            "count": len(rows),
        }

    def get_backlinks(self, title: str) -> dict[str, Any]:
        """Get all pages that link to this title."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT source FROM backlinks WHERE target = ? ORDER BY source",
            (title,),
        ).fetchall()
        conn.close()
        return {"title": title, "backlinks": [r[0] for r in rows]}

    def lint(self, stale_days: int = 180) -> dict[str, Any]:
        """Read-only hygiene report: orphans, broken wikilinks, stale pages.

        A page is an orphan when nothing links to it and it links nowhere.
        A wikilink is broken when its target text matches no page title and
        no page filename stem. A page is stale when its `updated_at` is older
        than ``stale_days``. Nothing is modified; each finding names the page.
        """
        if isinstance(stale_days, bool) or not isinstance(stale_days, int) or stale_days < 0:
            raise ValueError("stale_days must be a non-negative integer")
        conn = self._get_conn()
        try:
            rows = conn.execute("SELECT title, filename, updated_at FROM pages ORDER BY title").fetchall()
            links = conn.execute("SELECT source, target FROM backlinks").fetchall()
        finally:
            conn.close()
        titles = {r[0] for r in rows}
        stems = {r[1][:-3] if r[1].endswith(".md") else r[1] for r in rows}
        linked_out = {src for src, _ in links}
        linked_in = {dst for _, dst in links}
        now = time.time()
        orphans, broken, stale = [], [], []
        for title, filename, updated_at in rows:
            if title not in linked_out and title not in linked_in:
                orphans.append({"title": title, "filename": filename})
            if isinstance(updated_at, (int, float)) and now - updated_at > stale_days * 86400:
                stale.append({"title": title, "filename": filename,
                              "age_days": int((now - updated_at) // 86400)})
        for src, target in links:
            if target not in titles and target not in stems:
                broken.append({"source": src, "target": target})
        return {
            "pages": len(rows), "links": len(links), "stale_days": stale_days,
            "orphans": orphans, "broken_links": broken, "stale": stale,
            "counts": {"orphans": len(orphans), "broken_links": len(broken), "stale": len(stale)},
        }

    # --- Search ---

    def search(self, query: str, top_k: int = 10) -> dict[str, Any]:
        """FTS5 full-text search across all pages."""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT p.title, p.filename, snippet(pages_fts, 1, '<b>', '</b>', '...', 32),
                          p.size_bytes, p.updated_at, rank
                   FROM pages_fts
                   JOIN pages p ON pages_fts.rowid = p.rowid
                   WHERE pages_fts MATCH ?
                   ORDER BY rank
                   LIMIT ?""",
                (query, top_k),
            ).fetchall()
        except sqlite3.OperationalError:
            conn.close()
            return {"matches": [], "query": query, "error": "Invalid search query"}

        conn.close()
        return {
            "matches": [
                {
                    "title": r[0],
                    "filename": r[1],
                    "snippet": r[2],
                    "size_bytes": r[3],
                    "updated_at": r[4],
                }
                for r in rows
            ],
            "query": query,
            "count": len(rows),
        }

    def get_stats(self) -> dict[str, Any]:
        """Return wiki stats: page count, total size, last updated."""
        conn = self._get_conn()
        count_row = conn.execute("SELECT COUNT(*) FROM pages").fetchone()
        size_row = conn.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM pages").fetchone()
        last_row = conn.execute(
            "SELECT title, updated_at FROM pages ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        backlink_count = conn.execute(
            "SELECT COUNT(*) FROM backlinks"
        ).fetchone()
        conn.close()

        return {
            "page_count": count_row[0],
            "total_size_bytes": size_row[0],
            "last_updated": {
                "title": last_row[0],
                "updated_at": last_row[1],
            } if last_row else None,
            "backlink_count": backlink_count[0],
        }

    @staticmethod
    def _learning_root(project_root: str) -> str:
        if not isinstance(project_root, str) or not project_root.strip():
            raise ValueError("project_root must be a non-empty path")
        return canonical_project_root(project_root)

    def record_learning(self, project_root: str, kind: str, source_id: str,
                        title: str, content: str, payload: dict, evidence_ids: list[str]) -> str:
        """Idempotent evidence write, including its full-text index, in one transaction."""
        root = self._learning_root(project_root)
        if kind not in LEARNING_RECORD_KINDS:
            raise ValueError(f"Unknown learning record kind (expected one of {', '.join(LEARNING_RECORD_KINDS)})")
        if not all(isinstance(value, str) and value.strip() for value in (source_id, title, content)):
            raise ValueError("Learning source, title, and content must be non-empty strings")
        if not isinstance(payload, dict) or not isinstance(evidence_ids, list) or not all(isinstance(value, str) for value in evidence_ids):
            raise ValueError("Learning payload/evidence must be an object and string list")
        payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
        evidence_json = json.dumps(sorted(set(evidence_ids)), ensure_ascii=False)
        if len(content) > 100000 or len(payload_json) > 250000 or len(evidence_json) > 100000:
            raise ValueError("Learning record exceeds storage bounds")
        now = time.time()
        with closing(self._get_conn()) as conn, conn:
            aliases = project_root_aliases(root)
            placeholders = ",".join("?" for _ in aliases)
            existing = conn.execute(
                f"SELECT project_root, record_id FROM learning_records WHERE project_root IN ({placeholders}) AND kind = ? AND source_id = ? ORDER BY project_root = ? DESC LIMIT 1",
                (*aliases, kind, source_id, root),
            ).fetchone()
            if existing:
                root, record_id = existing
            else:
                record_id = hashlib.sha256(json.dumps([root, kind, source_id]).encode()).hexdigest()
            conn.execute("""
                INSERT INTO learning_records
                    (record_id, project_root, kind, source_id, title, content, payload_json, evidence_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_root, kind, source_id) DO UPDATE SET
                    title=excluded.title, content=excluded.content, payload_json=excluded.payload_json,
                    evidence_json=excluded.evidence_json, updated_at=excluded.updated_at
                WHERE learning_records.title != excluded.title OR learning_records.content != excluded.content
                    OR learning_records.payload_json != excluded.payload_json OR learning_records.evidence_json != excluded.evidence_json
            """, (record_id, root, kind, source_id, title, content, payload_json, evidence_json, now, now))
        return record_id

    def search_learning(self, project_root: str, query: str = "", kind: str = "", limit: int = 10,
                        include_pages: bool = True) -> dict[str, Any]:
        """Literal-token full-text search, always confined to one canonical root.

        The KB holds two disjoint FTS indexes:

          * ``learning_fts``  — dream reports and advice (machine record IDs)
          * ``pages_fts``     — wiki pages, which carry the actual substance

        Dream records store only counts ("Processed 208; new patterns 0"), so a
        search over learning_fts alone cannot answer "what happened with refunds"
        — the word never appears. ``include_pages`` unions the wiki side in, which
        makes a project's accumulated knowledge reachable from one command.
        """
        root = self._learning_root(project_root)
        if not isinstance(query, str) or len(query) > 2000 or kind not in {"", "page", *LEARNING_RECORD_KINDS}:
            raise ValueError("Invalid learning search query or kind")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("limit must be an integer from 1 to 50")
        terms = re.findall(r"\w+", query, flags=re.UNICODE)[:12]
        if query.strip() and not terms:
            return {"project_root": root, "records": [], "count": 0}

        # A `page` kind is served entirely by the wiki index.
        want_pages = include_pages and kind in {"", "page"}
        want_learning = kind in {"", *LEARNING_RECORD_KINDS}

        records: list[dict[str, Any]] = []

        if want_learning:
            aliases = project_root_aliases(root)
            where = [f"r.project_root IN ({','.join('?' for _ in aliases)})"]
            args: list[Any] = list(aliases)
            join = ""
            if terms:
                join = "JOIN learning_fts ON learning_fts.rowid = r.id"
                where.append("learning_fts MATCH ?")
                args.append(" AND ".join('"' + term + '"' for term in terms))
            if kind:
                where.append("r.kind = ?")
                args.append(kind)
            args.append(limit)
            with closing(self._get_conn()) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(f"""
                    SELECT r.record_id, r.kind, r.title, r.content, r.payload_json, r.evidence_json,
                           r.created_at, r.updated_at, f.outcome, f.evidence AS feedback_evidence
                    FROM learning_records r {join}
                    LEFT JOIN learning_feedback f ON f.record_id = r.record_id
                    WHERE {' AND '.join(where)}
                    ORDER BY {'learning_fts.rank,' if terms else ''} r.updated_at DESC, r.record_id LIMIT ?
                """, args).fetchall()
            for row in rows:
                record = dict(row)
                record["payload"] = json.loads(record.pop("payload_json"))
                record["evidence_ids"] = json.loads(record.pop("evidence_json"))
                records.append(record)

        if want_pages:
            records.extend(
                self._search_pages(root, terms, limit)
            )

        return {"project_root": root, "records": records[:limit], "count": len(records[:limit])}

    def _search_pages(self, root: str, terms: list[str], limit: int) -> list[dict[str, Any]]:
        """Wiki pages, scoped to this project.

        ``pages`` carries no project column — every page in this KB belongs to
        the workspace that owns the database — so scoping is by root equality
        against the caller's canonical root.
        """
        try:
            with closing(self._get_conn()) as conn:
                conn.row_factory = sqlite3.Row
                if terms:
                    match = " OR ".join('"' + term + '"' for term in terms)
                    rows = conn.execute("""
                        SELECT p.title, p.filename, p.size_bytes, p.created_at, p.updated_at,
                               snippet(pages_fts, 1, '', '', '...', 32) AS snippet
                        FROM pages_fts
                        JOIN pages p ON pages_fts.rowid = p.rowid
                        WHERE pages_fts MATCH ?
                        ORDER BY pages_fts.rank LIMIT ?
                    """, (match, limit)).fetchall()
                else:
                    rows = conn.execute("""
                        SELECT title, filename, size_bytes, created_at, updated_at, '' AS snippet
                        FROM pages ORDER BY updated_at DESC LIMIT ?
                    """, (limit,)).fetchall()
        except sqlite3.OperationalError:
            # Wiki index not present in this KB build — degrade quietly.
            return []
        out = []
        for row in rows:
            d = dict(row)
            d.update({
                "record_id": f"page:{d['filename']}",
                "kind": "page",
                "content": d.get("snippet") or d.get("title") or "",
                "payload": {"filename": d["filename"], "size_bytes": d["size_bytes"]},
                "evidence_ids": [],
                "project_root": root,
            })
            out.append(d)
        return out

    def _search_pages(self, root: str, terms: list[str], limit: int) -> list[dict[str, Any]]:
        """Wiki pages from ``pages_fts``, shaped like learning records.

        ``pages`` has no project column, so the wiki index is shared across every
        project in this KB. Results are narrowed to the caller's project by
        filename/title prefix: a page belongs to a project when its filename or
        title names that project (e.g. ``erawan-*``). Any page that names NO
        project is treated as workspace-general and kept — dropping it would
        hide legitimate cross-cutting notes.

        Without this filter a search for "voucher jobsheet" in Erawan returned a
        Vendor Portal page, which is a different product entirely.
        """
        try:
            with closing(self._get_conn()) as conn:
                conn.row_factory = sqlite3.Row
                if terms:
                    # OR, not AND: a multi-word query should still surface a page
                    # that discusses any of the terms (AND would return nothing
                    # for "refund discount" on a page that says only "refund").
                    match = " OR ".join('"' + term + '"' for term in terms)
                    rows = conn.execute("""
                        SELECT p.title, p.filename, p.size_bytes, p.created_at, p.updated_at,
                               snippet(pages_fts, 1, '', '', '...', 32) AS snippet
                        FROM pages_fts
                        JOIN pages p ON pages_fts.rowid = p.rowid
                        WHERE pages_fts MATCH ?
                        ORDER BY pages_fts.rank LIMIT ?
                    """, (match, limit * 4)).fetchall()
                else:
                    rows = conn.execute("""
                        SELECT title, filename, size_bytes, created_at, updated_at, '' AS snippet
                        FROM pages ORDER BY updated_at DESC LIMIT ?
                    """, (limit * 4,)).fetchall()
        except sqlite3.OperationalError:
            # Wiki tables absent in this KB build — degrade to learning-only.
            return []

        # Projects are known by more than one name: an Erawan page may be filed as
        # `erawan-qpos-*` while the repo folder is `Erawan-QSys`. Compare on a
        # stable FAMILY stem so both resolve to the same owner.
        FAMILY_STEMS = ("erawan", "jebat", "aland", "richkey", "cetak",
                        "wirasiber", "perkasa", "aether", "serambi", "skillpro",
                        "kenari", "tunas", "pilotbridge", "evolvepayboost",
                        "vendor", "vdts")
        needle_full = Path(root).name.lower()
        family = next((s for s in FAMILY_STEMS if s in needle_full), needle_full)

        # Attribution tokens: a page belongs to whoever its filename/title names.
        OWNERS = {s: s for s in FAMILY_STEMS}

        out = []
        for row in rows:
            d = dict(row)
            haystack = f"{d.get('filename', '')} {d.get('title', '')}".lower()
            owner = next((o for token, o in OWNERS.items() if token in haystack), None)
            if owner is not None and owner != family:
                continue  # explicitly another project's page
            d.update({
                "record_id": f"page:{d['filename']}",
                "kind": "page",
                "content": d.get("snippet") or d.get("title") or "",
                "payload": {"filename": d["filename"], "size_bytes": d["size_bytes"]},
                "evidence_ids": [],
                "project_root": root,
            })
            out.append(d)
            if len(out) >= limit:
                break
        return out

    def learning_feedback(self, project_root: str, record_id: str, outcome: str, evidence: str) -> dict[str, Any]:
        """Explicit reviewer feedback, not an inferred task-success probability."""
        root = self._learning_root(project_root)
        if outcome not in {"helpful", "unhelpful", "dismissed"}:
            raise ValueError("outcome must be helpful, unhelpful, or dismissed")
        if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 4000:
            raise ValueError("Feedback requires non-empty evidence of at most 4000 characters")
        aliases = project_root_aliases(root)
        placeholders = ",".join("?" for _ in aliases)
        with closing(self._get_conn()) as conn, conn:
            record = conn.execute(f"SELECT kind FROM learning_records WHERE record_id = ? AND project_root IN ({placeholders})", (record_id, *aliases)).fetchone()
            if record is None or record[0] != "advice":
                raise ValueError("Advice record not found in this project")
            conn.execute("""INSERT INTO learning_feedback(record_id, outcome, evidence, updated_at)
                VALUES (?, ?, ?, ?) ON CONFLICT(record_id) DO UPDATE SET
                outcome=excluded.outcome, evidence=excluded.evidence, updated_at=excluded.updated_at
            """, (record_id, outcome, evidence.strip(), time.time()))
        return {"record_id": record_id, "outcome": outcome, "project_root": root}

    def learning_status(self, project_root: str) -> dict[str, Any]:
        root = self._learning_root(project_root)
        aliases = project_root_aliases(root)
        placeholders = ",".join("?" for _ in aliases)
        with closing(self._get_conn()) as conn:
            counts = dict(conn.execute(f"SELECT kind, count(*) FROM learning_records WHERE project_root IN ({placeholders}) GROUP BY kind", aliases))
            feedback = dict(conn.execute(f"""SELECT f.outcome, count(*) FROM learning_feedback f
                JOIN learning_records r ON r.record_id=f.record_id WHERE r.project_root IN ({placeholders}) GROUP BY f.outcome""", aliases))
        return {"project_root": root, "database": str(self._db_path), "records_by_kind": counts,
                "feedback_counts": feedback, "feedback_basis": "explicit reviewer judgments, not measured task success"}

    def advice_feedback(self, project_root: str) -> dict[str, dict[str, str]]:
        """Feedback for advice, keyed both ways.

        ``by_record`` matches a specific decision record (feedback's primary key).
        ``by_title`` keys on the advice *class* (project + title), so an
        unhelpful/dismissed verdict survives a legitimate evidence-version
        re-mint: the record_id changes when the evidence snapshot changes, but
        the recommendation class does not.
        """
        root = self._learning_root(project_root)
        aliases = project_root_aliases(root)
        placeholders = ",".join("?" for _ in aliases)
        with closing(self._get_conn()) as conn:
            rows = conn.execute(f"""SELECT f.record_id, f.outcome, r.title FROM learning_feedback f
                JOIN learning_records r ON r.record_id=f.record_id WHERE r.project_root IN ({placeholders})""", aliases).fetchall()
        by_record = {record_id: outcome for record_id, outcome, _ in rows}
        by_title = {title: outcome for _, outcome, title in rows}
        return {"by_record": by_record, "by_title": by_title}