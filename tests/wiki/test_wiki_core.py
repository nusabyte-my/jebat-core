"""Test wiki / knowledge base."""

import os
import tempfile
from pathlib import Path

from jebat.features.wiki.wiki_core import WikiStore

import pytest

pytestmark = pytest.mark.unit


def test_create_and_read_page() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        result = wiki.create_page("test-page", "Hello world content")
        assert result.get("created") is True

        read = wiki.read_page("test-page")
        assert read["title"] == "test-page"
        assert "Hello world" in read["content"]


def test_create_duplicate_errors() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        wiki.create_page("dupe", "first")
        result = wiki.create_page("dupe", "second")
        assert "error" in result
        assert "already exists" in result["error"]


def test_update_page_preserves_data() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        wiki.create_page("updatable", "original content")
        wiki.update_page("updatable", "updated content")

        read = wiki.read_page("updatable")
        assert read["content"] == "updated content"


def test_delete_page() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        wiki.create_page("deletable", "content")
        result = wiki.delete_page("deletable")
        assert result.get("deleted") is True

        read = wiki.read_page("deletable")
        assert "error" in read


def test_list_pages() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        wiki.create_page("alpha", "first")
        wiki.create_page("beta", "second")
        wiki.create_page("gamma", "third")

        result = wiki.list_pages()
        assert result["count"] == 3
        titles = [p["title"] for p in result["pages"]]
        assert "alpha" in titles
        assert "beta" in titles

        # Prefix filter
        result_a = wiki.list_pages(prefix="a")
        assert result_a["count"] == 1


def test_search_finds_page_by_content() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        wiki.create_page("api-docs", "The REST API uses JWT tokens for authentication")
        wiki.create_page("deploy", "Deploy using Docker compose on Ubuntu server")

        result = wiki.search("JWT authentication")
        assert result["count"] >= 1
        assert any("JWT" in m["snippet"] for m in result["matches"])


def test_search_returns_empty_no_match() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        wiki.create_page("x", "plain text")
        result = wiki.search("nonexistent_xyz")
        assert result["count"] == 0


def test_read_nonexistent_page_error() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        result = wiki.read_page("does-not-exist")
        assert "error" in result


def test_get_stats() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        wiki.create_page("a", "content a")
        wiki.create_page("b", "content b")

        stats = wiki.get_stats()
        assert stats["page_count"] == 2
        assert stats["total_size_bytes"] > 0
        assert stats["last_updated"]["title"] in ("a", "b")


# ── Index drift: pages written outside the index ─────────────────────────────
# `jebat.features.wiki.wiki` (the tool surface the MCP server loads) writes
# `pages/*.md` directly and never touches index.db, so FTS5 — and therefore
# `inject_wiki_rag` — could not see those pages. On the live store that meant 20
# page files and 3 index rows.


def _write_page_file(wiki_dir: str, slug: str, text: str) -> Path:
    """Write a page the way wiki.py does: straight to disk, bypassing the DB."""
    pages = Path(wiki_dir) / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    path = pages / f"{slug}.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_reindex_adopts_pages_written_outside_the_index() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki_dir = os.path.join(tmp, "wiki")
        WikiStore(wiki_dir=wiki_dir)  # create the database
        _write_page_file(
            wiki_dir,
            "erawan-qpos-operational-invariants",
            "# Wiki: Erawan QPOS Operational Invariants\n"
            "**Tags**: erawan-qsys, invariants\n"
            "**Updated**: 2026-09-23\n\n"
            "Group checkout uses a running number.\n",
        )

        wiki = WikiStore(wiki_dir=wiki_dir)

        assert wiki.get_stats()["page_count"] == 1
        assert wiki.search("running number")["count"] == 1
        read = wiki.read_page("Erawan QPOS Operational Invariants")
        assert read["content"].startswith("# Wiki: Erawan QPOS")


def test_reindex_falls_back_to_the_first_markdown_heading() -> None:
    """Pages without the `# Wiki:` header still get a real title, not a slug."""
    with tempfile.TemporaryDirectory() as tmp:
        wiki_dir = os.path.join(tmp, "wiki")
        WikiStore(wiki_dir=wiki_dir)
        _write_page_file(
            wiki_dir,
            "erawan-qsys-2026-09-28-session",
            "# Erawan-QSys — 2026-09-28 Session\n\n## Gantt Timeline Overhaul\n",
        )

        wiki = WikiStore(wiki_dir=wiki_dir)

        titles = [p["title"] for p in wiki.list_pages()["pages"]]
        assert titles == ["Erawan-QSys — 2026-09-28 Session"]


def test_reindex_is_idempotent() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki_dir = os.path.join(tmp, "wiki")
        WikiStore(wiki_dir=wiki_dir)
        _write_page_file(wiki_dir, "once", "# Wiki: Once\n\nbody\n")

        assert WikiStore(wiki_dir=wiki_dir).get_stats()["page_count"] == 1
        assert WikiStore(wiki_dir=wiki_dir).get_stats()["page_count"] == 1


def test_reindex_does_not_resurrect_soft_deleted_page() -> None:
    """`delete_page` keeps the .md file, so adoption needs the tombstone."""
    with tempfile.TemporaryDirectory() as tmp:
        wiki_dir = os.path.join(tmp, "wiki")
        wiki = WikiStore(wiki_dir=wiki_dir)
        wiki.create_page("doomed", "secret content")
        wiki.delete_page("doomed")
        # Soft delete: the file is deliberately left on disk.
        assert (Path(wiki_dir) / "pages" / "doomed.md").exists()

        reopened = WikiStore(wiki_dir=wiki_dir)

        assert reopened.get_stats()["page_count"] == 0
        assert "error" in reopened.read_page("doomed")
        assert reopened.search("secret")["count"] == 0


def test_recreating_a_soft_deleted_page_indexes_it_again() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        wiki_dir = os.path.join(tmp, "wiki")
        wiki = WikiStore(wiki_dir=wiki_dir)
        wiki.create_page("phoenix", "first")
        wiki.delete_page("phoenix")
        wiki.create_page("phoenix", "second")

        reopened = WikiStore(wiki_dir=wiki_dir)

        assert reopened.get_stats()["page_count"] == 1
        assert reopened.read_page("phoenix")["content"] == "second"


def test_record_learning_is_idempotent_for_same_source() -> None:
    """Same (project, kind, source_id) updates in place instead of minting a row."""
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        payload = {"action": "revalidate_sources", "evidence_count": 5}
        rid1 = wiki.record_learning(r"D:\proj", "advice", "src-1", "Revalidate stale evidence",
                                    "Revalidate stale evidence", payload, ["m1"])
        # evidence_count moved 5 -> 635 (the historic dup driver); source_id unchanged
        rid2 = wiki.record_learning(r"D:\proj", "advice", "src-1", "Revalidate stale evidence",
                                    "Revalidate stale evidence", {**payload, "evidence_count": 635}, ["m1"])
        assert rid1 == rid2
        records = wiki.search_learning(r"D:\proj", "revalidate", kind="advice")["records"]
        assert len(records) == 1
        assert records[0]["payload"]["evidence_count"] == 635


def test_record_learning_distinguishes_different_evidence_versions() -> None:
    """A genuinely different evidence snapshot is a distinct decision record."""
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        wiki.record_learning(r"D:\proj", "advice", "src-a", "Revalidate stale evidence",
                             "Revalidate stale evidence", {}, ["m1", "m2"])
        wiki.record_learning(r"D:\proj", "advice", "src-b", "Revalidate stale evidence",
                             "Revalidate stale evidence", {}, ["m1", "m3"])
        records = wiki.search_learning(r"D:\proj", "revalidate", kind="advice")["records"]
        assert len(records) == 2
        assert len({r["record_id"] for r in records}) == 2


def test_feedback_survives_evidence_version_remint() -> None:
    """A verdict binds to the advice class, not just one evidence-version record."""
    with tempfile.TemporaryDirectory() as tmp:
        wiki = WikiStore(wiki_dir=os.path.join(tmp, "wiki"))
        rid1 = wiki.record_learning(r"D:\proj", "advice", "src-a", "Revalidate stale evidence",
                                    "Revalidate stale evidence", {}, ["m1"])
        wiki.learning_feedback(r"D:\proj", rid1, "dismissed", "Reviewer dismissed this class of advice.")

        # New evidence version mints a new record_id for the same advice class.
        rid2 = wiki.record_learning(r"D:\proj", "advice", "src-b", "Revalidate stale evidence",
                                    "Revalidate stale evidence", {}, ["m1", "m2"])
        assert rid2 != rid1

        feedback = wiki.advice_feedback(r"D:\proj")
        assert feedback["by_record"][rid1] == "dismissed"
        assert feedback["by_title"]["Revalidate stale evidence"] == "dismissed"

def test_lint_flags_orphans_broken_links_and_stale_pages(tmp_path, monkeypatch):
    from jebat.features.wiki.wiki_core import WikiStore

    store = WikiStore(wiki_dir=tmp_path / "wiki")
    store.create_page("Hub", "Links to [[Spoke]] and [[Nowhere]]")
    store.create_page("Spoke", "Points back at [[Hub]]")
    store.create_page("Island", "Nothing links here, and it links nowhere")

    out = store.lint(stale_days=0)

    assert out["pages"] == 3
    orphan_titles = {o["title"] for o in out["orphans"]}
    assert "Island" in orphan_titles
    assert "Hub" not in orphan_titles and "Spoke" not in orphan_titles
    assert {"source": "Hub", "target": "Nowhere"} in out["broken_links"]
    assert len(out["stale"]) == 3
    assert out["counts"] == {"orphans": len(out["orphans"]), "broken_links": 1, "stale": 3}


def test_lint_rejects_a_bad_threshold(tmp_path):
    import pytest
    from jebat.features.wiki.wiki_core import WikiStore

    store = WikiStore(wiki_dir=tmp_path / "wiki")
    with pytest.raises(ValueError):
        store.lint(stale_days=-1)
    with pytest.raises(ValueError):
        store.lint(stale_days=True)
