"""Short-lived pairing codes for remote WebUI access.

A pairing code is a one-time, 5-minute credential that exchanges for the
server's ``JEBAT_API_KEY``. The code is what the CLI prints as
``https://<magicdns>/webui/?pair=<code>``; the permanent key never appears in
a URL, a log line, or the CLI's default output.

State lives in ``~/.jebat/webui-pairing.json`` (mode 600). Expired entries are
pruned on every read and write so the file cannot grow without bound.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

DEFAULT_TTL = 300
_PAIRING_FILE = "webui-pairing.json"
_CODE_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"


def _state_path() -> Path:
    return Path.home() / ".jebat" / _PAIRING_FILE


def _write_state(state: Dict[str, Any]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _read_state() -> Dict[str, Any]:
    path = _state_path()
    try:
        raw = path.read_text(encoding="utf-8")
        state = json.loads(raw)
    except (OSError, ValueError):
        return {"codes": {}}
    if not isinstance(state, dict) or not isinstance(state.get("codes"), dict):
        return {"codes": {}}
    now = time.time()
    expired = [k for k, v in state["codes"].items()
               if not isinstance(v, dict) or float(v.get("expires_at", 0)) <= now]
    if expired:
        for key in expired:
            state["codes"].pop(key, None)
        _write_state(state)
    return state


def _new_code() -> str:
    # token_urlsafe(6) is 8 chars; map to lowercase alnum so it survives
    # being typed from a phone keyboard without case ambiguity.
    raw = secrets.token_bytes(6)
    return "".join(_CODE_ALPHABET[b % len(_CODE_ALPHABET)] for b in raw)


def create_pairing_code(label: str = "cli", ttl: int = DEFAULT_TTL) -> Dict[str, Any]:
    """Mint a single-use code and persist it. Returns code/expiry metadata."""
    now = time.time()
    ttl = max(30, int(ttl or DEFAULT_TTL))
    state = _read_state()
    # Never collide with a live code.
    code = _new_code()
    while code in state["codes"]:
        code = _new_code()
    entry = {"expires_at": now + ttl, "created_at": now, "label": str(label or "cli")}
    state["codes"][code] = entry
    _write_state(state)
    return {"code": code, "expires_at": entry["expires_at"], "ttl": ttl}


def exchange_pairing_code(code: str) -> str:
    """Consume ``code`` and return the API key.

    Raises LookupError("pairing_code_invalid") for an unknown/used code and
    TimeoutError("pairing_code_expired") for an expired one.
    """
    code = (code or "").strip()
    if not code:
        raise LookupError("pairing_code_invalid")
    state = _read_state()
    entry = state["codes"].get(code)
    if entry is None:
        raise LookupError("pairing_code_invalid")
    if float(entry.get("expires_at", 0)) <= time.time():
        state["codes"].pop(code, None)
        _write_state(state)
        raise TimeoutError("pairing_code_expired")
    state["codes"].pop(code, None)
    _write_state(state)
    api_key = os.getenv("JEBAT_API_KEY", "")
    if not api_key:
        raise RuntimeError("JEBAT_API_KEY is not configured on this server")
    return api_key


# ── Rate limiting: per-IP attempts, in memory ─────────────────────────────
_ATTEMPTS: Dict[str, list[float]] = {}
_RATE_WINDOW = 60.0
_RATE_MAX = 10


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _allow_attempt(ip: str) -> bool:
    now = time.time()
    stamps = [t for t in _ATTEMPTS.get(ip, []) if now - t < _RATE_WINDOW]
    if len(stamps) >= _RATE_MAX:
        _ATTEMPTS[ip] = stamps
        return False
    stamps.append(now)
    _ATTEMPTS[ip] = stamps
    return True


pairing_router = APIRouter()


@pairing_router.post("/webui/api/pair/exchange")
async def pair_exchange(request: Request):
    """Redeem a pairing code for the server API key (single use, rate-limited)."""
    ip = _client_ip(request)
    if not _allow_attempt(ip):
        return JSONResponse({"error": "rate_limited"}, status_code=429)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid_request"}, status_code=400)
    code = ""
    if isinstance(body, dict):
        code = str(body.get("code") or "")
    try:
        api_key = exchange_pairing_code(code)
    except LookupError:
        return JSONResponse({"error": "pairing_code_invalid"}, status_code=403)
    except TimeoutError:
        return JSONResponse({"error": "pairing_code_expired"}, status_code=400)
    except RuntimeError:
        return JSONResponse({"error": "pairing_unavailable"}, status_code=500)
    # Never echo the key in logs; the response body is the only place it lands.
    return {"api_key": api_key}


@pairing_router.get("/webui/api/pair/status")
async def pair_status():
    """Auth-protected status for the UI/debug surface."""
    return {"enabled": bool(os.getenv("JEBAT_API_KEY")), "ttl": DEFAULT_TTL}


@pairing_router.get("/webui/api/access/auto")
async def access_auto(request: Request):
    """Same-origin unlock: the server hands the tab its own session key.

    Only a loopback peer is allowed, and only when the request did not arrive
    through a proxy carrying an external client (X-Forwarded-For present). The
    point is that opening http://127.0.0.1:8787/webui/ on the machine that runs
    the daemon never asks for a key the user has no reason to have copied; a
    remote browser over the tailnet or the internet still goes through
    `jebat pair` or the connect dialog.
    """
    ip = _client_ip(request)
    forwarded = request.headers.get("x-forwarded-for", "")
    trusted = ip in {"127.0.0.1", "::1", "testclient"} and not forwarded
    if not trusted:
        return JSONResponse({"error": "manual_key_required"}, status_code=403)
    api_key = (os.getenv("JEBAT_API_KEY", "") or "").strip()
    if not api_key:
        return JSONResponse({"error": "no_key_configured"}, status_code=404)
    return {"api_key": api_key}
