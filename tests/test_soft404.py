"""Soft-404 detection: a catch-all host must not report every path as found.

Run: python -m pytest tests/test_soft404.py -q
"""

from __future__ import annotations

import asyncio
import http.server
import os
import threading

import pytest

from jebat.features.pentest import soft404

SPA_PAGE = ("<!doctype html><html><head><title>App</title></head>"
            "<body><div id=app></div><script src=/assets/x.js></script></body></html>")


@pytest.fixture(autouse=True)
def _need_discovery_tool():
    """pentest_dir_enum shells out to feroxbuster or ffuf; these tests must not
    fail just because neither is on PATH. Where they are installed the scan
    runs for real; where they are not, skip instead of asserting on an empty
    result the tool never produced."""
    import shutil

    if not (shutil.which("feroxbuster") or shutil.which("ffuf")):
        pytest.skip("feroxbuster/ffuf not installed")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Isolate the scope store so no real signed scope is consulted."""
    from jebat.features.security import scope as sc

    monkeypatch.setattr(sc, "scopes_dir", lambda: tmp_path / "scopes")
    monkeypatch.setattr(sc, "SCOPE_KEY", tmp_path / "signing.key")
    return tmp_path


def _server(routes: dict[str, tuple[int, str]], catch_all: tuple[int, str] | None = None):
    """Serve [routes]; anything else gets [catch_all] or a real 404."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path in routes:
                status, body = routes[self.path]
            elif catch_all is not None:
                status, body = catch_all
            else:
                status, body = 404, "not found"
            payload = body.encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


# --- pure logic -----------------------------------------------------------


def test_normalize_strips_per_request_noise():
    a = '<div data-id="550e8400-e29b-41d4-a716-446655440000" ts="1797955679000">x</div>'
    b = '<div data-id="11111111-2222-3333-4444-555555555555" ts="1797955999000">x</div>'
    assert soft404.normalize(a) == soft404.normalize(b)
    assert soft404.normalize("<a>1</a>") != soft404.normalize("<b>2</b>")


def test_title_of():
    assert soft404.title_of("<html><title> App  Page </title></html>") == "app page"
    assert soft404.title_of("<html>no title</html>") == ""


def test_is_distinct_rejects_same_status_and_size():
    base = soft404.Baseline(statuses={200}, sizes={len(SPA_PAGE)}, titles={"app"}, probes=4)
    ok, why = soft404.is_distinct(200, SPA_PAGE, base)
    assert ok is False and why


def test_is_distinct_accepts_a_real_page():
    base = soft404.Baseline(statuses={200}, sizes={len(SPA_PAGE)}, titles={"app"}, probes=4)
    ok, why = soft404.is_distinct(200, "<html><title>Admin</title>" + "x" * 900, base)
    assert ok is True and why == ""


def test_is_distinct_always_rejects_404():
    ok, why = soft404.is_distinct(404, "nope", soft404.Baseline())
    assert ok is False and why == "status-404"


def test_empty_baseline_accepts_everything_but_404():
    ok, _ = soft404.is_distinct(200, SPA_PAGE, soft404.Baseline())
    assert ok is True


# --- against a real server ------------------------------------------------


def test_baseline_detects_catch_all_spa():
    httpd, url = _server({"/real": (200, "<html><title>Real</title>real page</html>")},
                         catch_all=(200, SPA_PAGE))
    try:
        base = soft404.baseline(url)
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert base.catch_all is True
    assert base.statuses == {200}
    assert len(base.sizes) == 1


def test_baseline_reports_no_catch_all_on_strict_404():
    httpd, url = _server({"/real": (200, "<html>real</html>")})
    try:
        base = soft404.baseline(url)
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert base.catch_all is False
    assert 404 in base.statuses


def test_baseline_consistent_403_is_not_a_catch_all():
    """An auth wall that 403s every path is a real distinction, not a catch-all."""
    httpd, url = _server({}, catch_all=(403, "forbidden"))
    try:
        base = soft404.baseline(url)
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert base.statuses == {403}
    assert base.catch_all is False


def test_catch_all_host_hides_real_paths_from_status_alone():
    """The regression: status 200 everywhere, so only body comparison works."""
    httpd, url = _server({"/admin": (200, "<html><title>Admin</title>" + "a" * 5000)},
                         catch_all=(200, SPA_PAGE))
    try:
        base = soft404.baseline(url)
        fake_status, fake_body = soft404.fetch(url + "/definitely-not-real")
        real_status, real_body = soft404.fetch(url + "/admin")
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert fake_status == real_status == 200          # identical status codes
    assert soft404.is_distinct(fake_status, fake_body, base)[0] is False
    assert soft404.is_distinct(real_status, real_body, base)[0] is True


# --- tool surface ---------------------------------------------------------


def test_pentest_catch_all_refuses_without_scope(home):
    from jebat.features.pentest import pentest_tools

    out = asyncio.run(pentest_tools.pentest_catch_all("https://example.com"))
    assert out["status"] == "refused"


def test_pentest_catch_all_tool_classifies_paths(home, monkeypatch):
    from jebat.features.pentest import pentest_tools

    monkeypatch.setattr(pentest_tools, "_gated", lambda *a, **k: None)
    monkeypatch.setattr(pentest_tools, "validate_outbound_url", lambda *a, **k: None)
    httpd, url = _server({"/admin": (200, "<html><title>Admin</title>" + "a" * 5000)},
                         catch_all=(200, SPA_PAGE))
    try:
        out = asyncio.run(pentest_tools.pentest_catch_all(url, paths=["admin", "ghost"]))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert out["catch_all"] is True
    by_path = {p["path"]: p for p in out["paths"]}
    assert by_path["admin"]["real"] is True
    assert by_path["ghost"]["real"] is False
    assert out["real_count"] == 1


# --- pentest_dir_enum against a catch-all SPA -----------------------------


def _spa_replica():
    """A SPA that answers 200 with its index for every unknown path."""
    return _server({"/api/health": (200, '{"ok":true}')}, catch_all=(200, SPA_PAGE))


def test_dir_enum_reports_only_real_paths_on_catch_all(home, monkeypatch, tmp_path):
    """Regression: a catch-all SPA must not report the whole wordlist."""
    from jebat.features.pentest import pentest_tools

    monkeypatch.setattr(pentest_tools, "_gated", lambda *a, **k: None)
    monkeypatch.setattr(pentest_tools, "validate_outbound_url", lambda *a, **k: None)
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("api\napi/health\nadmin\nlogin\nsecret\ndebug\n")
    httpd, url = _spa_replica()
    try:
        out = asyncio.run(pentest_tools.pentest_dir_enum(url, wordlist=str(wordlist)))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert out["baseline"]["catch_all"] is True
    found = [h["url"] for h in out["found"]]
    assert found == [url + "/api/health"], found
    assert out["raw_count"] > len(found)          # the rest were filtered, not missed
    assert out["filtered_count"] == out["raw_count"] - 1


def test_dir_enum_reports_real_paths_on_strict_404(home, monkeypatch, tmp_path):
    """No baseline filtering should hide a hit on a server with real 404s."""
    from jebat.features.pentest import pentest_tools

    monkeypatch.setattr(pentest_tools, "_gated", lambda *a, **k: None)
    monkeypatch.setattr(pentest_tools, "validate_outbound_url", lambda *a, **k: None)
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("api\nadmin\n")
    httpd, url = _server({"/api": (200, '{"ok":true}'), "/admin": (403, "denied")})
    try:
        out = asyncio.run(pentest_tools.pentest_dir_enum(url, wordlist=str(wordlist)))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert out["baseline"]["catch_all"] is False
    found = {h["url"].rsplit("/", 1)[-1]: h["status"] for h in out["found"]}
    assert found.get("api") == 200
    assert found.get("admin") == 403


# --- discovery parsing and verification -----------------------------------


def test_parse_discovery_ffuf_shape():
    from jebat.features.pentest import pentest_tools

    lines = [
        '{"input":{"FUZZ":"YXBp"},"status":200,"length":11,"url":"http://h/api"}',
        "not json at all",
        '{"input":{"FUZZ":"eA=="},"status":403,"length":0,"url":"http://h/admin"}',
    ]
    hits = pentest_tools._parse_discovery(lines)
    assert hits == [{"url": "http://h/api", "status": 200, "length": 11},
                    {"url": "http://h/admin", "status": 403, "length": 0}]


def test_parse_discovery_feroxbuster_skips_non_response_records():
    from jebat.features.pentest import pentest_tools

    lines = [
        '{"type":"configuration","target_url":"http://h/"}',
        '{"type":"log","message":"detected directory listing","level":"MSG"}',
        '{"type":"response","url":"http://h/api","status":200,"content_length":11}',
    ]
    hits = pentest_tools._parse_discovery(lines, ferox=True)
    assert hits == [{"url": "http://h/api", "status": 200, "length": 11}]


def test_verify_discovery_filters_catch_all_and_keeps_real():
    from jebat.features.pentest import pentest_tools

    httpd, url = _server({"/real": (200, "<html><title>Real</title>" + "r" * 5000)},
                         catch_all=(200, SPA_PAGE))
    try:
        base = soft404.baseline(url)
        raw = [{"url": url + "/real", "status": 200, "length": 5000},
               {"url": url + "/ghost", "status": 200, "length": len(SPA_PAGE)}]
        kept, dropped = asyncio.run(pentest_tools._verify_discovery(raw, base))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert [h["url"] for h in kept] == [url + "/real"]
    assert kept[0]["verified"] is True
    assert [d["url"] for d in dropped] == [url + "/ghost"]


def test_verify_discovery_respects_limit_and_empty_baseline():
    from jebat.features.pentest import pentest_tools

    raw = [{"url": f"http://h/{i}", "status": 200, "length": 1} for i in range(20)]
    kept, dropped = asyncio.run(
        pentest_tools._verify_discovery(raw, soft404.Baseline(), limit=5))
    assert len(kept) == 5 and dropped == []
    assert all(h["distinct"] for h in kept)


def test_verify_discovery_runs_concurrently():
    """Bounded fan-out must actually overlap, not serialize."""
    import time as _time

    from jebat.features.pentest import pentest_tools

    calls = {"max_inflight": 0, "inflight": 0}

    def slow_fetch(url, timeout=10.0):
        calls["inflight"] += 1
        calls["max_inflight"] = max(calls["max_inflight"], calls["inflight"])
        _time.sleep(0.2)
        calls["inflight"] -= 1
        return 200, "different body " + url

    base = soft404.Baseline(statuses={200}, sizes={10}, probes=4)
    raw = [{"url": f"http://h/{i}", "status": 200, "length": 99} for i in range(12)]
    original = soft404.fetch
    soft404.fetch = slow_fetch
    try:
        started = _time.monotonic()
        kept, _ = asyncio.run(pentest_tools._verify_discovery(raw, base, concurrency=6))
        elapsed = _time.monotonic() - started
    finally:
        soft404.fetch = original
    assert len(kept) == 12
    assert calls["max_inflight"] > 1, "verification ran serially"
    assert elapsed < 12 * 0.2, f"no speedup: {elapsed:.2f}s"


# --- feroxbuster branch, end to end ---------------------------------------


def test_dir_enum_feroxbuster_branch_end_to_end(home, monkeypatch, tmp_path):
    """Regression: feroxbuster exited 2 on every scan, so found was always []."""
    import shutil

    from jebat.features.pentest import pentest_tools

    if not shutil.which("feroxbuster"):
        pytest.skip("feroxbuster not installed")
    monkeypatch.setattr(pentest_tools, "_gated", lambda *a, **k: None)
    monkeypatch.setattr(pentest_tools, "validate_outbound_url", lambda *a, **k: None)
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("api\napi/health\nadmin\nlogin\nsecret\n")
    httpd, url = _spa_replica()
    try:
        out = asyncio.run(pentest_tools.pentest_dir_enum(url, wordlist=str(wordlist)))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert out["tool"] == "feroxbuster"
    assert out["ran"] is True
    assert out["raw_count"] > 0, "feroxbuster produced no parseable results"
    assert [h["url"] for h in out["found"]] == [url + "/api/health"]


# --- argv construction ----------------------------------------------------


def _fake_feroxbuster(tmp_path, monkeypatch, response_url):
    """Put a stub feroxbuster on PATH that records argv and emits one hit."""
    stub = tmp_path / "feroxbuster"
    calls = tmp_path / "argv.log"
    stub.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> {calls}\n'
        # find --output <file> and write a feroxbuster-shaped response record
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in\n'
        f'    --output) printf \'{{"type":"response","url":"{response_url}","status":200,'
        '"content_length":5000}\\n\' > "$2"; shift ;;\n'
        '  esac\n'
        '  shift\n'
        'done\n'
        'exit 0\n')
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    return calls


def test_dir_enum_uses_dont_filter_on_catch_all_host(home, monkeypatch, tmp_path):
    """feroxbuster's auto-filter would call the SPA page a wildcard and drop all."""
    from jebat.features.pentest import pentest_tools

    monkeypatch.setattr(pentest_tools, "_gated", lambda *a, **k: None)
    monkeypatch.setattr(pentest_tools, "validate_outbound_url", lambda *a, **k: None)
    httpd, url = _spa_replica()
    calls = _fake_feroxbuster(tmp_path, monkeypatch, url + "/api/health")
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("api\n")
    try:
        out = asyncio.run(pentest_tools.pentest_dir_enum(url, wordlist=str(wordlist)))
    finally:
        httpd.shutdown()
        httpd.server_close()
    argv = calls.read_text()
    assert "--dont-filter" in argv, argv
    assert "--json" in argv and "--output" in argv
    assert out["tool"] == "feroxbuster"


def test_dir_enum_omits_dont_filter_on_strict_404_host(home, monkeypatch, tmp_path):
    """On a normal host feroxbuster's own filtering is useful; leave it on."""
    from jebat.features.pentest import pentest_tools

    monkeypatch.setattr(pentest_tools, "_gated", lambda *a, **k: None)
    monkeypatch.setattr(pentest_tools, "validate_outbound_url", lambda *a, **k: None)
    httpd, url = _server({"/real": (200, "<html>real</html>")})
    calls = _fake_feroxbuster(tmp_path, monkeypatch, url + "/real")
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("real\n")
    try:
        asyncio.run(pentest_tools.pentest_dir_enum(url, wordlist=str(wordlist)))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert "--dont-filter" not in calls.read_text()


# --- truncation is reported, never silent ---------------------------------


def test_dir_enum_reports_unverified_hits_when_capped(home, monkeypatch, tmp_path):
    from jebat.features.pentest import pentest_tools

    monkeypatch.setattr(pentest_tools, "_gated", lambda *a, **k: None)
    monkeypatch.setattr(pentest_tools, "validate_outbound_url", lambda *a, **k: None)
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("\n".join(f"p{i}" for i in range(12)) + "\n")
    # Every path is distinct, so nothing is filtered: only the cap applies.
    routes = {f"/p{i}": (200, f"<html>page {i}</html>") for i in range(12)}
    httpd, url = _server(routes)
    try:
        capped = asyncio.run(pentest_tools.pentest_dir_enum(
            url, wordlist=str(wordlist), max_hits=5))
        full = asyncio.run(pentest_tools.pentest_dir_enum(
            url, wordlist=str(wordlist), max_hits=0))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert len(capped["found"]) == 5
    assert capped["truncated"] is True
    assert capped["unverified_count"] == 7
    assert "max_hits=0" in capped["next"]
    assert "truncated" not in full
    assert len(full["found"]) == 12


# --- echoing catch-all ----------------------------------------------------


def _echo_server():
    """A catch-all that echoes the requested path, so sizes all differ."""
    def page(p):
        return (f"<html><head><title>Portfolio - {p}</title></head>"
                f"<body><h1>Not found: {p}</h1></body></html>").encode()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = ({"/api/health": b'{"ok":true}'}.get(self.path) or page(self.path))
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def test_with_path_replaced_collapses_slash_and_bare_forms():
    body_a = "<h1>Not found: /admin</h1>"
    body_b = "<h1>Not found: admin</h1>"
    assert (soft404.with_path_replaced(body_a, "/admin")
            == soft404.with_path_replaced(body_b, "admin"))


def test_baseline_detects_echoing_catch_all():
    """Sizes differ per probe here, so only path abstraction catches it."""
    httpd, url = _echo_server()
    try:
        base = soft404.baseline(url)
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert base.catch_all is True
    assert base.template, "echoing catch-all must record a template"
    assert len(base.sizes) > 1, "this replica must have varying sizes to be meaningful"


def test_echoing_catch_all_fakes_are_filtered():
    """Regression: 4 non-existent paths were reported as found."""
    from jebat.features.pentest import pentest_tools

    httpd, url = _echo_server()
    try:
        base = soft404.baseline(url)
        raw = [{"url": url + p, "status": 200, "length": 0}
               for p in ("/admin", "/login", "/secret", "/debug", "/api/health")]
        kept, dropped = asyncio.run(pentest_tools._verify_discovery(raw, base))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert [h["url"].rsplit("/", 1)[-1] for h in kept] == ["health"]
    assert len(dropped) == 4
    assert all("template" in d["filtered"] for d in dropped)


def test_real_page_not_confused_by_echo_rule():
    """A page that merely mentions the path is not the catch-all template."""
    base = soft404.Baseline(statuses={200}, sizes={50}, probes=4,
                            template=soft404.ECHO + "|Not found")
    ok, why = soft404.is_distinct(200, "<html>real admin console</html>", base, "/admin")
    assert ok is True and why == ""
