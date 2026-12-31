"""Approval inbox (T8): live pending call blocks until approve/deny; timeout denies."""

from __future__ import annotations

import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import approvals, webui_server as webui


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    approvals.clear()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    yield
    approvals.clear()


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(webui.webui_router)
    return TestClient(app)


def test_pending_call_blocks_until_approve(client):
    record = approvals.request("tool", "run `git push`", "branch main")
    seen = {}

    def worker():
        started = time.time()
        final = approvals.wait(record["id"], timeout=5)
        seen["decision"] = final["decision"]
        seen["elapsed"] = time.time() - started

    thread = threading.Thread(target=worker)
    thread.start()
    time.sleep(0.3)  # let the worker block on the approval
    pending = client.get("/webui/api/approvals").json()["pending"]
    assert [p["id"] for p in pending] == [record["id"]]

    decided = client.post(f"/webui/api/approvals/{record['id']}", json={"decision": "approve"})
    assert decided.status_code == 200
    assert decided.json()["decision"] == "approve"
    thread.join(timeout=5)
    assert seen["decision"] == "approve"
    assert seen["elapsed"] >= 0.25  # did not resolve before the decision arrived


def test_deny_records_reason_and_audit(client, tmp_path):
    record = approvals.request("tool", "delete data", "rm -rf ./data")
    client.post(f"/webui/api/approvals/{record['id']}", json={"decision": "deny", "reason": "not now"})
    assert approvals.wait(record["id"], timeout=1)["decision"] == "deny"
    audit = (tmp_path / ".jebat" / "webui-approvals.jsonl").read_text()
    assert '"decision": "deny"' in audit and "not now" in audit


def test_timeout_resolves_as_deny():
    record = approvals.request("safety", "danger", "", timeout=5)
    # shrink the deadline instead of waiting five seconds
    record["expires_at"] = time.time() - 1
    final = approvals.wait(record["id"], timeout=1)
    assert final["decision"] == "deny"
    assert final["status"] == "expired"


def test_double_decision_is_409(client):
    record = approvals.request("tool", "run", "")
    assert client.post(f"/webui/api/approvals/{record['id']}", json={"decision": "approve"}).status_code == 200
    assert client.post(f"/webui/api/approvals/{record['id']}", json={"decision": "deny"}).status_code == 409


def test_unknown_approval_is_404(client):
    assert client.post("/webui/api/approvals/apr-nope", json={"decision": "approve"}).status_code == 404
