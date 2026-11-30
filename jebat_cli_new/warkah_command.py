"""`jebat warkah` subcommand — the sovereign agent workstation daemon.

Thin pass-through to jebat.warkah.daemon: same verbs (serve/status/run/
stream), same flags, plus `status` and `run` as one-shot clients so the
daemon can be driven without curl. Kept separate from the shared registry
tools so the long-lived HTTP surface never blocks tool dispatch paths.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

USAGE = """usage: jebat warkah [command] [flags]

commands:
  serve     start the warkah daemon (127.0.0.1:8791 by default)
  status    GET /api/snapshot from a running daemon
  runs      GET /api/runs — run registry with verdicts
  run       POST /api/run — start a mission (--task required)
  trace     GET /api/trace?id=ID — evidence lineage for one run
  pair      start the baileys gateway, render the WhatsApp QR, wait
             for the phone scan; pairing persists across restarts
  tg-pair   mint a Telegram pairing code — then message your bot
             '/start <code>'; that chat becomes the admin (persists)
  --task TEXT        mission text for run
  --initiator KIND   person | routine | channel (default person)
  --iterations N     max execute->gate cycles (default 3)
  --confirmed        auto-confirm CONFIRM/DANGEROUS MCP tools (serve/run)
  --host/--port      bind or target address (default 127.0.0.1:8791)
  --root PATH        workspace root (serve only)
  --token TOKEN      bearer token (env WARKAH_TOKEN honored)
  --id ID            run id for trace

env: WARKAH_TOKEN, JEBAT_HARNESS_WORKSPACE
"""


def _base(host: str, port: int) -> str:
    return f"http://{host}:{port}"


def _request(method: str, url: str, token: str, payload: dict | None = None) -> tuple[int, object]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except (json.JSONDecodeError, ValueError):
            return exc.code, {"error": str(exc)}
    except urllib.error.URLError as exc:
        return 0, {"error": f"daemon unreachable: {exc.reason}"}


def _pair(token: str) -> int:
    """Run the QR pairing flow against the local baileys gateway.

    Starts the gateway (node, jebat/warkah/wa_gateway.cjs) with deps
    from ~/.warkah/wa-gateway-modules, POSTs /pair, polls /qr, renders
    the QR in the terminal, then polls /status until connected. The
    gateway writes the pairing record; the daemon picks it up on the
    next request (file-backed, restart-safe).
    """
    import os
    import subprocess
    import time
    from pathlib import Path

    modules = Path.home() / ".warkah" / "wa-gateway-modules"
    if not (modules / "node_modules" / "@whiskeysockets").exists():
        print(f"installing baileys into {modules} (one-time)…")
        modules.mkdir(parents=True, exist_ok=True)
        rc = subprocess.run(
            ["npm", "install", "--silent", "--no-audit", "--no-fund",
             "--save-exact", "@whiskeysockets/baileys@6.7.0"],
            cwd=modules).returncode
        if rc != 0:
            print("error: npm install of baileys failed; is node/npm present?")
            return 1

    gw = Path(__file__).resolve().parents[1] / "jebat" / "warkah" / "wa_gateway.cjs"
    env = {**os.environ,
           "WARKAH_WA_MODULES": str(modules),
           "WARKAH_TOKEN": token,
           "WARKAH_URL": "http://127.0.0.1:8791"}
    proc = subprocess.Popen(["node", str(gw)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)
    try:
        # /pair kicks the socket; /qr returns the live string.
        _request("POST", "http://127.0.0.1:8792/pair", token)
        qr = None
        for _ in range(30):  # QR lands within ~5-20s of socket start
            time.sleep(1)
            try:
                code, body = _request("GET", "http://127.0.0.1:8792/qr", "")
                if code == 200 and body.get("qr"):
                    qr = body["qr"]
                    break
            except Exception:
                pass
        if not qr:
            print("error: no QR from the gateway after 30s "
                  "(daemon reachable? node running?)")
            return 1
        try:
            import qrcode
            qrcode.print_ascii(qr)  # pip 'qrcode' if available
        except ImportError:
            print(f"WhatsApp pairing QR (raw string):\n{qr}\n"
                  "(pip install qrcode for a scannable terminal render)")
        print("Scan with your WhatsApp phone: Settings → Linked devices → Link a device.\n"
              "Waiting for the scan (Ctrl+C to abort)…")
        for _ in range(180):  # up to 3 minutes for the human scan
            time.sleep(1)
            code, body = _request("GET", "http://127.0.0.1:8792/status", "")
            if code == 200 and body.get("connected"):
                print(f"\nPaired ✓  admin {body.get('admin')}")
                print("Pairing persists across daemon restarts "
                      "(~/.warkah/wa-pair.json).")
                print("Gateway stays up on :8792 to relay messages; "
                      "stop it with Ctrl+C when done.")
                # Keep the gateway in the foreground: it relays inbound.
                proc.wait()
                return 0
            if proc.poll() is not None:
                print("gateway exited unexpectedly")
                return 1
        print("timeout: no scan within 3 minutes")
        return 1
    finally:
        if proc.poll() is None:
            proc.terminate()

def run_warkah_command(args: list[str]) -> int:
    if args and args[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0

    verb = args[0] if args else "serve"
    rest = args[1:]
    flags: dict[str, str] = {}
    i = 0
    while i < len(rest):
        a = rest[i]
        if a in ("--task", "--initiator", "--iterations", "--host", "--port",
                 "--root", "--token", "--id"):
            flags[a] = rest[i + 1] if i + 1 < len(rest) else ""
            i += 2
        elif a == "--confirmed":
            flags["--confirmed"] = "1"
            i += 1
        else:
            print(f"unknown flag: {a}")
            print(USAGE)
            return 2
        if (i == len(rest) - 1 and rest[i] and rest[i].startswith("--")):
            print(f"flag needs a value: {rest[i]}")
            return 2

    import os
    token = flags.get("--token") or os.environ.get("WARKAH_TOKEN", "")
    host = flags.get("--host", "127.0.0.1")
    port = int(flags.get("--port", "8791") or 8791)

    if verb == "serve":
        from jebat.warkah.daemon import serve
        serve(host=host, port=port, root=flags.get("--root"),
              token=token or None, auto_confirm="--confirmed" in flags)
        return 0

    if verb == "pair":
        return _pair(token)

    if verb == "tg-pair":
        code, body = _request("POST", f"{_base(host, port)}/api/tg/pair", token)
        if code == 200 and body.get("code"):
            print(f"Telegram pairing code: {body['code']}")
            print(f"1. Message your bot in Telegram:   /start {body['code']}")
            print("2. That chat becomes the authorized admin (persisted).")
            print("   Missions: text the bot any instruction — verdict follows.")
            print(f"Status: GET {_base(host, port)}/api/tg  (daemon restart keeps pairing)")
            return 0
        print(f"error: daemon unreachable or refused: {body}")
        return 1

    if verb in ("status", "runs", "run", "trace"):
        if verb == "run":
            task = flags.get("--task", "")
            if not task:
                print("error: --task is required for run")
                return 2
            code, body = _request("POST", f"{_base(host, port)}/api/run", token, {
                "task": task,
                "initiator": flags.get("--initiator", "person"),
                "iterations": int(flags.get("--iterations", "3") or 3),
                "confirmed": "--confirmed" in flags,
            })
        elif verb == "trace":
            run_id = flags.get("--id", "")
            if not run_id:
                print("error: --id is required for trace")
                return 2
            code, body = _request("GET", f"{_base(host, port)}/api/trace?id={run_id}", token)
        elif verb == "runs":
            code, body = _request("GET", f"{_base(host, port)}/api/runs", token)
        elif verb == "status":
            # One-screen operator summary: pairing, channels, last verdict.
            code, snap = _request("GET", f"{_base(host, port)}/api/snapshot", token)
            c2, wa = _request("GET", f"{_base(host, port)}/api/wa", token)
            c3, tg = _request("GET", f"{_base(host, port)}/api/tg", token)
            if code != 200:
                print(f"daemon unreachable: {snap}")
                return 1
            print(f"warkah v{snap.get('version')} — {snap.get('service')}")
            print(f"ledger: {snap.get('ledger', {}).get('entries')} entries, "
                  f"chain {snap.get('ledger', {}).get('chain')}")
            runs = snap.get("runs", [])
            if runs:
                last = runs[0]
                print(f"last run: {last.get('run_id')} [{last.get('status')}] "
                      f"verdict={last.get('verdict')} initiator={last.get('initiator')} "
                      f"class={last.get('mission_class', 'structured')}")
            else:
                print("runs: none yet")
            if c2 == 200:
                print(f"whatsapp: {wa.get('whatsapp')} "
                      f"({wa.get('paired_via', 'n/a')}) admin {wa.get('admin')}")
            else:
                print("whatsapp: no /api/wa answer")
            if c3 == 200:
                print(f"telegram: {tg.get('telegram')} bot={tg.get('bot')}")
            else:
                print("telegram: no /api/tg answer")
            print(f"workspace: {snap.get('workspace')}")
            return 0
        else:
            code, body = _request("GET", f"{_base(host, port)}/api/snapshot", token)
        print(json.dumps(body, indent=2))
        return 0 if code == 200 else (1 if code else 1)

    print(f"unknown command: {verb}")
    print(USAGE)
    return 2
