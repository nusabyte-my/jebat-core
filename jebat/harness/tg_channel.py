"""Telegram channel for Warkah: pair by code, run missions, fold verdicts.

The second channel (after WhatsApp), same sovereign pattern:

- Pairing: operator runs `jebat warkah tg-pair` -> a 6-char code is
  minted and stored (tg-pair.json, pending). The operator messages
  their bot `/start <code>` in Telegram; the receiver forwards the
  update to the daemon webhook, the gate matches the code, and the
  chat id becomes the authorized admin (persisted; code consumed).
- Gate: unpaired -> refuse with pairing instructions; non-admin chat
  -> refuse with zero capability disclosure; admin chat -> mission,
  one at a time (same single-mission lock as WA).
- Outbound: verdict replies go straight to the Bot API sendMessage
  (no outbox-retry queue needed — Telegram is reliable; a failure
  returns the error, never raises).

Token lives in WARKAH_TG_TOKEN (env / providers.env), NEVER in the
repo or memory files.
"""
from __future__ import annotations

import json
import os
import secrets
import time
import urllib.request
from pathlib import Path
from typing import Any

PAIR_TIMEOUT_S = 10
PAIR_EXPIRY_S = 600  # a minted pairing code dies after 10 minutes


def _code_expired(created: str) -> bool:
    """True when a minted code's ISO timestamp is older than PAIR_EXPIRY_S."""
    if not created:
        return True
    try:
        minted = time.mktime(time.strptime(created, "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return True
    return time.time() - minted > PAIR_EXPIRY_S


def _canon_chat(chat_id: Any) -> str:
    """Canonical chat id: digits only (Telegram ids are numeric)."""
    return "".join(c for c in str(chat_id or "") if c.isdigit())


class TelegramChannel:
    """Pairing gate + Bot API send for one Telegram bot."""

    def __init__(self, token: str | None = None,
                 pair_file: str | Path | None = None) -> None:
        self.token = (token
                      or os.environ.get("WARKAH_TG_TOKEN", ""))
        self._pair_file = Path(pair_file) if pair_file else None
        self.bot_name: str | None = None  # set by get_me probe

    # ── pairing state ───────────────────────────────────────────────
    def _pair_path(self) -> Path:
        if self._pair_file:
            return self._pair_file
        env = os.environ.get("WARKAH_TG_PAIR_FILE", "")
        if env:
            return Path(env)
        return Path.home() / ".warkah" / "tg-pair.json"

    def _read_pair(self) -> dict | None:
        try:
            return json.loads(self._pair_path().read_text())
        except (OSError, ValueError):
            return None

    def mint_pair_code(self) -> dict:
        """Mint a pending pairing code (the `tg-pair` CLI verb)."""
        code = secrets.token_hex(3)  # 6 hex chars
        rec = {"pending_code": code, "created": _now_iso()}
        p = self._pair_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        # keep an existing admin across re-pairing
        prev = self._read_pair() or {}
        rec["admin"] = prev.get("admin")
        p.write_text(json.dumps(rec, indent=2))
        return {"ok": True, "code": code,
                "instruction": f"Message your bot: /start {code}"}

    def consume_pair_code(self, chat_id: Any, text: str) -> dict:
        """Complete pairing when the admin sends /start <code>."""
        rec = self._read_pair() or {}
        pending = rec.get("pending_code") or ""
        supplied = (text or "").strip().split()[-1].lower() if text else ""
        supplied = supplied.split("@")[0]  # /start CODE@bot in groups
        if not pending or supplied != str(pending).lower():
            return {"action": "refuse", "reply": "Pairing code mismatch."}
        # Expiry: a minted code left lying is a standing invitation. A code
        # older than PAIR_EXPIRY_S is refused and cleared.
        if _code_expired(rec.get("created", "")):
            rec.pop("pending_code", None)
            self._pair_path().write_text(json.dumps(rec, indent=2))
            return {"action": "refuse",
                    "reply": "Pairing code expired — run `jebat warkah "
                             "tg-pair` again."}
        canon = _canon_chat(chat_id)
        if not canon:
            return {"action": "refuse", "reply": "Unknown chat."}
        rec["admin"] = canon
        rec["paired_at"] = _now_iso()
        rec.pop("pending_code", None)
        self._pair_path().write_text(json.dumps(rec, indent=2))
        return {"action": "paired", "reply": "Paired ✓ — send a mission."}

    # ── gate ─────────────────────────────────────────────────────────
    def gate_inbound(self, chat_id: Any, text: str) -> dict:
        """Decide what an inbound Telegram update may do.

        Pairing flow first (any chat may present a code), then the
        same posture as WA: unpaired refuses, non-admin refuses with
        no disclosure, admin text becomes a channel mission.
        """
        text = (text or "").strip()
        if text.startswith("/start"):
            if len(text.split()) < 2:
                rec = self._read_pair() or {}
                if rec.get("admin") and _canon_chat(chat_id) == str(rec.get("admin")):
                    return {"action": "refuse",
                            "reply": "Already paired — send a mission."}
                # Bare /start carries no code: point at pairing, don't cry mismatch.
                return {"action": "refuse",
                        "reply": "Warkah is not paired. Run `jebat warkah tg-pair` "
                               "and send the code here: /start <code>."}
            return self.consume_pair_code(chat_id, text)
        rec = self._read_pair() or {}
        admin = rec.get("admin")
        if not admin:
            return {"action": "refuse",
                    "reply": "Warkah is not paired. Run `jebat warkah tg-pair` "
                             "and send the code here."}
        if _canon_chat(chat_id) != str(admin):
            return {"action": "refuse", "reply": "Not authorized."}
        if not text:
            return {"action": "refuse", "reply": "Empty instruction."}
        if len(text) > 500:
            return {"action": "refuse",
                    "reply": "Instruction too long (max 500 chars)."}
        if text.startswith("/"):
            return {"action": "refuse", "reply": "Unknown command."}
        return {"action": "run", "task": text, "initiator": "channel",
                "chat_id": str(admin)}

    # ── outbound ─────────────────────────────────────────────────────
    def _api(self, method: str, payload: dict) -> dict:
        if not self.token:
            return {"ok": False, "error": "no WARKAH_TG_TOKEN set"}
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=PAIR_TIMEOUT_S) as r:
                return json.loads(r.read() or b"{}")
        except Exception as exc:  # noqa: BLE001 — never raise to the loop
            return {"ok": False, "error": str(exc)}

    def send(self, chat_id: Any, message: str) -> dict:
        """Flat result: ok (bool) + error (str) — same shape for
        missing-token, network failure, and Telegram API error."""
        res = self._api("sendMessage", {"chat_id": _canon_chat(chat_id),
                                        "text": message[:4000]})
        if res.get("ok"):
            return {"ok": True}
        return {"ok": False, "error": str(res.get("error", "send failed"))}

    def send_voice(self, chat_id: Any, ogg: bytes) -> dict:
        """Deliver a voice-note reply. Text fallback lives with the caller."""
        if not self.token:
            return {"ok": False, "error": "no WARKAH_TG_TOKEN set"}
        import uuid as _uuid
        boundary = "----warkahvoice" + _uuid.uuid4().hex
        body = bytearray()
        body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f"name=\"chat_id\"\r\n\r\n{_canon_chat(chat_id)}\r\n").encode()
        body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f"name=\"voice\"; filename=\"reply.ogg\"\r\n"
                 f"Content-Type: audio/ogg\r\n\r\n").encode()
        body += bytes(ogg) + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/sendVoice",
            data=bytes(body), method="POST",
            headers={"Content-Type":
                     f"multipart/form-data; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                res = json.loads(r.read() or b"{}")
        except Exception as exc:  # noqa: BLE001 — never raise to the loop
            return {"ok": False, "error": str(exc)}
        if res.get("ok"):
            return {"ok": True}
        return {"ok": False, "error": str(res.get("description",
                                                 "sendVoice failed"))}

    def synth_voice(self, text: str) -> bytes:
        """Hang Tuah speaks: edge-tts (WARKAH_TTS_VOICE) + ffmpeg opus.
        Raises on any failure — the caller falls back to text."""
        import os as _os
        import subprocess as _sp
        import tempfile as _tf
        voice = _os.environ.get("WARKAH_TTS_VOICE", "en-US-GuyNeural")
        text = (text or "").strip()[:1200]
        if not text:
            raise RuntimeError("nothing to speak")
        with _tf.TemporaryDirectory(prefix="warkah-tts-") as d:
            mp3 = _os.path.join(d, "t.mp3")
            ogg = _os.path.join(d, "t.ogg")
            r1 = _sp.run(["edge-tts", "--voice", voice, "--text", text,
                          "--write-media", mp3],
                         capture_output=True, timeout=90)
            if r1.returncode != 0:
                raise RuntimeError(
                    f"edge-tts failed: "
                    f"{r1.stderr.decode(errors='replace')[:150]}")
            r2 = _sp.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3,
                          "-c:a", "libopus", "-b:a", "48k", ogg],
                         capture_output=True, timeout=90)
            if r2.returncode != 0:
                raise RuntimeError("ffmpeg opus encode failed")
            with open(ogg, "rb") as f:
                blob = f.read()
        if not blob:
            raise RuntimeError("empty voice note")
        return blob

    def get_me(self) -> dict:
        if not self.token:
            return {"ok": False, "error": "no token"}
        res = self._api("getMe", {})
        if res.get("ok"):
            self.bot_name = res.get("result", {}).get("username")
        return res

    def status(self) -> dict:
        rec = self._read_pair() or {}
        admin = rec.get("admin")
        return {
            "telegram": "paired" if admin else
                        ("pending" if rec.get("pending_code") else "unpaired"),
            "bot": self.bot_name or "(unknown — token probe not run)",
            "admin_chat": (str(admin)[:4] + "…" + str(admin)[-3:]) if admin else None,
            "paired_at": rec.get("paired_at"),
            "outbox": 0,
        }


def _now_iso() -> str:
    import time

    return time.strftime("%Y-%m-%dT%H:%M:%S")
