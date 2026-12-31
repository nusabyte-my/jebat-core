"""Pairing-code contract: single use, expiry, auth boundary.

Run: JEBAT_API_KEY=testkey python -m pytest tests/test_webui_pairing.py -q
"""

from __future__ import annotations

import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import pairing


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(pairing.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("JEBAT_API_KEY", "testkey")
    pairing._ATTEMPTS.clear()
    return tmp_path


def _client():
    app = FastAPI()
    app.include_router(pairing.pairing_router)
    return TestClient(app)


def test_state_file_is_created_with_mode_600(isolated_home):
    created = pairing.create_pairing_code()
    state = isolated_home / ".jebat" / "webui-pairing.json"
    assert state.exists()
    assert state.stat().st_mode & 0o777 == 0o600
    assert created["code"] in json.loads(state.read_text())["codes"]


def test_exchange_returns_key_single_use(isolated_home):
    created = pairing.create_pairing_code()
    assert pairing.exchange_pairing_code(created["code"]) == "testkey"
    with pytest.raises(LookupError):
        pairing.exchange_pairing_code(created["code"])


def test_exchange_rejects_expired_code(isolated_home):
    created = pairing.create_pairing_code(ttl=30)
    state = isolated_home / ".jebat" / "webui-pairing.json"
    data = json.loads(state.read_text())
    data["codes"][created["code"]]["expires_at"] = time.time() - 1
    state.write_text(json.dumps(data))
    # An expired code is pruned on read, so it reads as invalid — either way
    # it is never redeemable.
    with pytest.raises((TimeoutError, LookupError)):
        pairing.exchange_pairing_code(created["code"])
    assert created["code"] not in json.loads(state.read_text())["codes"]


def test_endpoint_contract(isolated_home):
    client = _client()
    code = pairing.create_pairing_code()["code"]

    bad = client.post("/webui/api/pair/exchange", json={"code": "nope-nope"})
    assert bad.status_code == 403
    assert bad.json()["error"] == "pairing_code_invalid"

    ok = client.post("/webui/api/pair/exchange", json={"code": code})
    assert ok.status_code == 200
    assert ok.json()["api_key"] == "testkey"

    replay = client.post("/webui/api/pair/exchange", json={"code": code})
    assert replay.status_code == 403
    assert replay.json()["error"] == "pairing_code_invalid"


def test_exchange_is_rate_limited(isolated_home):
    client = _client()
    for _ in range(10):
        assert client.post("/webui/api/pair/exchange", json={"code": "x"}).status_code in (403, 400)
    limited = client.post("/webui/api/pair/exchange", json={"code": "x"})
    assert limited.status_code == 429
    assert limited.json()["error"] == "rate_limited"


def test_auth_boundary(isolated_home, monkeypatch):
    """The exchange path is public; every other webui/api path stays gated."""
    from jebat.api import auth as auth_mod

    assert "/webui/api/pair/exchange" in auth_mod._PUBLIC_PATHS
    assert "/webui/api/status" not in auth_mod._PUBLIC_PATHS

    async def call_next(request):
        from starlette.responses import JSONResponse

        return JSONResponse({"ok": True})

    middleware = auth_mod.APIKeyMiddleware(call_next)

    class _Req:
        def __init__(self, path):
            self.path = path
            self.method = "GET"
            self.headers = {}
            self.query_params = {}
            self.url = type("U", (), {"path": path})()

        async def body(self):
            return b""

    async def run(path):
        sent = {}

        async def next_(request):
            from starlette.responses import JSONResponse

            return JSONResponse({"ok": True})

        # BaseHTTPMiddleware.dispatch needs a real Request; use a minimal one.
        from starlette.requests import Request

        scope = {"type": "http", "method": "GET", "path": path, "headers": [], "query_string": b""}
        req = Request(scope)
        req._url = type("U", (), {"path": path})()
        return await middleware.dispatch(req, next_)

    import asyncio

    assert asyncio.run(run("/webui/api/pair/exchange")).status_code == 200
    denied = asyncio.run(run("/webui/api/status"))
    assert denied.status_code == 401
