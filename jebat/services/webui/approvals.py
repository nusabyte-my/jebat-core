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
import os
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
    try:
        relay(record)
    except Exception:  # noqa: BLE001 -- relay failure must not block the request
        pass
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


# ── Multi-channel relay (T13) ──────────────────────────────────────────────
# An approval can be answered from a phone as well as the browser. Each
# channel is a small (name, send_fn) pair; a send_fn receives the record and
# returns True when the message was delivered. Nothing here sends anything
# unless a channel is registered, and every failure leaves the approval
# pending (the browser inbox still works).

_CHANNELS: List[Dict[str, Any]] = []
_RELAYED: set[str] = set()


def register_channel(name: str, send: Any) -> None:
    """Register a relay channel. ``send(record) -> bool``."""
    _CHANNELS.append({"name": name, "send": send})


def clear_channels() -> None:
    _CHANNELS.clear()
    _RELAYED.clear()


def relay(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Offer a pending approval to every registered channel."""
    results: List[Dict[str, Any]] = []
    if record["id"] in _RELAYED:
        return results
    if record["status"] != "pending":
        return results
    if not _CHANNELS:
        register_default_channels()
    for channel in list(_CHANNELS):
        try:
            sent = bool(channel["send"](record))
            results.append({"channel": channel["name"], "sent": sent})
        except Exception as exc:  # noqa: BLE001 -- a dead channel must not block
            results.append({"channel": channel["name"], "sent": False, "error": str(exc)})
    if any(r.get("sent") for r in results):
        _RELAYED.add(record["id"])
        _audit({"event": "relayed", "id": record["id"], "results": results})
    return results


def telegram_channel(chat_id: str | None = None) -> Any:
    """A send_fn for the Telegram bot (WARKAH_TG_TOKEN) from the warkah harness."""
    def send(record: Dict[str, Any]) -> bool:
        from jebat.harness.tg_channel import TelegramChannel

        channel = TelegramChannel()
        target = chat_id or os.environ.get("WARKAH_TG_CHAT", "0")
        text = (
            f"[JEBAT approval] {record['kind']}: {record['summary']}\n"
            f"id={record['id']}\n"
            f"reply /approve {record['id']} or /deny {record['id']}"
        )
        result = channel.send(target, text)
        return bool(result.get("ok"))

    return send


def ntfy_channel(topic: str | None = None, url: str | None = None) -> Any:
    """A send_fn for ntfy.sh or a self-hosted ntfy server (WARKAH_NTFY_URL)."""
    def send(record: Dict[str, Any]) -> bool:
        base = (url or os.environ.get("WARKAH_NTFY_URL") or "").rstrip("/")
        target = topic or os.environ.get("WARKAH_NTFY_TOPIC") or ""
        if not base or not target:
            return False
        import urllib.request

        body = json.dumps({
            "title": f"JEBAT approval: {record['kind']}",
            "message": f"{record['summary']} (id={record['id']})",
            "priority": 4,
        }).encode()
        req = urllib.request.Request(f"{base}/{target}", data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300

    return send


def webhook_channel(url: str | None = None) -> Any:
    """A generic JSON webhook send_fn (WARKAH_APPROVAL_WEBHOOK)."""
    def send(record: Dict[str, Any]) -> bool:
        target = url or os.environ.get("WARKAH_APPROVAL_WEBHOOK") or ""
        if not target:
            return False
        import urllib.request

        payload = json.dumps({"event": "approval.required", "approval": record}).encode()
        req = urllib.request.Request(target, data=payload,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300

    return send


def register_default_channels() -> None:
    """Register whatever channels are configured in the environment.

    Called lazily from the request path so a fresh process needs no setup
    step; an unset channel simply is not registered.
    """
    if _CHANNELS:
        return
    if os.environ.get("WARKAH_TG_TOKEN") and os.environ.get("WARKAH_TG_CHAT"):
        register_channel("telegram", telegram_channel())
    if os.environ.get("WARKAH_WA_URL") and os.environ.get("WARKAH_WA_PHONE"):
        register_channel("whatsapp", whatsapp_channel())
    if os.environ.get("WARKAH_NTFY_URL") and os.environ.get("WARKAH_NTFY_TOPIC"):
        register_channel("ntfy", ntfy_channel())
    if os.environ.get("WARKAH_APPROVAL_WEBHOOK"):
        register_channel("webhook", webhook_channel())


def whatsapp_channel(phone: str | None = None) -> Any:
    """A send_fn over the warkah WhatsApp gateway (local HTTP)."""
    def send(record: Dict[str, Any]) -> bool:
        url = os.environ.get("WARKAH_WA_URL", "")
        target = phone or os.environ.get("WARKAH_WA_PHONE", "")
        if not url or not target:
            return False
        import urllib.request

        payload = json.dumps({"to": target, "message": f"[JEBAT approval] {record['summary']} ({record['id']})"}).encode()
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300

    return send


def clear() -> None:
    with _LOCK:
        _APPROVALS.clear()
        _RESULT.clear()


def safety_hook(action: str, details: str = "", timeout: int = DEFAULT_TIMEOUT) -> bool:
    """A ``safety.CONFIRM_HOOK`` implementation: request, wait, return decision."""
    record = request("safety", action, details, timeout=timeout)
    final = wait(record["id"])
    return final["decision"] == "approve"


# ── MCP safety gate + pentest approval queue bridge (T8 completion) ────────
# The MCP server returns ``status: approval_required`` for confirm/dangerous
# calls; the pentest autonomy holds actions in its ApprovalQueue. Both are
# surfaced here so one inbox answers every pending gate.

_CONFIRMED_MCP: Dict[str, Dict[str, Any]] = {}


def request_mcp(tool_name: str, safety_tier: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Record an MCP tool call that needs approval before it may execute."""
    import hashlib

    digest = hashlib.sha256(
        json.dumps([tool_name, arguments], sort_keys=True, default=str).encode()
    ).hexdigest()[:16]
    existing = _CONFIRMED_MCP.get(digest)
    if existing is not None:
        return existing
    record = request(
        kind="mcp",
        summary=f"MCP tool '{tool_name}' requires {safety_tier} approval",
        detail=json.dumps(arguments, default=str)[:2000],
        meta={"tool": tool_name, "safety_tier": safety_tier, "digest": digest},
    )
    _CONFIRMED_MCP[digest] = record
    return record


def mcp_approved(tool_name: str, arguments: Dict[str, Any]) -> bool:
    """True when this exact call was approved in the inbox (not expired)."""
    import hashlib

    digest = hashlib.sha256(
        json.dumps([tool_name, arguments], sort_keys=True, default=str).encode()
    ).hexdigest()[:16]
    record = _CONFIRMED_MCP.get(digest)
    return bool(record and record.get("decision") == "approve")


def pending_pentest() -> List[Dict[str, Any]]:
    """Pending rows from the pentest ApprovalQueue (JSONL), read-only."""
    try:
        from jebat.features.pentest.approvals import ApprovalQueue, default_path

        return ApprovalQueue(default_path()).pending()
    except Exception:  # noqa: BLE001 -- no queue yet is not an error
        return []


def decide_pentest(rid: str, approved: bool, by: str = "webui", note: str = "") -> Dict[str, Any]:
    """Decide a pentest queue row (delegates to the existing ApprovalQueue)."""
    from jebat.features.pentest.approvals import ApprovalQueue, default_path

    queue = ApprovalQueue(default_path())
    ok = queue.decide(rid, approved, by=by, note=note)
    if not ok:
        raise LookupError("unknown_approval")
    return {"id": rid, "decision": "approve" if approved else "deny", "by": by}
