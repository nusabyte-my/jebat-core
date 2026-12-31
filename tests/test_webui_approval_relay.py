"""Multi-channel approval relay (T13): channels get offered, failures don't block."""

from __future__ import annotations

import json
import time

import pytest

from jebat.services.webui import approvals


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    approvals.clear()
    approvals.clear_channels()
    monkeypatch.setenv("HOME", str(tmp_path))
    yield
    approvals.clear()
    approvals.clear_channels()


def test_channel_receives_request_once():
    seen = []
    approvals.register_channel("phone", lambda rec: seen.append(rec["id"]) or True)
    rec = approvals.request("tool", "deploy", "production")
    approvals.request("tool", "second", "")
    # every request is relayed exactly once per approval
    assert seen == [rec["id"], seen[1]] and len(seen) == 2


def test_failing_channel_does_not_block_request():
    def broken(rec):
        raise RuntimeError("gateway down")

    approvals.register_channel("sms", broken)
    rec = approvals.request("tool", "x", "")
    assert rec["status"] == "pending"
    assert approvals.decide(rec["id"], True)["decision"] == "approve"


def test_decided_approval_not_relayed_again():
    calls = []
    approvals.register_channel("phone", lambda rec: calls.append(rec["id"]) or True)
    rec = approvals.request("tool", "x", "")
    approvals.decide(rec["id"], False)
    assert approvals.relay(rec) == []
    assert calls.count(rec["id"]) == 1
