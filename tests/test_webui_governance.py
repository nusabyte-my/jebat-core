"""Governance UI endpoint (T12): ledger verify + tamper detection."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.harness.ledger import Ledger
from jebat.services.webui import webui_server as webui


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("JEBAT_HARNESS_HOME", str(tmp_path / "harness"))
    monkeypatch.setenv("JEBAT_API_KEY", "")
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    app = FastAPI()
    app.include_router(webui.webui_router)
    return TestClient(app)


def test_empty_ledger_verifies(client):
    data = client.get("/webui/api/governance").json()
    assert data["verify"]["ok"] is True
    assert data["entries"] == []


def test_chain_verifies_and_tamper_is_detected(client, tmp_path):
    ledger = Ledger(tmp_path / "harness")
    ledger.record("agent", "plan", {"task": "x"}, {"steps": 1})
    ledger.record("agent", "gate", {"task": "x"}, {"ok": True})
    data = client.get("/webui/api/governance").json()
    assert data["verify"]["ok"] is True
    assert len(data["entries"]) == 2

    path = tmp_path / "harness" / "state" / "ledger.ndjson"
    lines = path.read_text().splitlines()
    record = json.loads(lines[0])
    record["actor"] = "tampered"
    lines[0] = json.dumps(record, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n")

    tampered = client.get("/webui/api/governance").json()
    assert tampered["verify"]["ok"] is False
