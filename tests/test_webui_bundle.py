"""Project bundle surface (T15): AGENTS.md pickup + per-thread tool policy."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import webui_server as webui


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    monkeypatch.setenv("JEBAT_API_KEY", "")
    webui.CHAT_CONVERSATIONS.clear()
    webui.STATE_LOADED = False
    app = FastAPI()
    app.include_router(webui.webui_router)
    return TestClient(app)


def test_bundle_picks_up_agents_md(client, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "AGENTS.md").write_text("# Rules\nAlways run tests.\n")
    thread = client.post("/webui/api/conversations", json={"user_id": "webui", "cwd": str(repo)}).json()
    bundle = client.get(f"/webui/api/threads/{thread['id']}/bundle").json()
    assert bundle["agents_md_present"] is True
    assert "Always run tests." in bundle["agents_md"]
    assert bundle["cwd"] == str(repo)


def test_tool_policy_round_trip(client):
    thread = client.post("/webui/api/conversations", json={"user_id": "webui"}).json()
    saved = client.post(f"/webui/api/threads/{thread['id']}/bundle", json={
        "tools": ["read_file", "write_file"], "no_tools": False, "plan_mode": True,
    }).json()
    assert saved["tools"] == ["read_file", "write_file"]
    assert saved["plan_mode"] is True
    bundle = client.get(f"/webui/api/threads/{thread['id']}/bundle").json()
    assert bundle["tool_allowlist"] == ["read_file", "write_file"]


def test_unknown_thread_bundle_is_404(client):
    assert client.get("/webui/api/threads/nope/bundle").status_code == 404
