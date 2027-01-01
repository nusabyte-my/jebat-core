"""``jebat vault`` — create and manage per-user vaults on vault.jebat.online.

The vault host exposes tenant management behind the default (legacy) vault
token: ``POST /api/tenants {"name"}`` returns the new tenant's token once.
This command talks to that API; the token is read from ``JEBAT_VAULT_TOKEN``
or ``~/.jebat/vault-token`` (never printed except the freshly issued user
token, which the operator must hand to the user).

    jebat vault new <name>      create a vault; prints the user's URL + token
    jebat vault list            list vaults on this host
    jebat vault del <name>
    jebat vault url <name>      print the entry URL (same host for every tenant)
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

DEFAULT_URL = os.environ.get("JEBAT_VAULT_URL", "https://vault.jebat.online")


def _token() -> str:
    tok = os.environ.get("JEBAT_VAULT_TOKEN", "").strip()
    if tok:
        return tok
    for path in (
        Path.home() / ".jebat" / "vault-token",
        Path("/opt/data/profiles/jebat/vault-app/data/token.txt"),
    ):
        try:
            read = path.read_text().strip()
        except OSError:
            continue
        if read:
            return read
    return ""


def _call(method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    token = _token()
    if not token:
        return 0, {"error": {"code": "no_token", "message": "JEBAT_VAULT_TOKEN / ~/.jebat/vault-token required"}}
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        DEFAULT_URL.rstrip("/") + path,
        data=data,
        method=method,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) JEBAT-CLI",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read().decode() or "{}"
            return r.status, json.loads(body)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode() or "{}")
        except Exception:  # noqa: BLE001
            return exc.code, {"detail": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": {"code": "unreachable", "message": str(exc)}}


def run_vault_command(args: list[str]) -> int:
    sub = args[0] if args else ""
    rest = args[1:]
    if sub == "new":
        if not rest:
            print("  Usage: jebat vault new <name>")
            return 2
        status, data = _call("POST", "/api/tenants", {"name": rest[0]})
        if status != 200:
            print(f"  ✗ couldn't create vault: {data}")
            return 1
        url = DEFAULT_URL.rstrip("/")
        print(f"  ✓ vault created: {data['name']}")
        print(f"    url:   {url}/")
        print(f"    token: {data['token']}")
        print("    hand both to the user — the token is shown once; sign-in is a one-field form.")
        return 0
    if sub == "list" or sub == "ls":
        status, data = _call("GET", "/api/tenants")
        if status != 200:
            print(f"  ✗ {data}")
            return 1
        rows = data.get("tenants", [])
        if not rows:
            print("  no user vaults (only the default vault)")
        for row in rows:
            print(f"  {row['name']}  scopes={','.join(row.get('scopes', []))}")
        return 0
    if sub == "del" or sub == "delete" or sub == "rm":
        if not rest:
            print("  Usage: jebat vault del <name>")
            return 2
        status, data = _call("DELETE", f"/api/tenants/{rest[0]}")
        print(f"  {'✓' if status == 200 else '✗'} {data}")
        return 0 if status == 200 else 1
    if sub == "url":
        print(DEFAULT_URL.rstrip("/") + "/")
        return 0
    print("  Usage: jebat vault {new <name> | list | del <name> | url}")
    return 0
