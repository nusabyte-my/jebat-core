"""Telegram receiver for Warkah: long-poll getUpdates -> daemon webhook.

Unlike WhatsApp (own node gateway), Telegram's Bot API is natively
pull-based — no public webhook, no extra process. This runs as a
daemon thread inside the warkah daemon itself:

  getUpdates(offset, timeout=25) -> for each update:
    message.chat.id + message.text -> POST /api/tg/webhook
    (token-authed, same as every daemon route)

Degrade, never crash: no token -> thread exits silently, TG status
shows unpaired; network errors -> backoff and retry.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request

POLL_TIMEOUT_S = 25
BACKOFF_S = 5


class TelegramReceiver(threading.Thread):
    def __init__(self, token: str, daemon_url: str,
                 daemon_token: str = "") -> None:
        super().__init__(daemon=True, name="warkah-tg-receiver")
        self.token = token
        self.daemon_url = daemon_url.rstrip("/")
        self.daemon_token = daemon_token
        self.offset = 0
        self.stop_flag = threading.Event()

    def _get_updates(self) -> list[dict]:
        url = (f"https://api.telegram.org/bot{self.token}/getUpdates"
               f"?timeout={POLL_TIMEOUT_S}&offset={self.offset}")
        req = urllib.request.Request(url)
        if self.daemon_token:
            req.add_header("Authorization", f"Bearer {self.daemon_token}")
        with urllib.request.urlopen(req, timeout=POLL_TIMEOUT_S + 10) as r:
            data = json.loads(r.read() or b"{}")
        if not data.get("ok"):
            raise RuntimeError(f"getUpdates not ok: {str(data)[:200]}")
        return data.get("result", [])

    def _forward(self, chat_id, text) -> None:
        payload = json.dumps({"chat_id": str(chat_id), "text": text}).encode()
        req = urllib.request.Request(
            self.daemon_url + "/api/tg/webhook", data=payload, method="POST",
            headers={"Content-Type": "application/json"})
        if self.daemon_token:
            req.add_header("Authorization", f"Bearer {self.daemon_token}")
        with urllib.request.urlopen(req, timeout=30) as r:
            r.read()

    def run(self) -> None:
        while not self.stop_flag.is_set():
            try:
                for upd in self._get_updates():
                    self.offset = upd["update_id"] + 1
                    msg = upd.get("message") or upd.get("edited_message") or {}
                    chat = msg.get("chat", {})
                    text = msg.get("text") or msg.get("caption") or ""
                    if not text:
                        # Voice/photos/stickers carry no text: mark, don't drop.
                        # Silence is the only forbidden reply.
                        for kind in ("voice", "video_note", "audio", "photo",
                                   "video", "document", "sticker", "location",
                                   "contact", "poll"):
                            if msg.get(kind) is not None:
                                text = f"[telegram {kind}, no transcription yet]"
                                break
                    if chat.get("id") is not None and text:
                        self._forward(chat["id"], text)
            except Exception:  # noqa: BLE001 — poll loop never dies
                time.sleep(BACKOFF_S)


def start_receiver_if_token(daemon_url: str, daemon_token: str) -> TelegramReceiver | None:
    """Start the receiver thread when WARKAH_TG_TOKEN is set."""
    token = os.environ.get("WARKAH_TG_TOKEN", "")
    if not token:
        return None
    rx = TelegramReceiver(token, daemon_url, daemon_token)
    rx.start()
    return rx
