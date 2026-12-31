"""Pending approval requests exposed to the WebUI.

The CLI's safety gate is a callable (``safety.CONFIRM_HOOK``) that blocks the
caller until a human answers. The WebUI cannot block a request thread on a
browser click forever: this module keeps a small in-memory mailbox.

Flow:
    1. an agent (or the test harness) calls ``request(kind, summary, detail)``
    2. the caller blocks on the returned ``ApprovalRequest`` until
       ``decide(id, approved, reason)`` or the timeout
    3. every decision is written to ``~/.jebat/webui-approvals.jsonl`` so the
       outcome is auditable after the fact

The WebUI's ``GET /webui/api/approvals`` lists pending items and
``POST /webui/api/approvals/{id}`` decides one. A timeout resolves as a deny
(fail closed), matching ``safety.confirm_action``'s default.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_TIMEOUT = 300
_APPROVALS: Dict[str, Dict[str, Any]] = {}
_LOCK = threading.Lock()
_RESULT: Dict[str, threading.Event] = {}


def _audit_path() -> Path:
    return Path.home() / ".jebat" / "webui-approvals.jsonl"


def _audit(record: Dict[str, Any]) -> None:
    path = _audit_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError:
        pass  # an audit write failure must not turn a deny into a hang


def request(kind: str, summary: str, detail: str = "", timeout: int = DEFAULT_TIMEOUT,
            meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Register a pending approval and return its record (non-blocking)."""
    approval_id = f"apr-{uuid.uuid4().hex[:8]}"
    record = {
        "id": approval_id,
        "kind": kind,
        "summary": summary,
        "detail": detail,
        "status": "pending",
        "decision": None,
        "reason": "",
        "created_at": time.time(),
        "expires_at": time.time() + max(5, int(timeout)),
        "decided_at": None,
        "meta": meta or {},
    }
    with _LOCK:
        _APPROVALS[approval_id] = record
        _RESULT[approval_id] = threading.Event()
    _audit({"event": "requested", **{k: record[k] for k in ("id", "kind", "summary", "created_at")}})
    return record


def wait(approval_id: str, timeout: Optional[float] = None) -> Dict[str, Any]:
    """Block until decided or expired. Returns the final record (deny on expiry)."""
    record = _APPROVALS.get(approval_id)
    if record is None:
        raise LookupError("unknown_approval")
    deadline = record["expires_at"] if timeout is None else min(record["expires_at"], time.time() + timeout)
    event = _RESULT.get(approval_id)
    remaining = max(0.0, deadline - time.time())
    if event is not None:
        event.wait(remaining)
    if record["status"] == "pending":
        record["status"] = "expired"
        record["decision"] = "deny"
        record["reason"] = "timeout"
        record["decided_at"] = time.time()
        _audit({"event": "expired", "id": approval_id, "decision": "deny"})
        if event is not None:
            event.set()
    return record


def decide(approval_id: str, approved: bool, reason: str = "") -> Dict[str, Any]:
    record = _APPROVALS.get(approval_id)
    if record is None:
        raise LookupError("unknown_approval")
    if record["status"] != "pending":
        raise ValueError("already_decided")
    record["status"] = "approved" if approved else "denied"
    record["decision"] = "approve" if approved else "deny"
    record["reason"] = reason or ""
    record["decided_at"] = time.time()
    _audit({"event": "decided", "id": approval_id, "decision": record["decision"],
            "reason": record["reason"], "decided_at": record["decided_at"]})
    event = _RESULT.get(approval_id)
    if event is not None:
        event.set()
    return record


def pending() -> List[Dict[str, Any]]:
    now = time.time()
    out = []
    for record in _APPROVALS.values():
        if record["status"] == "pending" and record["expires_at"] > now:
            out.append(record)
    return out


def list_all() -> List[Dict[str, Any]]:
    return list(_APPROVALS.values())


def clear() -> None:
    with _LOCK:
        _APPROVALS.clear()
        _RESULT.clear()


def safety_hook(action: str, details: str = "", timeout: int = DEFAULT_TIMEOUT) -> bool:
    """A ``safety.CONFIRM_HOOK`` implementation: request, wait, return decision."""
    record = request("safety", action, details, timeout=timeout)
    final = wait(record["id"])
    return final["decision"] == "approve"
