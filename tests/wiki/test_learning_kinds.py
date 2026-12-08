"""learning_records kind set + CHECK migration (WikiStore)."""

import os
import sqlite3
from pathlib import Path


from jebat.features.wiki.wiki_core import LEARNING_KIND_CHECK_SQL, LEARNING_RECORD_KINDS, WikiStore

import pytest

pytestmark = pytest.mark.unit


def _store(tmp) -> WikiStore:
    return WikiStore(wiki_dir=Path(tmp) / "wiki")


def test_kind_set_is_the_single_source_of_truth() -> None:
    assert LEARNING_RECORD_KINDS == ("dream", "advice", "session_report")
    # The CHECK must mention every kind, or the migration detector (which reads
    # the same string out of sqlite_master) would loop forever on a fresh DB.
    for kind in LEARNING_RECORD_KINDS:
        assert f"'{kind}'" in LEARNING_KIND_CHECK_SQL


def test_fresh_db_accepts_every_kind(tmp_path) -> None:
    store = WikiStore(wiki_dir=tmp_path / "wiki")
    for kind in LEARNING_RECORD_KINDS:
        rid = store.record_learning(str(tmp_path), kind, f"src-{kind}", f"T {kind}", "body", {}, [])
        assert rid
    kinds = {r["kind"] for r in store.search_learning(str(tmp_path), "body")["records"]}
    assert kinds == set(LEARNING_RECORD_KINDS)


def test_session_report_is_searchable_by_kind(tmp_path) -> None:
    store = WikiStore(wiki_dir=tmp_path / "wiki")
    store.record_learning(str(tmp_path), "session_report", "2026-12-08", "Session 2026-12-08", "paystart 400 burst", {}, [])
    store.record_learning(str(tmp_path), "dream", "251", "Dream 251", "unrelated", {}, [])

    hits = store.search_learning(str(tmp_path), "paystart", kind="session_report")["records"]
    assert [h["kind"] for h in hits] == ["session_report"]
    assert store.search_learning(str(tmp_path), "", kind="session_report")["count"] == 1
    assert store.search_learning(str(tmp_path), "", kind="dream")["count"] == 1


def test_unknown_kind_is_rejected_with_the_set_in_the_message(tmp_path) -> None:
    store = WikiStore(wiki_dir=tmp_path / "wiki")
    with pytest.raises(ValueError, match="session_report"):
        store.record_learning(str(tmp_path), "vibes", "s", "t", "c", {}, [])


def _make_old_shape_db(db_path, root: str) -> None:
    """A learning_records table exactly as created before session_report existed."""
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE pages (
            title TEXT PRIMARY KEY, filename TEXT NOT NULL UNIQUE,
            content TEXT NOT NULL DEFAULT '', size_bytes INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE TABLE learning_records (
            id INTEGER PRIMARY KEY, record_id TEXT NOT NULL UNIQUE,
            project_root TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('dream', 'advice')),
            source_id TEXT NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL,
            payload_json TEXT NOT NULL, evidence_json TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL,
            UNIQUE(project_root, kind, source_id)
        );
        CREATE INDEX learning_records_scope ON learning_records(project_root, kind, updated_at DESC);
        CREATE VIRTUAL TABLE learning_fts USING fts5(title, content, content='learning_records', content_rowid='id');
        CREATE TRIGGER learning_ai AFTER INSERT ON learning_records BEGIN
            INSERT INTO learning_fts(rowid, title, content) VALUES(new.id, new.title, new.content);
        END;
        """
    )
    # project_root must be the canonical root search_learning filters on.
    conn.execute("INSERT INTO learning_records VALUES (1,'r1',?,'dream','250','Dream 250','pre-migration dream body','{}','[]',1.0,1.0)", (root,))
    conn.execute("INSERT INTO learning_records VALUES (2,'r2',?,'advice','a1','Advice a1','pre-migration advice body','{}','[]',1.0,1.0)", (root,))
    conn.commit()
    conn.close()


def test_existing_old_shape_db_is_migrated_in_place(tmp_path) -> None:
    wiki_dir = tmp_path / "wiki"
    (wiki_dir / "pages").mkdir(parents=True)
    _make_old_shape_db(wiki_dir / "index.db", str(tmp_path))

    # Opening the store is what triggers _init_db -> _migrate_learning_kinds.
    store = WikiStore(wiki_dir=wiki_dir)

    # 1. the CHECK is now the current shape
    conn = sqlite3.connect(str(wiki_dir / "index.db"))
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='learning_records'").fetchone()[0]
    conn.close()
    assert "'session_report'" in sql

    # 2. every pre-migration row survived with its id and content
    rows = store.search_learning(str(tmp_path), "")["records"]
    assert {r["record_id"] for r in rows} == {"r1", "r2"}
    assert {r["kind"] for r in rows} == {"dream", "advice"}

    # 3. FTS was rebuilt over the copied rows — the old bodies are findable
    assert store.search_learning(str(tmp_path), "pre-migration")["count"] == 2

    # 4. the new kind is accepted on the migrated table
    store.record_learning(str(tmp_path), "session_report", "2026-12-08", "Session", "migrated-in report", {}, [])
    assert store.search_learning(str(tmp_path), "", kind="session_report")["count"] == 1

    # 5. the scope index survived the rebuild
    conn = sqlite3.connect(str(wiki_dir / "index.db"))
    idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='learning_records'")}
    conn.close()
    assert "learning_records_scope" in idx


def test_migration_is_idempotent(tmp_path) -> None:
    wiki_dir = tmp_path / "wiki"
    (wiki_dir / "pages").mkdir(parents=True)
    _make_old_shape_db(wiki_dir / "index.db", str(tmp_path))
    WikiStore(wiki_dir=wiki_dir)
    conn = sqlite3.connect(str(wiki_dir / "index.db"))
    before = conn.execute("SELECT count(*), sum(id) FROM learning_records").fetchone()
    sql_before = conn.execute("SELECT sql FROM sqlite_master WHERE name='learning_records'").fetchone()[0]
    conn.close()
    # second open must be a no-op: same rows, same ids, same DDL, no stray _old
    WikiStore(wiki_dir=wiki_dir)
    conn = sqlite3.connect(str(wiki_dir / "index.db"))
    after = conn.execute("SELECT count(*), sum(id) FROM learning_records").fetchone()
    sql_after = conn.execute("SELECT sql FROM sqlite_master WHERE name='learning_records'").fetchone()[0]
    leftovers = conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'learning_records_old%'").fetchall()
    conn.close()
    assert before == after
    assert sql_before == sql_after
    assert leftovers == []


def test_feedback_rows_survive_the_migration(tmp_path) -> None:
    """learning_feedback FKs learning_records; the rebuild must not orphan them."""
    wiki_dir = tmp_path / "wiki"
    (wiki_dir / "pages").mkdir(parents=True)
    _make_old_shape_db(wiki_dir / "index.db", str(tmp_path))
    conn = sqlite3.connect(str(wiki_dir / "index.db"))
    conn.executescript(
        """
        CREATE TABLE learning_feedback (
            record_id TEXT PRIMARY KEY REFERENCES learning_records(record_id) ON DELETE CASCADE,
            outcome TEXT NOT NULL CHECK(outcome IN ('helpful', 'unhelpful', 'dismissed')),
            evidence TEXT NOT NULL, updated_at REAL NOT NULL
        );
        INSERT INTO learning_feedback VALUES ('r1', 'helpful', 'checked', 1.0);
        """
    )
    conn.commit()
    conn.close()

    WikiStore(wiki_dir=wiki_dir)
    conn = sqlite3.connect(str(wiki_dir / "index.db"))
    conn.execute("PRAGMA foreign_keys=ON")
    fb = conn.execute("SELECT record_id, outcome FROM learning_feedback").fetchall()
    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    conn.close()
    assert fb == [("r1", "helpful")]
    assert fk == []
