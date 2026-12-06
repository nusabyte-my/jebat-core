"""Wave 2 SEO tools: normalized issues, fingerprints, baseline diffs, bounded crawl."""

import asyncio

import pytest

from jebat.tools import TOOL_REGISTRY
import jebat.tools.seo_tools as seo

pytestmark = pytest.mark.unit

GOOD = """<html lang="en"><head><title>A ten-to-sixty char title about keyword testing</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="description" content="{desc}">
<link rel="canonical" href="https://x.test/page">
<meta property="og:title" content="t"><meta property="og:description" content="d">
<meta property="og:image" content="i"><meta name="twitter:card" content="summary">
<script type="application/ld+json">{{"@type": "Article"}}</script></head>
<body><h1>Heading with keyword</h1><h2>Sub</h2><p>{body}</p><a href="/a">a</a><a href="/b">b</a>
<a href="/c">c</a></body></html>"""


def _good(desc="A description long enough to pass the meta description length check on its own"):
    return GOOD.format(desc=desc, body="word " * 320)


def test_issues_are_normalized_and_fingerprinted() -> None:
    page = seo._parse_page("<title>Hi</title><h1>Hi</h1><script type=\"application/ld+json\">{bad</script>")
    checks = seo._run_checks(page)
    issues = seo._issues(checks)
    codes = [i["code"] for i in issues]
    assert "structured_data_valid" in codes
    assert all(i["severity"] in ("warn", "fail") for i in issues)
    fp1 = seo._fingerprint("https://x.test/", issues)
    fp2 = seo._fingerprint("https://x.test/", list(reversed(issues)))
    assert fp1 == fp2  # order does not matter
    assert fp1 != seo._fingerprint("https://y.test/", issues)


def test_good_page_scores_high_and_has_few_issues() -> None:
    result = asyncio.run(seo.seo_audit(_good(), target_keyword="keyword"))
    assert result["score"] >= 80
    assert "fingerprint" in result and isinstance(result["issues"], list)
    assert all(i["code"] for i in result["issues"])


def test_url_audit_baseline_diff(monkeypatch) -> None:
    seo._BASELINES.clear()

    class Resp:
        status_code = 200
        headers = {"content-type": "text/html"}
        text = _good()
        content = text.encode()
        history: list = []

        class URL:
            scheme, netloc = "https", "x.test"

            def __str__(self):
                return "https://x.test/page"

        url = URL()

        class Elapsed:
            def total_seconds(self):
                return 0.01

        elapsed = Elapsed()

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    async def fake_get(client, url, headers=None):
        return Resp()

    monkeypatch.setattr("httpx.AsyncClient", lambda **k: Client())
    monkeypatch.setattr("jebat.features.security.outbound.get_validated", fake_get)

    first = asyncio.run(seo.seo_url_audit("https://x.test/page"))
    assert first["status"] == "ok" and first["change_since_last_run"] is None
    second = asyncio.run(seo.seo_url_audit("https://x.test/page"))
    change = second["change_since_last_run"]
    assert change is not None
    assert change["new"] == [] and change["fixed"] == []
    assert change["still"] == sorted(i["code"] for i in second["issues"])


def test_crawl_is_bounded_and_robots_aware(monkeypatch) -> None:
    host = "https://x.test"

    class Resp:
        def __init__(self, url, html):
            self.status_code = 200
            self.headers = {"content-type": "text/html"}
            self.text = html
            self.url = url

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    async def fake_get(client, url, headers=None):
        if url.endswith("/robots.txt"):
            return Resp(url, "Disallow: /private")
        if url.endswith("/private"):
            raise AssertionError("crawled a disallowed path")
        n = len(url.rsplit("/", 1)[-1]) if url.rstrip("/").count("/") > 3 else 0
        body = _good() + f'<a href="/page{n + 1}">next</a><a href="/private">no</a>'
        return Resp(url, body)

    monkeypatch.setattr("httpx.AsyncClient", lambda **k: Client())
    monkeypatch.setattr("jebat.features.security.outbound.get_validated", fake_get)

    out = asyncio.run(seo.seo_crawl(host + "/page0", max_pages=3, max_depth=3))
    assert out["status"] == "ok"
    assert out["crawled"] <= 3  # the page budget is never exceeded
    # /private is linked but disallowed by robots.txt, so it may only be reported, never fetched.
    assert all("/private" not in p["url"] for p in out["pages"])
    assert out["issue_totals"]

    # With the budget left, a disallowed link is queued and then refused -- and counted.
    out = asyncio.run(seo.seo_crawl(host + "/page0", max_pages=50, max_depth=1))
    assert any(u.endswith("/private") for u in out["robots_disallowed"])


def _fake_site(monkeypatch):
    from tests.test_seo_wave2 import _good

    class Resp:
        def __init__(self, url, html):
            self.status_code = 200
            self.headers = {"content-type": "text/html"}
            self.text = html
            self.url = url

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    async def fake_get(client, url, headers=None):
        if url.endswith("/robots.txt"):
            return Resp(url, "")
        return Resp(url, _good())

    monkeypatch.setattr("httpx.AsyncClient", lambda **k: Client())
    monkeypatch.setattr("jebat.features.security.outbound.get_validated", fake_get)


def test_report_markdown_and_json(monkeypatch) -> None:
    _fake_site(monkeypatch)
    md = asyncio.run(seo.seo_report("https://x.test/", max_pages=2, format="markdown"))
    assert md["status"] == "ok"
    assert md["body"].startswith("# SEO report")
    assert md["summary"]["pages_crawled"] <= 2
    assert md["summary"]["crawl_fingerprint"]
    js = asyncio.run(seo.seo_report("https://x.test/", max_pages=1, format="json"))
    assert js["status"] == "ok" and isinstance(js["priorities"], list)
    for entry in js["priorities"]:
        assert entry["severity"] in ("fail", "warn")


def test_gsc_without_credentials_is_unavailable(monkeypatch) -> None:
    monkeypatch.delenv("JEBAT_GSC_TOKEN", raising=False)
    monkeypatch.delenv("JEBAT_GSC_CREDENTIALS", raising=False)
    out = asyncio.run(seo.seo_gsc("https://x.test/"))
    assert out["status"] == "unavailable"
    assert "JEBAT_GSC_TOKEN" in out["error"]


def test_gsc_with_token_and_fake_api(monkeypatch) -> None:
    monkeypatch.setenv("JEBAT_GSC_TOKEN", "test-token")

    class Resp:
        status_code = 200

        def json(self):
            return {"rows": [{"keys": ["hello"], "clicks": 3, "impressions": 9, "ctr": 0.33, "position": 4.0}]}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            assert headers["Authorization"] == "Bearer test-token"
            assert json["dimensions"] == ["query"]
            return Resp()

    monkeypatch.setattr("httpx.AsyncClient", lambda **k: Client())
    out = asyncio.run(seo.seo_gsc("https://x.test/", row_limit=5))
    assert out["status"] == "ok"
    assert out["rows"][0]["clicks"] == 3 and out["totals"]["impressions"] == 9
