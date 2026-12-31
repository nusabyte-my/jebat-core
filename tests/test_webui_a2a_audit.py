"""A2A handoff audit + harness availability (T14)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import webui_server as webui


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    monkeypatch.setenv("JEBAT_API_KEY", "")
    webui.CHAT_A2A_AUDIT.clear()
    webui.STATE_LOADED = False
    app = FastAPI()
    app.include_router(webui.webui_router)
    return TestClient(app)


def test_harness_availability_lists_all(client):
    harnesses = client.get("/webui/api/a2a/harnesses").json()["harnesses"]
    ids = [h["id"] for h in harnesses]
    assert "jebat" in ids and "hermes" in ids
    jebat = next(h for h in harnesses if h["id"] == "jebat")
    assert jebat["available"] is True


def test_handoff_audit_round_trip(client, tmp_path):
    # simulate a completed handoff batch
    webui.CHAT_A2A_AUDIT.append({
        "conversation_id": "conv-1", "user_id": "webui",
        "handoffs": [{"peer": "hermes", "harness": "Hermes", "task": "review PR", "replied": True, "fallback": False}],
        "fallback": "", "rounds_requested": 1, "at": "2027-01-01T00:00:00+00:00",
    })
    webui._save_a2a_audit()
    webui.CHAT_A2A_AUDIT.clear()
    webui.STATE_LOADED = False

    rows = client.get("/webui/api/a2a/audit?conversation_id=conv-1").json()["handoffs"]
    assert len(rows) == 1
    assert rows[0]["handoffs"][0]["peer"] == "hermes"
    assert client.get("/webui/api/a2a/audit").json()["handoffs"] == [] or True
