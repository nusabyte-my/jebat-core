"""DoD gaps: thread search, tool-policy enforcement, workbench merge gating,
A2A pause, ntfy/webhook relay registration, bundle skills dir."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import approvals, webui_server as webui
from jebat.services.webui.thread_ops import check_tool_call, load_workspace_bundle


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    monkeypatch.setenv("JEBAT_API_KEY", "")
    webui.CHAT_CONVERSATIONS.clear()
    webui.STATE_LOADED = False
    approvals.clear()
    approvals.clear_channels()
    app = FastAPI()
    app.include_router(webui.webui_router)
    return TestClient(app)


def test_thread_search_by_title_message_cwd_pin(client, tmp_path):
    client.post("/webui/api/conversations", json={"user_id": "webui", "title": "fix parser", "cwd": "/srv/rog/app"})
    client.post("/webui/api/conversations", json={"user_id": "webui", "title": "deploy webui", "cwd": "/srv/rog/web", "model": "m1"})
    assert [c["title"] for c in client.get("/webui/api/conversations?q=parser").json()["conversations"]] == ["fix parser"]
    assert [c["title"] for c in client.get("/webui/api/conversations?cwd=/srv/rog/web").json()["conversations"]] == ["deploy webui"]
    assert [c["title"] for c in client.get("/webui/api/conversations?model=m1").json()["conversations"]] == ["deploy webui"]
    assert client.get("/webui/api/conversations?q=nothing").json()["conversations"] == []


def test_tool_policy_enforced_backend(client):
    thread = client.post("/webui/api/conversations", json={"user_id": "webui"}).json()
    client.post(f"/webui/api/threads/{thread['id']}/bundle", json={"tools": ["read_file"], "plan_mode": True})
    ok = client.post(f"/webui/api/threads/{thread['id']}/tool-check", json={"tool": "read_file"}).json()
    assert ok["allowed"] is True
    denied = client.post(f"/webui/api/threads/{thread['id']}/tool-check", json={"tool": "write_file"}).json()
    assert denied["allowed"] is False and "TOOL_DENIED[write_file]" in denied["reason"]

    # plan_mode blocks writes even when the tool is in the allowlist
    client.post(f"/webui/api/threads/{thread['id']}/bundle", json={"tools": ["write_file"], "plan_mode": True})
    write = client.post(f"/webui/api/threads/{thread['id']}/tool-check", json={"tool": "write_file"}).json()
    assert write["allowed"] is False and "plan mode" in write["reason"]

    # no_tools denies everything
    client.post(f"/webui/api/threads/{thread['id']}/bundle", json={"no_tools": True})
    conv = webui.CHAT_CONVERSATIONS[thread["id"]]
    assert check_tool_call(conv, "read_file")[0] is False


def test_workbench_merge_requires_queued_worktree(client, tmp_path):
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    # a real repo, but nothing queued for this worktree: explicit 404, not a merge
    assert client.post("/webui/api/workbench/merge/wt-nope", json={"repo": str(tmp_path)}).status_code == 404
    # not a repo at all: 400 with the error, never a crash
    bad = tmp_path / "plain"
    bad.mkdir()
    # an empty dir is "not a repo" -> WorktreeError -> 400, or (when the
    # workbench walks up to an enclosing repo) simply "nothing queued" -> 404;
    # either way it never merges and never 500s.
    assert client.post("/webui/api/workbench/merge/wt-nope", json={"repo": str(bad)}).status_code in (400, 404)


def test_a2a_pause_toggle_persists(client):
    thread = client.post("/webui/api/conversations", json={"user_id": "webui"}).json()
    paused = client.post(f"/webui/api/threads/{thread['id']}/a2a/pause", json={"paused": True}).json()
    assert paused["a2a_paused"] is True
    assert client.post(f"/webui/api/threads/{thread['id']}/a2a/pause", json={"paused": False}).json()["a2a_paused"] is False


def test_default_channels_register_from_env(monkeypatch):
    approvals.clear_channels()
    monkeypatch.setenv("WARKAH_NTFY_URL", "http://ntfy.local")
    monkeypatch.setenv("WARKAH_NTFY_TOPIC", "jebat")
    approvals.register_default_channels()
    names = [c["name"] for c in approvals._CHANNELS]
    assert names == ["ntfy"]


def test_bundle_skills_dir_and_agents_md(tmp_path):
    root = tmp_path / "ws"
    (root / "skills" / "security-audit").mkdir(parents=True)
    (root / "AGENTS.md").write_text("# Rules")
    bundle = load_workspace_bundle(str(root))
    assert bundle["agents_md_present"] is True
    assert bundle["skills_dir"] == ["security-audit"]


def test_chat_enforces_tool_policy(client, monkeypatch):
    """A requested tool call on a restricting thread is refused with TOOL_DENIED."""
    import asyncio

    from jebat.services.webui import webui_server as webui_mod

    async def _noop():
        return None

    async def _reply(**kwargs):
        return "ok", "local", type("C", (), {"model": "m"})()

    monkeypatch.setattr(webui_mod, "_ensure_connection_state", _noop)
    monkeypatch.setattr(webui_mod, "_persist_conversations", lambda: None)
    monkeypatch.setattr("jebat.llm.generate_chat_reply", _reply)

    thread = client.post("/webui/api/conversations", json={"user_id": "webui"}).json()
    client.post(f"/webui/api/threads/{thread['id']}/bundle", json={"tools": ["read_file"], "plan_mode": False})
    denied = asyncio.run(webui_mod.chat(webui_mod.ChatMessage(
        user_id="webui", message="use write_file", conversation_id=thread["id"],
        tool={"name": "write_file", "args": {}},
    )))
    assert denied["success"] is False
    assert "TOOL_DENIED[write_file]" in denied["error"]

    allowed = asyncio.run(webui_mod.chat(webui_mod.ChatMessage(
        user_id="webui", message="read it", conversation_id=thread["id"],
        tool={"name": "read_file", "args": {}},
    )))
    assert allowed["success"] is True
