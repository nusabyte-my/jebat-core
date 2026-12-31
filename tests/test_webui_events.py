"""SSE state stream (T8/T13): approvals + workbench counts pushed live."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import approvals, webui_server as webui


@pytest.fixture
def client(tmp_path, monkeypatch):
    approvals.clear()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("JEBAT_API_KEY", "")
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    app = FastAPI()
    app.include_router(webui.webui_router)
    yield TestClient(app)
    approvals.clear()


def _first_state(client):
    with client.stream("GET", "/webui/api/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
    raise AssertionError("no event")


def test_events_push_pending_approvals(client):
    client.get("/webui/api/approvals")  # warm
    assert _first_state(client)["approvals"] == []
    rec = approvals.request("tool", "restart jebat-api", "production")
    state = _first_state(client)
    assert [a["id"] for a in state["approvals"]] == [rec["id"]]
    approvals.decide(rec["id"], True)
    assert _first_state(client)["approvals"] == []


def test_events_include_workbench_counts(client):
    state = _first_state(client)
    assert set(state["workbench"]) == {"worktrees", "runs", "queue", "jobs"}
