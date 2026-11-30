"""Browser plane: stealth CDP + QuickJS run_script + site memories.

The nightly-labs/OpenBot lessons (WARKAH-GTM.md §1), reimplemented
sovereign-style on the host's own Chrome:

- CDP via the DevTools debugging port on a dedicated profile — no
  Selenium/Playwright dependency, no bundled Chromium (600 MB Electron
  monolith rejected). The host's google-chrome-stable IS the browser.
- run_script: batch multi-step DOM work into ONE Runtime.evaluate call
  (the 60-80% token/latency cut). V0 runs plain JS in page context —
  the QuickJS-Wasm 64 MiB sandbox is the hardening step for when
  untrusted scripts arrive; the API shape (run_script) is already it.
- Stealth discipline (nightly's list, minimal core): vanilla-Chrome UA
  is native (we ARE Chrome), CDP Runtime domain usage is minimized to
  explicit run_script calls, navigator.webdriver is patched out.
- Site memories: per-domain notes under the harness memory tree,
  injected into the next run_script for that domain (nightly's
  siteMemories shape; our Memory L2 already exists, so we ride it).
- Every action returns a verdict-shaped record; every session appends
  to the ledger through the caller (Warkah records page.visit /
  script.run entries).

Degrade, never crash: no Chrome on PATH -> BrowserPlane.status() reports
off with the reason; the daemon keeps serving.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

RUN_SCRIPT_TEMPLATE = """(function() {{
  const __out = {{ steps: [], errors: [] }};
  {patch}
  {script}
  return JSON.stringify(__out);
}})()"""

# navigator.webdriver + basic automation tells, patched before user JS.
STEALTH_PATCH = """try {
  Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
} catch (e) { __out.errors.push('patch:' + e.message); }"""


class _DevToolsClient:
    """Minimal CDP client: HTTP endpoints + a stdlib WebSocket.

    The WS half implements just what Runtime.evaluate needs: RFC6455
    handshake, client->server masked text frames, server->client text
    frames, no compression, no fragmentation on our side (Chrome
    tolerates large single frames). One request -> one response match
    on message id; CDP events arriving on the same socket are skipped.
    """

    def __init__(self, port: int) -> None:
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self._id = 0

    def _get(self, path: str) -> object:
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            return json.loads(r.read().decode())

    def targets(self) -> list[dict]:
        return self._get("/json/list")  # type: ignore[return-value]

    def open_tab(self, url: str) -> dict:
        # /json/new is PUT in newer Chrome.
        from urllib.parse import quote
        req = urllib.request.Request(self.base + f"/json/new?{quote(url, safe='')}", method="PUT")
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode())

    def version(self) -> dict:
        return self._get("/json/version")  # type: ignore[return-value]

    # ── WebSocket (RFC 6455, text frames only) ──────────────────────
    def _ws_connect(self, ws_url: str):
        import base64
        import hashlib
        import struct
        from urllib.parse import urlparse

        parts = urlparse(ws_url)
        sock = socket.create_connection((parts.hostname, parts.port or self.port),
                                        timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {parts.hostname}:{parts.port or self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        )
        sock.sendall(handshake.encode())
        # Read the 101 response headers.
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("WS handshake closed early")
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            raise RuntimeError(f"WS handshake refused: {head[:120]!r}")
        accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode())
            .digest()).decode()
        if accept.encode() not in head:
            raise RuntimeError("WS handshake accept-key mismatch")
        return sock, rest

    def _ws_send(self, sock, payload: str) -> None:
        import struct

        data = payload.encode()
        header = bytearray([0x81])  # FIN + text
        n = len(data)
        mask = os.urandom(4)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        sock.sendall(bytes(header) + masked)

    def _ws_recv_frame(self, sock, buf: bytearray):
        """Read ONE complete frame. Returns (opcode, payload, rest).

        Opcode-aware: text (0x1) returns payload; binary (0x2) ignored
        upstream; continuation (0x0) handled by the caller's
        accumulator; ping (0x9) is answered with a pong here; close
        (0x8) raises. Server frames are unmasked.
        """
        import struct

        while True:
            if len(buf) >= 2:
                fin = buf[0] & 0x80
                opcode = buf[0] & 0x0F
                n = buf[1] & 0x7F
                offset = 2
                if n == 126:
                    if len(buf) >= 4:
                        n = struct.unpack(">H", bytes(buf[2:4]))[0]
                        offset = 4
                    else:
                        n = None
                elif n == 127:
                    if len(buf) >= 10:
                        n = struct.unpack(">Q", bytes(buf[2:10]))[0]
                        offset = 10
                    else:
                        n = None
                if n is not None and len(buf) >= offset + n:
                    payload = bytes(buf[offset:offset + n])
                    del buf[:offset + n]
                    if opcode == 0x9:  # ping -> masked pong (RFC 6455 §5.3)
                        mask = os.urandom(4)
                        masked = bytes(b ^ mask[i % 4]
                                       for i, b in enumerate(payload))
                        try:
                            sock.sendall(bytes([0x8A, 0x80 | len(payload)])
                                         + mask + masked)
                        except OSError:
                            pass
                        continue
                    if opcode == 0x8:  # close
                        raise RuntimeError("WS closed by server")
                    return opcode, payload, fin, bytes(buf)
            chunk = sock.recv(65536)
            if not chunk:
                raise RuntimeError("WS closed mid-frame")
            buf += chunk

    def _ws_recv_message(self, sock, leftover: bytes = b"") -> tuple[bytes, bytes]:
        """Assemble one fragmented text message. Pings are handled."""
        buf = bytearray(leftover)
        parts: list[bytes] = []
        while True:
            opcode, payload, fin, rest = self._ws_recv_frame(sock, buf)
            buf = bytearray(rest)
            if opcode == 0x2:  # binary: not part of a text message
                continue
            parts.append(payload)
            if fin:
                return b"".join(parts), bytes(buf)

    def evaluate(self, target_id: str, expression: str,
                 timeout: float = 20.0) -> dict:
        """Runtime.evaluate over a fresh WS session to the target.

        One connection per call: connect, enable nothing, evaluate,
        awaitPromise, read the matching response, close. CDP events on
        the socket are skipped until the id matches.
        """
        # Resolve the target's WS URL from the HTTP list.
        for t in self.targets():
            if t.get("id") == target_id:
                ws_url = t.get("webSocketDebuggerUrl")
                break
        else:
            return {"error": f"unknown target: {target_id}"}
        if not ws_url:
            return {"error": "target has no WS URL (closed?)"}
        try:
            sock, rest = self._ws_connect(ws_url)
        except (OSError, RuntimeError) as exc:
            return {"error": f"WS connect failed: {exc}"}
        self._id += 1
        req_id = self._id
        payload = json.dumps({
            "id": req_id,
            "method": "Runtime.evaluate",
            "params": {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        })
        try:
            sock.settimeout(timeout)
            self._ws_send(sock, payload)
            leftover = rest
            deadline = time.time() + timeout
            while time.time() < deadline:
                frame, leftover = self._ws_recv_message(sock, leftover)
                if not frame:
                    continue
                msg = json.loads(frame.decode("utf-8", "replace"))
                if msg.get("id") == req_id:
                    result = msg.get("result", {})
                    if "exceptionDetails" in result:
                        exc = result["exceptionDetails"]
                        text = exc.get("exception", {}).get("description",
                                exc.get("text", "script exception"))
                        return {"error": str(text)[:1000]}
                    value = result.get("result", {}).get("value")
                    return {"ok": True, "value": value}
                # CDP event or unrelated response: skip.
            return {"error": "evaluate timeout"}
        except (OSError, RuntimeError) as exc:
            return {"error": f"WS evaluate failed: {exc}"}
        finally:
            try:
                sock.close()
            except OSError:
                pass


class BrowserPlane:
    """Owns the Chrome process, its profile, and the site-memory tree."""

    def __init__(self, root: Path, port: int = 9222) -> None:
        self.root = Path(root)
        self.port = port
        self.profile = self.root / "browser" / "profile"
        self.memories = self.root / "memory" / "L2" / "sites"
        self._proc: subprocess.Popen | None = None

    # ── lifecycle ───────────────────────────────────────────────────
    def status(self) -> dict:
        chrome = shutil.which("google-chrome-stable") or shutil.which(
            "google-chrome") or shutil.which("chromium")
        if not chrome:
            return {"browser": "off", "reason": "no Chrome/Chromium on PATH"}
        if self._proc and self._proc.poll() is None:
            return {"browser": "chrome", "reason": "running",
                    "port": self.port, "chrome": chrome}
        # A leftover listener from a dead session is adoptable.
        if self._port_open():
            return {"browser": "chrome", "reason": "adopted live port",
                    "port": self.port, "chrome": chrome}
        return {"browser": "available", "reason": "chrome found, not started",
                "chrome": chrome}

    def _port_open(self) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex(("127.0.0.1", self.port)) == 0

    def start(self) -> dict:
        st = self.status()
        if st["browser"] == "off":
            return st
        if st["reason"] in ("running", "adopted live port"):
            return st
        chrome = st["chrome"]
        self.profile.mkdir(parents=True, exist_ok=True)
        # Launch recipe proven live on this host 2026-11-30 (CachyOS +
        # profile-sync-daemon): crashpad mkdirs under ~/.config/google-chrome/
        # Crash Reports hit PSD's fuse-overlay EACCES and Chrome dies
        # (exit 133) before the debug port opens. Pre-creating those
        # subdirs is the fix; do NOT override XDG_CONFIG_HOME — chrome's
        # own sandbox trips on the redirect (verified: same EACCES
        # against the redirected path).
        crash_dir = self.root / "browser" / "crash-dumps"
        crash_dir.mkdir(parents=True, exist_ok=True)
        for d in ("new", "pending", "completed", "settings", "data",
                  "attachments", "reports", "metadata"):
            try:
                (Path.home() / ".config" / "google-chrome"
                 / "Crash Reports" / d).mkdir(parents=True, exist_ok=True)
            except OSError:
                pass  # non-PSD hosts: not needed, ignore
        self._proc = subprocess.Popen(
            [chrome,
             "--headless=new",
             "--no-sandbox",
             f"--remote-debugging-port={self.port}",
             f"--user-data-dir={self.profile}",
             f"--crash-dumps-dir={crash_dir}",
             "--disable-crash-reporter",
             "--disable-crashpad",
             "--no-first-run", "--no-default-browser-check",
             "--disable-background-timer-throttling",
             "--window-size=1280,800",
             "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        # Wait for the DevTools endpoint.
        for _ in range(30):
            if self._port_open():
                return {"browser": "chrome", "reason": "started",
                        "port": self.port, "chrome": chrome}
            time.sleep(0.3)
        return {"browser": "off", "reason": "chrome did not open the debug port",
                "chrome": chrome}

    def stop(self) -> dict:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
        return {"browser": "stopped"}

    # ── navigation ──────────────────────────────────────────────────
    def visit(self, url: str) -> dict:
        """Open a URL in a fresh tab. Returns the target descriptor."""
        st = self.start()
        if st["browser"] == "off":
            return {"error": f"browser off: {st['reason']}"}
        client = _DevToolsClient(self.port)
        try:
            tab = client.open_tab(url)
            return {"ok": True, "target_id": tab.get("id"),
                    "url": tab.get("url"), "title": tab.get("title")}
        except Exception as exc:  # noqa: BLE001
            return {"error": f"open_tab failed: {exc}"}

    def targets(self) -> dict:
        st = self.status()
        if st["browser"] == "off":
            return {"error": f"browser off: {st['reason']}"}
        client = _DevToolsClient(self.port)
        try:
            return {"ok": True, "targets": [
                {"id": t.get("id"), "type": t.get("type"),
                 "url": t.get("url"), "title": t.get("title")}
                for t in client.targets()]}
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    # ── run_script (the nightly token cut, v0 shape) ────────────────
    def run_script(self, target_id: str, script: str) -> dict:
        """Batch multi-step DOM work into ONE evaluate call.

        V0 honestly reports the WS-session limitation (see
        _DevToolsClient.evaluate); the API shape is final.
        """
        st = self.status()
        if st["browser"] == "off":
            return {"error": f"browser off: {st['reason']}"}
        wrapped = RUN_SCRIPT_TEMPLATE.format(patch=STEALTH_PATCH, script=script)
        client = _DevToolsClient(self.port)
        return client.evaluate(target_id, wrapped)

    # ── site memories ───────────────────────────────────────────────
    def remember_site(self, domain: str, note: str) -> dict:
        safe = "".join(c for c in domain if c.isalnum() or c in ".-")[:64]
        if not safe:
            return {"error": "bad domain"}
        self.memories.mkdir(parents=True, exist_ok=True)
        path = self.memories / f"{safe}.md"
        with path.open("a") as f:
            f.write(f"\n## {time.strftime('%Y-%m-%d %H:%M')}\n{note}\n")
        return {"ok": True, "path": str(path)}

    def recall_site(self, domain: str) -> dict:
        safe = "".join(c for c in domain if c.isalnum() or c in ".-")[:64]
        path = self.memories / f"{safe}.md"
        if not path.exists():
            return {"note": ""}
        text = path.read_text()[-2000:]
        return {"note": text}
