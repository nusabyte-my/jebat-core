"""Neovim-themed WebUI served by the Pencak harness server under /nv/."""

import http.client
import json
import threading

import pytest

pytestmark = pytest.mark.unit

TOKEN = "t-webnv"


@pytest.fixture()
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    from jebat.harness import server as srv

    state = srv.AppState(root=str(tmp_path / "ws"), token=TOKEN)
    httpd = srv.build_server("127.0.0.1", 0, state)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def _get(port, path, token=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", path, headers={"Authorization": f"Bearer {token}"} if token else {})
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read()


def test_nv_index_and_assets_ship_with_strict_csp(server):
    status, headers, body = _get(server, "/nv/")
    assert status == 200 and b'<script src="app.js?v=9.3.0" defer></script>' in body
    assert b"<script>" not in body  # no inline script: CSP forbids it
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    for path, ctype in [("/nv/app.js", "application/javascript"), ("/nv/assets/jebat-buffer.css", "text/css"),
                        ("/nv/assets/fonts/jebat-neon-400.woff2", "font/woff2")]:
        status, headers, _ = _get(server, path)
        assert status == 200 and headers["Content-Type"].startswith(ctype), path


def test_nv_refuses_path_traversal(server):
    c = http.client.HTTPConnection("127.0.0.1", server, timeout=10)
    c.putrequest("GET", "/nv/../server.py", skip_accept_encoding=True)
    c.endheaders()
    assert c.getresponse().status in (403, 404)


def test_ledger_route_needs_the_token_and_reports_the_chain(server):
    assert _get(server, "/api/ledger")[0] == 401
    status, _, body = _get(server, "/api/ledger?n=5", TOKEN)
    data = json.loads(body)
    assert status == 200 and data["chain"] == "OK" and data["rows"] == []


def test_unrouted_post_body_does_not_poison_the_next_request(server):
    """A body left unread on a keep-alive connection used to become '{}GET ...' -> 501."""
    c = http.client.HTTPConnection("127.0.0.1", server, timeout=10)
    c.request("POST", "/api/nope", body=b"{}", headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    r = c.getresponse(); r.read()
    assert r.status == 404
    c.request("GET", "/api/health")
    r = c.getresponse()
    assert r.status == 200 and json.loads(r.read())["ok"] is True


def test_memory_and_learning_routes_need_the_token(server):
    for path in ("/api/memory", "/api/learning", "/api/agentix/runs"):
        assert _get(server, path)[0] == 401, path


def test_memory_route_reports_dream_state_and_kb(server):
    status, _, body = _get(server, "/api/memory", TOKEN)
    data = json.loads(body)
    assert status == 200 and data["available"] is True
    assert set(data["dream"]) == {"dream_count", "last_dream_at", "memory_count", "patterns", "generalizations"}
    assert "records_by_kind" in data["kb"]
    assert data["counter_scope"] == "shared memory store"


def test_learning_route_returns_records_and_a_trend(server):
    status, _, body = _get(server, "/api/learning?limit=5", TOKEN)
    data = json.loads(body)
    assert status == 200 and data["available"] is True
    assert isinstance(data["records"], list) and isinstance(data["trend"], list)
    assert _get(server, "/api/learning?limit=999", TOKEN)[0] == 200  # clamped, not an error


def test_agentix_runs_route_lists_the_registry(server):
    status, _, body = _get(server, "/api/agentix/runs?limit=5", TOKEN)
    data = json.loads(body)
    assert status == 200 and data["available"] is True
    assert len(data["runs"]) <= 5
