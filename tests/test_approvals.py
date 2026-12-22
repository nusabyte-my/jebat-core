"""The approval queue for held pentest actions.

Run: python -m pytest tests/test_approvals.py -q
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.features.pentest.approvals import ApprovalQueue  # noqa: E402

pytestmark = pytest.mark.unit


def test_request_pending_decide(tmp_path):
    q = ApprovalQueue(tmp_path / "approvals.jsonl")
    rid = q.request("pentest_scan", "example.com", {"profile": "full"})
    assert [r["id"] for r in q.pending()] == [rid]
    assert q.decide(rid, approved=True, by="humm") is True
    assert q.pending() == []
    row = q.get(rid)
    assert row["decision"] == "approved" and row["by"] == "humm"
    assert q.history()[0]["id"] == rid


def test_decide_is_one_shot_and_unknown_ids_fail(tmp_path):
    q = ApprovalQueue(tmp_path / "approvals.jsonl")
    rid = q.request("pentest_retest", "example.com")
    assert q.decide(rid, approved=False) is True
    assert q.decide(rid, approved=True) is False        # already decided
    assert q.get(rid)["decision"] == "denied"
    assert q.decide("nope", approved=True) is False


def test_queue_survives_restart(tmp_path):
    path = tmp_path / "approvals.jsonl"
    rid = ApprovalQueue(path).request("pentest_orchestrate", "example.com")
    assert ApprovalQueue(path).get(rid)["action"] == "pentest_orchestrate"
