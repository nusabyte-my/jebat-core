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

MEDIA_TIMEOUT_S = 30
STT_TIMEOUT_S = 90
VISION_TIMEOUT_S = 90
MAX_MEDIA_BYTES = int(os.environ.get("WARKAH_MEDIA_MAX_MB", "20")) * 1024 * 1024

UA = {"User-Agent": "Warkah/0.1 (Telegram channel receiver)"}


def _stt_model() -> str:
    return os.environ.get("WARKAH_STT_MODEL", "whisper-large-v3-turbo")
def _vision_chain() -> list[tuple[str, str, str]]:
    """(base, model, key): NIM nemotron VL, verified live including the
    image_url content part. Groq carries no vision model on this key
    (scout delisted -> 404), so no second hop. Override via
    WARKAH_VISION_BASE / WARKAH_VISION_MODEL."""
    nim_key = os.environ.get("NVIDIA_NIM_API_KEY", "")
    if not nim_key:
        return []
    return [(
        os.environ.get("WARKAH_VISION_BASE",
                       "https://integrate.api.nvidia.com/v1"),
        os.environ.get("WARKAH_VISION_MODEL",
                       "nvidia/nemotron-3.5-super-vl-120b-a12b"),
        nim_key)]


def _tg_api(token: str, method: str, payload: dict | None = None,
            timeout: int = MEDIA_TIMEOUT_S) -> dict:
    data = json.dumps(payload or {}).encode() if payload is not None else None
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=data, method="POST",
        headers={"Content-Type": "application/json", **UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read() or b"{}")
    if not out.get("ok"):
        raise RuntimeError(f"tg {method} not ok: {str(out)[:150]}")
    return out["result"]


def _download_media(token: str, file_id: str) -> tuple[bytes, str]:
    """getFile + download, size-capped. Returns (bytes, remote suffix)."""
    info = _tg_api(token, "getFile", {"file_id": file_id})
    path = info.get("file_path", "")
    if not path:
        raise RuntimeError("getFile returned no path")
    url = f"https://api.telegram.org/file/bot{token}/{path}"
    dreq = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(dreq, timeout=MEDIA_TIMEOUT_S) as r:
        blob = r.read(MAX_MEDIA_BYTES + 1)
    if len(blob) > MAX_MEDIA_BYTES:
        raise RuntimeError("media exceeds size cap")
    return blob, os.path.splitext(path)[1] or ".bin"


def _multipart(field: str, filename: str, blob: bytes, mime: str,
               fields: dict[str, str]) -> tuple[bytes, str]:
    import uuid as _uuid
    boundary = "----warkah" + _uuid.uuid4().hex
    body = bytearray()
    for k, v in fields.items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f"name=\"{k}\"\r\n\r\n{v}\r\n").encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
             f"filename=\"{filename}\"\r\nContent-Type: {mime}\r\n\r\n").encode()
    body += blob + f"\r\n--{boundary}--\r\n".encode()
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def _transcribe_voice(groq_key: str, blob: bytes, suffix: str) -> str:
    """Groq Whisper STT. Returns the speaker's plain words; raises on failure."""
    # Groq validates uploads by filename extension: Telegram voice arrives
    # as .oga (Opus-in-Ogg, byte-identical to .ogg) which Groq rejects by
    # name. Present it under an accepted extension; bytes untouched.
    ext = ".ogg" if suffix == ".oga" else suffix
    mime = "audio/ogg" if ext == ".ogg" else "application/octet-stream"
    # Deterministic transcription (temperature 0 curbs Whisper's habit of
    # inventing words on silence/short clips). Optional language hint via
    # WARKAH_STT_LANGUAGE (e.g. ms, en) — unset means auto-detect.
    fields = {"model": _stt_model(), "temperature": "0.0"}
    lang = os.environ.get("WARKAH_STT_LANGUAGE", "").strip()
    if lang:
        fields["language"] = lang
    body, ctype = _multipart("file", "voice" + ext, blob, mime, fields)
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        data=body, method="POST",
        headers={"Content-Type": ctype, "Authorization": f"Bearer {groq_key}",
                 **UA})
    with urllib.request.urlopen(req, timeout=STT_TIMEOUT_S) as r:
        out = json.loads(r.read() or b"{}")
    text = (out.get("text") or "").strip()
    if not text:
        raise RuntimeError("empty transcription")
    return text


def _describe_image(groq_key: str, blob: bytes) -> str:
    """Vision via NIM nemotron VL: what is in the picture, two sentences,
    quote any text. groq_key kept for signature compat (unused)."""
    import base64 as _b64
    data_uri = "data:image/jpeg;base64," + _b64.b64encode(blob).decode()
    payload = {
        "temperature": 0.2,
        # Reasoning models think before answering: 300 truncates to
        # reasoning-only. Room for thought + the two sentences.
        "max_tokens": 1200,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text",
                 "text": "Describe what is in this picture in two sentences. "
                         "If text appears, quote it exactly."},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        }],
    }
    last_error: Exception = RuntimeError("no vision endpoint configured")
    for base, model, key in _vision_chain():
        body = dict(payload, model=model)
        req = urllib.request.Request(
            base.rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {key}", **UA})
        try:
            with urllib.request.urlopen(req, timeout=VISION_TIMEOUT_S) as r:
                out = json.loads(r.read() or b"{}")
        except Exception as exc:
            last_error = exc
            continue
        try:
            message = out["choices"][0]["message"]
            # Nemotron is a reasoning model: the answer often lands in
            # reasoning_content with content null. Take either.
            content = (message.get("content")
                       or message.get("reasoning_content")
                       or message.get("reasoning") or "")
        except (KeyError, IndexError, TypeError):
            last_error = RuntimeError(f"vision no content: {str(out)[:150]}")
            continue
        if content.strip():
            return content.strip()
    raise last_error


def _extract_media_text(token: str, msg: dict) -> str:
    """User words however they arrive: text, caption, voice transcription,
    or image description. Raises when nothing usable (caller marks it)."""
    text = (msg.get("text") or "").strip()
    if text:
        return text
    caption = (msg.get("caption") or "").strip()
    groq_key = os.environ.get("GROQ_API_KEY", "")
    # Voice/audio first: the keeper talks to Hang Tuah.
    for kind in ("voice", "audio", "video_note"):
        media = msg.get(kind)
        if isinstance(media, dict) and media.get("file_id") and groq_key:
            blob, suffix = _download_media(token, media["file_id"])
            text = _transcribe_voice(groq_key, blob, suffix)
            if kind == "audio" and caption:
                text += "\n" + caption
            return text
    photo = msg.get("photo") or []
    if isinstance(photo, list) and photo and groq_key:
        biggest = max(photo, key=lambda p: p.get("file_size", 0))
        if biggest.get("file_id"):
            blob, _ = _download_media(token, biggest["file_id"])
            desc = "[photo: " + _describe_image(groq_key, blob) + "]"
            return desc + ("\n" + caption if caption else "")
    sticker = msg.get("sticker")
    if isinstance(sticker, dict) and groq_key:
        if sticker.get("file_id") and not (sticker.get("is_video")
                                           or sticker.get("is_animated")):
            blob, _ = _download_media(token, sticker["file_id"])
            return "[sticker: " + _describe_image(groq_key, blob) + "]"
    if caption:
        return caption
    raise RuntimeError("no text, transcription, or describable media")


def _msg_kind(msg: dict) -> str:
    """Origin of the words: voice notes earn voice answers, all else text."""
    for kind in ("voice", "video_note", "audio"):
        media = msg.get(kind)
        if isinstance(media, dict) and media.get("file_id"):
            return "voice"
    return "text"


class TelegramReceiver(threading.Thread):
    def __init__(self, token: str, daemon_url: str,
                 daemon_token: str = "",
                 state_dir: str | None = None) -> None:
        super().__init__(daemon=True, name="warkah-tg-receiver")
        self.token = token
        self.daemon_url = daemon_url.rstrip("/")
        self.daemon_token = daemon_token
        self.offset = 0
        self._offset_file: str | None = None
        if state_dir is not None:
            try:
                os.makedirs(str(state_dir), exist_ok=True)
                self._offset_file = os.path.join(str(state_dir), "tg_offset")
                with open(self._offset_file) as f:
                    self.offset = int((f.read() or "0").strip())
            except (OSError, ValueError):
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

    def _forward(self, chat_id, text, kind: str = "text",
                 update_id: str = "") -> None:
        # Generous timeout: the daemon's decision round can exceed 30s
        # (confer ~33s). A short timeout here IS the duplicate-delivery
        # bug — offset never advances, Telegram redelivers, runs twice.
        payload = json.dumps({"chat_id": str(chat_id), "text": text,
                              "kind": kind,
                              "update_id": str(update_id)}).encode()
        req = urllib.request.Request(
            self.daemon_url + "/api/tg/webhook", data=payload, method="POST",
            headers={"Content-Type": "application/json"})
        if self.daemon_token:
            req.add_header("Authorization", f"Bearer {self.daemon_token}")
        with urllib.request.urlopen(req, timeout=300) as r:
            r.read()

    def run(self) -> None:
        while not self.stop_flag.is_set():
            try:
                for upd in self._get_updates():
                    self.offset = upd["update_id"] + 1
                    msg = upd.get("message") or upd.get("edited_message") or {}
                    chat = msg.get("chat", {})
                    if chat.get("id") is None:
                        continue
                    try:
                        text = _extract_media_text(self.token, msg)
                        kind = _msg_kind(msg)
                    except Exception as exc:
                        # Transcription/vision failed or no key: mark, don't drop.
                        # Cause goes to the daemon log only (never the chat).
                        import urllib.parse as _up
                        url = getattr(exc, "url", "") or ""
                        host = _up.urlparse(url).hostname or "?"
                        tail = _up.urlparse(url).path.rsplit("/", 1)[-1]
                        body = ""
                        try:
                            fp = getattr(exc, "fp", None)
                            if fp is not None:
                                body = (fp.read(300) or b"").decode("utf-8",
                                                                  "replace")
                        except Exception:
                            pass
                        keys = sorted(k for k in msg if k != "chat")
                        print(f"warkah-tg media fallback keys={keys} "
                            f"err={type(exc).__name__}:{str(exc)[:120]} "
                            f"at={host}/{tail} upstream={body[:200]}",
                            flush=True)
                        kind = next((k for k in ("voice", "video_note", "audio",
                                                "photo", "video", "document",
                                                "sticker", "location",
                                                "contact", "poll")
                                   if msg.get(k) is not None), "media")
                        text = f"[telegram {kind}, no transcription yet]"
                    self._forward(chat["id"], text, kind,
                                  update_id=upd["update_id"])
                    if self._offset_file is not None:
                        try:
                            with open(self._offset_file, "w") as f:
                                f.write(str(self.offset))
                        except OSError:
                            pass
            except Exception:  # noqa: BLE001 — poll loop never dies
                time.sleep(BACKOFF_S)


def start_receiver_if_token(daemon_url: str, daemon_token: str,
                            state_dir: str | None = None) -> TelegramReceiver | None:
    """Start the receiver thread when WARKAH_TG_TOKEN is set."""
    token = os.environ.get("WARKAH_TG_TOKEN", "")
    if not token:
        return None
    rx = TelegramReceiver(token, daemon_url, daemon_token,
                           state_dir=state_dir)
    rx.start()
    return rx
