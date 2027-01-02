"""Site SEO/AEO invariants that a build must not silently break.

Checks the generated artefacts (run `python scripts/site/build.py` first if the
source changed): sitemap covers the pages, robots allows the AI crawlers and
declares both sitemaps, llms.txt carries the package version (no placeholder),
every page's JSON-LD parses, and the retired landing variants stay 301-only.
"""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)

REQUIRED_PAGES = [
    "index.html", "docs.html", "install.html", "harness.html", "proof.html",
    "about.html", "changelog.html", "news/index.html",
    "legal/index.html", "legal/license.html",
    "vs/claude-code.html", "vs/codex-cli.html", "vs/aider.html",
    "learn/mcp-approval-gate.html", "learn/hash-chained-audit-log.html",
    "use/pentest-approval-queue.html",
]


def _ld_blocks(path: Path):
    html = path.read_text()
    return re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)


@pytest.mark.parametrize("rel", REQUIRED_PAGES)
def test_page_exists_and_jsonld_parses(rel):
    p = ROOT / rel
    assert p.exists(), f"{rel} missing — run python scripts/site/build.py"
    for block in _ld_blocks(p):
        json.loads(block)


def test_home_jsonld_types():
    types = []
    for block in _ld_blocks(ROOT / "index.html"):
        for node in json.loads(block).get("@graph", []):
            types.append(node["@type"])
    for want in ("WebSite", "Organization", "SoftwareApplication", "FAQPage"):
        assert want in types, want
    assert types.count("HowTo") >= 2


def test_sitemap_covers_every_required_page():
    sm = (ROOT / "sitemap.xml").read_text()
    locs = re.findall(r"<loc>([^<]+)</loc>", sm)
    assert len(locs) >= 25, len(locs)
    for rel in REQUIRED_PAGES:
        if rel == "docs.html":
            assert "https://jebat.online/docs" in locs
        elif rel == "index.html":
            assert "https://jebat.online/" in locs
        elif rel == "news/index.html":
            assert "https://jebat.online/news/" in locs
        elif rel == "legal/index.html":
            assert "https://jebat.online/legal/" in locs
        else:
            assert f"https://jebat.online/{rel}" in locs, rel


def test_robots_and_llms():
    robots = (ROOT / "robots.txt").read_text()
    assert "https://jebat.online/sitemap.xml" in robots
    assert "https://jebat.online/news/sitemap.xml" in robots
    for bot in ("GPTBot", "ClaudeBot", "PerplexityBot", "Google-Extended"):
        assert bot in robots, bot
    llms = (ROOT / "llms.txt").read_text()
    assert "{VERSION}" not in llms, "llms.txt still has an unstamped {VERSION} placeholder"
    assert f"Version {VERSION}" in llms


def test_news_pages_have_jsonld():
    for rel in ("news/index.html", "news/news/index.html"):
        html = (ROOT / rel).read_text()
        assert "application/ld+json" in html, rel
        assert "ItemList" in html or "CollectionPage" in html, rel


def test_retired_landing_variants_removed():
    for rel in ("PITCH_DECK.html", "v3.html", "v3/index.html", "landing/index.html"):
        assert not (ROOT / rel).exists(), f"{rel} should be removed (301 on the edge)"
