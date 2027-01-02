"""Thread metadata + workspace actions (T6/T7)."""

from __future__ import annotations

import subprocess
from pathlib import Path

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


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def test_thread_fields_round_trip(client, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")

    created = client.post("/webui/api/conversations", json={
        "user_id": "webui", "title": "fix parser", "cwd": str(repo),
        "worktree_id": "wt-1", "provider": "local", "model": "m1", "role": "default",
        "harness": "jebat",
    })
    assert created.status_code == 200
    thread = created.json()
    assert thread["cwd"] == str(repo)
    assert thread["worktree_id"] == "wt-1"
    assert thread["model"] == "m1"
    assert thread["harness"] == "jebat"

    patched = client.patch(f"/webui/api/threads/{thread['id']}", json={
        "title": "renamed", "pinned": True, "archived": False,
    })
    assert patched.status_code == 200
    assert patched.json()["pinned"] is True

    listed = client.get("/webui/api/conversations").json()["conversations"]
    assert [c["title"] for c in listed] == ["renamed"]

    # archived threads hide by default and appear on request
    client.patch(f"/webui/api/threads/{thread['id']}", json={"archived": True})
    assert client.get("/webui/api/conversations").json()["conversations"] == []
    hidden = client.get("/webui/api/conversations?include_archived=true").json()["conversations"]
    assert len(hidden) == 1


def test_thread_delete(client):
    thread = client.post("/webui/api/conversations", json={"user_id": "webui"}).json()
    assert client.delete(f"/webui/api/threads/{thread['id']}").json()["ok"] is True
    assert client.delete(f"/webui/api/threads/{thread['id']}").status_code == 404


def test_thread_diff_shows_untracked_and_commit_requires_explicit_call(client, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    (repo / "b.txt").write_text("new file\n")

    thread = client.post("/webui/api/conversations", json={"user_id": "webui", "cwd": str(repo)}).json()
    diff = client.get(f"/webui/api/threads/{thread['id']}/diff").json()
    assert diff["is_repo"] is True
    assert any(e["path"] == "b.txt" for e in diff["status"])
    assert "b.txt" in diff["diff"]

    # nothing was committed by viewing the diff
    head_before = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    result = client.post(f"/webui/api/threads/{thread['id']}/commit", json={"message": "add b"})
    assert result.status_code == 200 and result.json()["ok"] is True
    head_after = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    assert head_after != head_before

    # empty message is rejected, not guessed
    bad = client.post(f"/webui/api/threads/{thread['id']}/commit", json={"message": ""})
    assert bad.status_code == 422


def test_thread_rollback_reports_no_checkpoints_explicitly(client, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    thread = client.post("/webui/api/conversations", json={"user_id": "webui", "cwd": str(repo)}).json()
    from jebat_cli_new import jebat as cli
    import os
    cli._JEBAT_HOME = tmp_path / ".jebat"
    cli._JEBAT_HOME.mkdir(parents=True)
    os.environ["JEBAT_HOME"] = str(cli._JEBAT_HOME)
    result = client.post(f"/webui/api/threads/{thread['id']}/rollback", json={})
    assert result.status_code == 400
    assert "no_checkpoints" in result.json()["detail"]
