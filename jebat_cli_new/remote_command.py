"""Remote control for the WebUI: `jebat pair` and `jebat service`.

`pair` mints a single-use pairing URL for a WebUI reachable over the tailnet
(Tailscale Serve) or on localhost. It never puts the permanent API key in a
URL; the short-lived code is exchanged once by the browser.

`service` manages the WebUI as a systemd *user* unit so it survives a browser
tab close and restarts on failure. Everything is argv-list subprocess calls —
no shell strings, so paths are never word-split.

Kept out of jebat.py so the CLI entrypoint stays fast: nothing heavy is
imported at module import time.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_PORT = 8787
DEFAULT_SERVE_PORT = 443
DEFAULT_TTL = 300
SERVICE_NAME = "jebat-webui.service"


# ── shared paths ───────────────────────────────────────────────────────────

def _home() -> Path:
    return Path.home()


def _env_file() -> Path:
    return _home() / ".jebat" / "webui.env"


def _unit_path() -> Path:
    return _home() / ".config" / "systemd" / "user" / SERVICE_NAME


def _read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip('"')
    except OSError:
        pass
    return out


def _write_env(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"{k}={v}\n" for k, v in values.items())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def ensure_api_key() -> str:
    """Return the API key, creating and persisting one when absent.

    The key lives in ~/.jebat/webui.env (mode 600). An explicit JEBAT_API_KEY
    in the environment always wins and is not written anywhere.
    """
    env_key = os.getenv("JEBAT_API_KEY", "").strip()
    if env_key:
        return env_key
    existing = _read_env(_env_file()).get("JEBAT_API_KEY", "").strip()
    if existing:
        return existing
    key = secrets.token_urlsafe(32)
    _write_env(_env_file(), {"JEBAT_API_KEY": key})
    return key


def _which(name: str) -> str | None:
    return shutil.which(name)


def _run(cmd: list[str], *, timeout: int = 30, env: dict[str, str] | None = None
         ) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          env=env, check=False)


# ── systemd user unit ──────────────────────────────────────────────────────

def _unit_text(port: int) -> str:
    return (
        "[Unit]\n"
        "Description=JEBAT WebUI\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"EnvironmentFile={_env_file()}\n"
        f"ExecStart={sys.executable} -m jebat.services.webui.launch --host 127.0.0.1 --port {int(port)}\n"
        "Restart=on-failure\n"
        "RestartSec=3\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _systemctl(*args: str) -> subprocess.CompletedProcess:
    return _run(["systemctl", "--user", *args], timeout=30)


# ── service command ────────────────────────────────────────────────────────

def service_command(args: list[str]) -> int:
    if not args or args[0] in ("-h", "--help", "help"):
        print(
            "  jebat service <install|start|stop|restart|status|logs|uninstall>\n\n"
            "    install [--port N] [--start]   Write the systemd user unit (default port 8787)\n"
            "    start / stop / restart         Control jebat-webui.service\n"
            "    status                         systemctl --user status\n"
            "    logs [--lines N]               journalctl --user -u jebat-webui.service\n"
            "    uninstall                      stop, disable and remove the unit file\n"
        )
        return 0

    verb = args[0]
    rest = args[1:]
    as_json = "--json" in rest
    rest = [t for t in rest if t != "--json"]

    if verb == "install":
        port = DEFAULT_PORT
        start = False
        i = 0
        while i < len(rest):
            token = rest[i]
            if token == "--port" and i + 1 < len(rest):
                try:
                    port = int(rest[i + 1])
                except ValueError:
                    print(f"  --port needs a number, got {rest[i + 1]!r}", file=sys.stderr)
                    return 2
                i += 2
            elif token.startswith("--port="):
                try:
                    port = int(token.split("=", 1)[1])
                except ValueError:
                    print(f"  --port needs a number, got {token!r}", file=sys.stderr)
                    return 2
                i += 1
            elif token == "--start":
                start = True
                i += 1
            else:
                print(f"  unknown option: {token}", file=sys.stderr)
                return 2
        ensure_api_key()
        unit = _unit_path()
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text(_unit_text(port), encoding="utf-8")
        _systemctl("daemon-reload")
        _systemctl("enable", SERVICE_NAME)
        if start:
            _systemctl("start", SERVICE_NAME)
        linger_ok = _which("loginctl") and _run(
            ["loginctl", "show-user", os.getenv("USER", "")], timeout=10).stdout.find("Linger=yes") != -1
        if as_json:
            from jebat_cli_new import cli_json

            payload = {"ok": True, "unit": str(unit), "port": port, "started": bool(start),
                       "linger": bool(linger_ok)}
            if not linger_ok:
                payload["fix"] = "loginctl enable-linger $USER"
            return cli_json.emit(payload, as_json=True)
        print(f"  unit: {unit}")
        print(f"  port: 127.0.0.1:{port}")
        if start:
            print(f"  started: systemctl --user status {SERVICE_NAME}")
        if not linger_ok:
            print("  note: run `loginctl enable-linger $USER` so the service survives logout")
        return 0

    if verb in ("start", "stop", "restart"):
        result = _systemctl(verb, SERVICE_NAME)
        if as_json:
            from jebat_cli_new import cli_json

            if result.returncode == 0:
                return cli_json.emit({"ok": True, "verb": verb, "unit": SERVICE_NAME}, as_json=True)
            payload = cli_json.error("systemctl_failed", (result.stderr or result.stdout or f"{verb} failed").strip(),
                                     fix=f"systemctl --user status {SERVICE_NAME}")
            return cli_json.emit(payload, as_json=True)
        print((result.stdout or result.stderr or "").strip() or f"  {verb}: ok")
        return result.returncode

    if verb == "status":
        result = _systemctl("status", SERVICE_NAME, "--no-pager")
        if as_json:
            from jebat_cli_new import cli_json

            if result.returncode == 0:
                return cli_json.emit({"ok": True, "unit": SERVICE_NAME, "status": "active"}, as_json=True)
            payload = cli_json.error("service_inactive", (result.stderr or result.stdout or "not running").strip()[:200],
                                     fix="jebat service install --start")
            return cli_json.emit(payload, as_json=True)
        print((result.stdout or result.stderr or "").strip())
        return result.returncode

    if verb == "logs":
        lines = 50
        if "--lines" in rest:
            try:
                lines = int(rest[rest.index("--lines") + 1])
            except (ValueError, IndexError):
                print("  --lines needs a number", file=sys.stderr)
                return 2
        if not _which("journalctl"):
            print("  journalctl not found", file=sys.stderr)
            return 1
        result = _run(["journalctl", "--user", "-u", SERVICE_NAME, "-n", str(lines),
                       "--no-pager"], timeout=20)
        print((result.stdout or result.stderr or "").strip())
        return result.returncode

    if verb == "uninstall":
        _systemctl("stop", SERVICE_NAME)
        _systemctl("disable", SERVICE_NAME)
        try:
            _unit_path().unlink()
        except OSError:
            pass
        _systemctl("daemon-reload")
        print("  unit removed; ~/.jebat/webui.env kept (delete it to rotate the key)")
        return 0

    print(f"  unknown service subcommand: {verb}", file=sys.stderr)
    return 2


# ── pair command ───────────────────────────────────────────────────────────

def _health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def _loginctl_linger_enabled() -> bool:
    if not _which("loginctl"):
        return False
    user = os.getenv("USER", "")
    try:
        out = _run(["loginctl", "show-user", user], timeout=10).stdout or ""
    except Exception:
        return False
    return "Linger=yes" in out


def _tailscale_self_dns() -> tuple[str | None, str]:
    """Return (magicdns host, error text) from `tailscale status --json`."""
    if not _which("tailscale"):
        return None, (
            "tailscale not found on PATH. Install Tailscale, run `sudo tailscale up`, "
            "then rerun `jebat pair --tailscale`."
        )
    proc = _run(["tailscale", "status", "--json"], timeout=20)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return None, (
            "tailscale is not connected. Run `sudo tailscale up --ssh`, then rerun. "
            f"({detail})"
        )
    try:
        data = json.loads(proc.stdout or "{}")
        dns = str(((data.get("Self") or {}).get("DNSName")) or "").rstrip(".")
    except ValueError:
        return None, "could not parse `tailscale status --json`"
    if not dns:
        return None, (
            "this device has no MagicDNS name yet — enable MagicDNS in the tailnet "
            "admin console, then rerun `jebat pair --tailscale`."
        )
    return dns, ""


def _ensure_webui_running(port: int) -> tuple[bool, str]:
    """Start the WebUI via systemd when a unit exists, else spawn in background."""
    if _health(port):
        return True, "already running"
    if _which("systemctl") and _unit_path().exists():
        _systemctl("start", SERVICE_NAME)
    else:
        env = os.environ.copy()
        env.setdefault("JEBAT_API_KEY", ensure_api_key())
        try:
            subprocess.Popen(
                [sys.executable, "-m", "jebat_cli_new.jebat", "webui", str(port)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env=env, start_new_session=True,
            )
        except OSError as exc:
            return False, f"could not spawn WebUI: {exc}"
    deadline = time.time() + 15
    while time.time() < deadline:
        if _health(port):
            return True, "started"
        time.sleep(0.25)
    return False, f"WebUI did not answer on http://127.0.0.1:{port}/health within 15s"


def _tailscale_serve(port: int, serve_port: int) -> tuple[bool, str]:
    proc = _run(
        ["tailscale", "serve", "--bg", f"--https={serve_port}", f"localhost:{port}"],
        timeout=30,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or "tailscale serve failed").strip()
    return True, ""


def pair_command(args: list[str]) -> int:
    if args and args[0] in ("-h", "--help", "help"):
        print(
            "  jebat pair [options]\n\n"
            "    --port N                  WebUI port to pair (default 8787)\n"
            "    --tailscale               Publish over Tailscale Serve (default on)\n"
            "    --no-tailscale            Local URL only\n"
            "    --tailscale-serve-port N  HTTPS port for tailscale serve (default 443)\n"
            "    --ttl N                   Pairing code lifetime in seconds (default 300)\n"
            "    --no-start                Do not start the WebUI\n"
            "    --show-key                Also print the API key (off by default)\n"
            "    --json                    Machine-readable output\n"
        )
        return 0

    as_json = "--json" in args

    def _fail(code: str, message: str, fix: str | None = None) -> int:
        if as_json:
            from jebat_cli_new import cli_json

            return cli_json.emit(cli_json.error(code, message, fix), as_json=True)
        print(f"  {message}", file=sys.stderr)
        return 2 if code.endswith("invalid") else 1

    port = DEFAULT_PORT
    serve_port = DEFAULT_SERVE_PORT
    ttl = DEFAULT_TTL
    use_tailscale = True
    start = True
    show_key = False
    as_json = False
    i = 0
    while i < len(args):
        token = args[i]
        value = args[i + 1] if i + 1 < len(args) else None
        if token == "--port" and value is not None:
            port = int(value); i += 2
        elif token == "--tailscale-serve-port" and value is not None:
            serve_port = int(value); i += 2
        elif token == "--ttl" and value is not None:
            ttl = int(value); i += 2
        elif token == "--no-tailscale":
            use_tailscale = False; i += 1
        elif token == "--tailscale":
            use_tailscale = True; i += 1
        elif token == "--no-start":
            start = False; i += 1
        elif token == "--show-key":
            show_key = True; i += 1
        elif token == "--json":
            as_json = True; i += 1
        else:
            return _fail("unknown_option", f"unknown option: {token}", fix="jebat pair --help")

    key = ensure_api_key()
    if start:
        ok, note = _ensure_webui_running(port)
        if not ok:
            return _fail("webui_unreachable", note, fix=f"jebat webui {port}")

    host = ""
    if use_tailscale:
        host, error = _tailscale_self_dns()
        if not host:
            return _fail("tailscale_unavailable", error, fix="sudo tailscale up --ssh")
        ok, error = _tailscale_serve(port, serve_port)
        if not ok:
            return _fail("tailscale_serve_failed", f"tailscale serve failed: {error}",
                         fix=f"tailscale serve --bg --https={serve_port} localhost:{port}")

    from jebat.services.webui.pairing import create_pairing_code

    created = create_pairing_code(label="cli", ttl=ttl)
    code = created["code"]
    if use_tailscale:
        suffix = "" if serve_port == 443 else f":{serve_port}"
        url = f"https://{host}{suffix}/webui/?pair={code}"
    else:
        url = f"http://127.0.0.1:{port}/webui/?pair={code}"

    payload = {
        "url": url,
        "code": code,
        "expires_at": created["expires_at"],
        "ttl": created["ttl"],
        "port": port,
        "api_key_set": True,
    }
    if show_key:
        payload["api_key"] = key
    if as_json:
        print(json.dumps(payload))
        return 0

    expires = time.strftime("%H:%M:%S", time.localtime(created["expires_at"]))
    print(f"  Open:  {url}")
    print(f"  Code:  {code}  (single use; expires at {expires})")
    if show_key:
        print(f"  Key:   {key}")
    print("  Pairing codes are single-use; the API key is never put in the URL.")
    _print_qr(url)
    return 0


def _print_qr(text: str) -> None:
    """Best-effort ASCII QR when the optional `qrcode` package is installed."""
    try:
        import qrcode  # type: ignore
    except Exception:
        return
    try:
        qr = qrcode.QRCode(border=1)
        qr.add_data(text)
        qr.make()
        qr.print_ascii(invert=True)
    except Exception:
        pass
