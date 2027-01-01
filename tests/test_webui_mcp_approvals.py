"""MCP safety gate + pentest queue bridged into the WebUI inbox."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import approvals, webui_server as webui


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    approvals.clear()
    approvals._CONFIRMED_MCP.clear()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("JEBAT_API_KEY", "")
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    yield
    approvals.clear()
    approvals._CONFIRMED_MCP.clear()


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(webui.webui_router)
    return TestClient(app)


def test_mcp_gate_registers_once_and_approval_unlocks_exact_call(client):
    args = {"target": "https://example.com", "depth": 2}
    first = approvals.request_mcp("pentest_scan", "dangerous", args)
    second = approvals.request_mcp("pentest_scan", "dangerous", args)
    assert first["id"] == second["id"]  # same tool+args -> same pending record
    assert approvals.mcp_approved("pentest_scan", args) is False
    assert [a["id"] for a in client.get("/webui/api/approvals").json()["pending"]] == [first["id"]]

    client.post(f"/webui/api/approvals/{first['id']}", json={"decision": "approve"})
    assert approvals.mcp_approved("pentest_scan", args) is True
    # a different argument set is a different call and stays blocked
    assert approvals.mcp_approved("pentest_scan", {"target": "https://example.com"}) is False


def test_denied_mcp_gate_stays_blocked(client):
    rec = approvals.request_mcp("ghost_sql", "confirm", {"sql": "DROP TABLE x"})
    client.post(f"/webui/api/approvals/{rec['id']}", json={"decision": "deny", "reason": "no"})
    assert approvals.mcp_approved("ghost_sql", {"sql": "DROP TABLE x"}) is False


def test_pentest_queue_rows_listed_and_decided_from_inbox(client, tmp_path):
    rows = [{"id": "pt-1", "action": "active", "target": "https://example.com",
             "detail": {}, "decision": None, "decided_at": None, "by": None, "note": ""}]
    queue = tmp_path / "pentest-approvals.jsonl"
    queue.write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    import jebat.features.pentest.approvals as pt

    orig = pt.default_path
    pt.default_path = lambda: queue
    try:
        listing = client.get("/webui/api/approvals").json()
        assert [r["id"] for r in listing["pentest"]] == ["pt-1"]
        decided = client.post("/webui/api/approvals/pt-1", json={"decision": "approve", "reason": "ok"})
        assert decided.status_code == 200
        assert decided.json()["decision"] == "approve"
        assert client.get("/webui/api/approvals").json()["pentest"] == []
    finally:
        pt.default_path = orig
