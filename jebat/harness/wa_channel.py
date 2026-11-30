"""WhatsApp client for Warkah: send work, receive proof.

The channel wiring (WARKAH-GTM.md §3, build order #6): a WhatsApp
message from the operator's paired number becomes a warkah run with
initiator=channel; the run's verdict and report path fold back as a
reply through the same router.

The wa-router contract (wa-router/app/main.py, proven live in the
Serambi/Erawan stacks):
  POST /api/v1/send  {"to": "+60...", "message": "..."}
  -> {"success": bool, "backend": "meta"|"baileys", ...}

This client is deliberately ONE FILE, stdlib only, degrade-never-crash:
if the router is unreachable the outbound queue retries on the next
tick; inbound is a webhook the warkah daemon exposes, so the phone
side needs only the router's send API.

Pairing model (v0): a single paired number per daemon, set via env
WARKAH_WA_ADMIN — every inbound message from that number is an
instruction; every other number gets a refusal reply (threat-before-
feature: an open WhatsApp listener that runs agent missions for any
sender is a remote-code-execution gift).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
from pathlib import Path
import urllib.request
from typing import Any

PAIR_TIMEOUT_S = 10


class WhatsAppChannel:
    """Outbound fold + inbound pairing gate, with persistent pairing.

    Pairing state lives in <workspace>/state/wa-pair.json — written by
    the baileys gateway when the phone scans the QR (the account that
    scans IS the admin). Falls back to env WARKAH_WA_ADMIN for the
    pre-gateway contract; the file wins when present. The daemon
    re-reads on every request, so a restart never loses pairing.
    """

    def __init__(self, router_url: str | None = None,
                 admin_number: str | None = None,
                 pair_file: str | Path | None = None) -> None:
        self.router_url = (router_url
                           or os.environ.get("WARKAH_WA_ROUTER", "http://127.0.0.1:8792"))
        self._pair_file = Path(pair_file) if pair_file else None
        self._env_admin = (admin_number
                           or os.environ.get("WARKAH_WA_ADMIN", ""))
        self.outbox: list[dict[str, Any]] = []  # retry queue

    def _pair_path(self) -> Path:
        if self._pair_file:
            return self._pair_file
        env = os.environ.get("WARKAH_WA_PAIR_FILE", "")
        if env:
            return Path(env)
        return Path.home() / ".warkah" / "wa-pair.json"

    def _read_pair(self) -> dict | None:
        try:
            return json.loads(self._pair_path().read_text())
        except (OSError, ValueError):
            return None

    @property
    def admin_numbers(self) -> list[str]:
        """All authorized senders: primary admin + co-admins from the
        pair file's 'admins' list. Digits-only canonical form."""
        rec = self._read_pair()
        nums: list[str] = []
        if rec:
            if rec.get("admin"):
                nums.append(str(rec["admin"]))
            for a in rec.get("admins", []):
                nums.append(str(a))
        if self._env_admin and self._env_admin not in nums:
            nums.append(self._env_admin)
        return [self._canon(n) for n in nums if n]

    @property
    def admin_number(self) -> str:
        rec = self._read_pair()
        if rec and rec.get("admin"):
            return str(rec["admin"])
        return self._env_admin

    def status(self) -> dict:
        rec = self._read_pair()
        admin = self.admin_number
        return {
            "whatsapp": "paired" if admin else "unpaired",
            "router": self.router_url,
            "admin": (admin[:4] + "…" + admin[-3:]) if admin else "(unset)",
            "paired_via": "file" if rec else ("env" if self._env_admin else None),
            "paired_at": rec.get("at") if rec else None,
            "outbox": len(self.outbox),
        }

    # ── outbound ─────────────────────────────────────────────────────
    def send(self, to: str, message: str) -> dict:
        """Send through wa-router; queue on failure, never raise."""
        body = json.dumps({"to": to, "message": message}).encode()
        req = urllib.request.Request(
            self.router_url.rstrip("/") + "/api/v1/send",
            data=body, method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=PAIR_TIMEOUT_S) as r:
                res = json.loads(r.read() or b"{}")
            if not res.get("success"):
                self.outbox.append({"to": to, "message": message,
                                    "ts": time.time()})
                return {"ok": False, "queued": True, "detail": res}
            return {"ok": True, "detail": res}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            self.outbox.append({"to": to, "message": message, "ts": time.time()})
            return {"ok": False, "queued": True, "error": str(exc)}

    def flush(self) -> dict:
        """Retry the outbox; return how many went out."""
        sent = 0
        remaining: list[dict] = []
        for item in self.outbox:
            res = self._send_now(item["to"], item["message"])
            if res:
                sent += 1
            else:
                remaining.append(item)
        self.outbox = remaining
        return {"ok": True, "sent": sent, "queued": len(remaining)}

    def _send_now(self, to: str, message: str) -> bool:
        body = json.dumps({"to": to, "message": message}).encode()
        req = urllib.request.Request(
            self.router_url.rstrip("/") + "/api/v1/send",
            data=body, method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=PAIR_TIMEOUT_S) as r:
                res = json.loads(r.read() or b"{}")
            return bool(res.get("success"))
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    # ── inbound gate ─────────────────────────────────────────────────
    @staticmethod
    def _canon(number: str) -> str:
        """Canonical phone compare: digits only (+6012 vs 6012 vs
        012 with country handled by the paired value's shape)."""
        return "".join(c for c in (number or "") if c.isdigit())

    def gate_inbound(self, sender: str, text: str) -> dict:
        """Decide what an inbound message may do.

        v0 rules (threat-before-feature):
        - unpaired daemon: refuse everything, tell the operator to pair
        - non-admin sender: refuse, do not disclose capabilities
        - admin: instruction; warkah turns it into a channel-initiated
          run. Sender comparison is digits-only so +6012 / 6012 match.
        - one mission at a time is the natural rate guard: start_run's
          single-mission lock serializes any admin flood.
        """
        if not self.admin_number:
            return {"action": "refuse",
                    "reply": "Warkah is not paired with a number yet. "
                             "Pair via WARKAH_WA_ADMIN."}
        if self._canon(sender) not in self.admin_numbers:
            return {"action": "refuse",
                    "reply": "Not authorized."}
        text = (text or "").strip()
        if not text:
            return {"action": "refuse", "reply": "Empty instruction."}
        if len(text) > 500:
            return {"action": "refuse",
                    "reply": "Instruction too long (max 500 chars)."}
        return {"action": "run", "task": text, "initiator": "channel"}
