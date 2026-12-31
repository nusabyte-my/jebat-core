"""Host registry (T11): allowlisted metadata, probe, no secrets."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import webui_server as webui


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("JEBAT_API_KEY", "")
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    app = FastAPI()
    app.include_router(webui.webui_router)
    return TestClient(app)


def test_register_list_probe_delete(client, tmp_path):
    created = client.post("/webui/api/hosts", json={
        "id": "rog", "kind": "local", "host": "", "path": str(tmp_path), "label": "ROG laptop",
    })
    assert created.status_code == 200
    hosts = client.get("/webui/api/hosts").json()["hosts"]
    assert [h["id"] for h in hosts] == ["rog"]

    probe = client.post("/webui/api/hosts/rog/probe").json()
    assert probe["probe"]["ok"] is True

    assert client.delete("/webui/api/hosts/rog").status_code == 200
    assert client.get("/webui/api/hosts").json()["hosts"] == []


def test_http_host_requires_url_and_unknown_kind_rejected(client):
    bad = client.post("/webui/api/hosts", json={"id": "x", "kind": "http", "host": "not-a-url"})
    assert bad.status_code == 400
    bad2 = client.post("/webui/api/hosts", json={"id": "x", "kind": "carrier-pigeon", "host": "h"})
    assert bad2.status_code == 400
    assert client.post("/webui/api/hosts", json={"id": ""}).status_code == 400


def test_unreachable_http_host_reports_clear_error(client):
    client.post("/webui/api/hosts", json={"id": "dead", "kind": "http", "host": "http://127.0.0.1:1"})
    probe = client.post("/webui/api/hosts/dead/probe").json()["probe"]
    assert probe["ok"] is False
    assert probe["detail"]
