"""Tests for scripts/gen_news.py: the generated news pages, offline and deterministic."""

import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("gen_news", ROOT / "scripts" / "gen_news.py")


@pytest.fixture()
def gen(tmp_path, monkeypatch):
    module = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(module)
    feed = {
        "updated": "2026-12-06T10:00:00+00:00",
        "news": [{"title": "A story", "date": "2026-12-05", "source": "Wire", "summary": "s",
                  "quote": "q", "url": "https://x.test/a"}],
        "ai": [], "tools": [], "ideas": [], "hands_on": [],
        "cve": [{"id": "CVE-2026-1", "product": "Thing", "added": "2026-12-04", "desc": "d", "name": "n"}],
    }
    monkeypatch.setattr(module, "FEED", tmp_path / "news.json")
    (tmp_path / "news.json").write_text(json.dumps(feed))
    monkeypatch.setattr(module, "OUT", tmp_path / "news")
    return module


def test_generates_index_entries_and_feed(gen) -> None:
    assert gen.main() == 0
    out = gen.OUT
    assert (out / "index.html").exists() and (out / "feed.xml").exists()
    entry = out / "news" / "a-story.html"
    assert entry.exists()
    text = entry.read_text()
    assert "A story" in text and 'rel="canonical"' in text
    index = (out / "index.html").read_text()
    # The lane chips are real pages now, not ?lane=x links a static page ignores.
    assert "CVE-2026-1" in index and 'href="cve/index.html"' in index
    assert (out / "cve" / "index.html").exists()
    rss = (out / "feed.xml").read_text()
    assert rss.startswith("<?xml") and "<item>" in rss and "CVE-2026-1" not in rss  # CVEs stay off the feed


def test_regeneration_is_deterministic(gen) -> None:
    gen.main()
    first = (gen.OUT / "index.html").read_text()
    gen.main()
    assert (gen.OUT / "index.html").read_text() == first


def test_lane_filter_and_escaping(gen) -> None:
    gen.main()
    filtered = gen.index_page(json.loads((gen.OUT.parent / "news.json").read_text()), lane_filter="ai")
    assert "Nothing in this lane yet." in filtered
    assert "&lt;script&gt;" in gen.esc("<script>")
    assert gen.slug("Hello, World!", "x") == "hello-world"
