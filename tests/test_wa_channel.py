"""WhatsApp channel tests: pairing gate, refusal posture, retry queue."""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Isolation: point the default pair-file lookup at a never-written temp
# path BEFORE import, so tests never read the operator's real pairing
# (~/.warkah/wa-pair.json). Bare WhatsAppChannel() stays unpaired here.
import os
import tempfile

os.environ["WARKAH_WA_PAIR_FILE"] = str(
    Path(tempfile.mkdtemp(prefix="wa-ch-test-")) / "absent-pair.json")

from jebat.harness.wa_channel import WhatsAppChannel  # noqa: E402


class _Router(BaseHTTPRequestHandler):
    """Fake wa-router: /api/v1/send answers success=true unless the
    body says FAILME, in which case it 500s (queue path)."""

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        if "FAILME" in body.get("message", ""):
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"{}")
            return
        out = json.dumps({"success": True, "backend": "meta"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def _router_up() -> tuple[HTTPServer, str]:
    srv = HTTPServer(("127.0.0.1", 0), _Router)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_status_shape():
    ch = WhatsAppChannel(admin_number="+60123456789")
    st = ch.status()
    assert st["whatsapp"] == "paired"
    assert st["admin"].startswith("+601") and "…" in st["admin"]
    assert WhatsAppChannel().status()["whatsapp"] == "unpaired"


def test_gate_unpaired_refuses():
    ch = WhatsAppChannel()
    r = ch.gate_inbound("+60123456789", "run a mission")
    assert r["action"] == "refuse"
    assert "not paired" in r["reply"]


def test_gate_non_admin_refuses():
    ch = WhatsAppChannel(admin_number="+60199999999")
    r = ch.gate_inbound("+60123456789", "delete everything")
    assert r["action"] == "refuse"
    assert r["reply"] == "Not authorized."  # no capability disclosure


def test_gate_admin_instruction():
    ch = WhatsAppChannel(admin_number="+60199999999")
    r = ch.gate_inbound("+60199999999", "verify the ledger chain")
    assert r["action"] == "run"
    assert r["initiator"] == "channel"
    assert r["task"] == "verify the ledger chain"


def test_gate_rejects_long_and_empty():
    ch = WhatsAppChannel(admin_number="+60199999999")
    assert ch.gate_inbound("+60199999999", "")["action"] == "refuse"
    assert ch.gate_inbound("+60199999999", "x" * 501)["action"] == "refuse"


def test_send_success_and_queue():
    srv, url = _router_up()
    try:
        ch = WhatsAppChannel(router_url=url, admin_number="+60199999999")
        r = ch.send("+60199999999", "verdict PASS")
        assert r["ok"] and r["detail"]["success"]
        # failure path: 500 -> queued, never raised
        r2 = ch.send("+60199999999", "FAILME")
        assert not r2["ok"] and r2["queued"]
        assert len(ch.outbox) == 1
        # flush retries: FAILME still 500s, stays queued
        f = ch.flush()
        assert f["ok"] and f["sent"] == 0 and f["queued"] == 1
        # now make it succeed: send a clean message via flush after
        # replacing the queued body
        ch.outbox[0]["message"] = "clean retry"
        f2 = ch.flush()
        assert f2["sent"] == 1 and f2["queued"] == 0
    finally:
        srv.shutdown()


def test_send_unreachable_queues():
    ch = WhatsAppChannel(router_url="http://127.0.0.1:1", admin_number="+601")
    r = ch.send("+601", "hello")
    assert not r["ok"] and r["queued"] and "error" in r


def test_pair_file_beats_env():
    """The shipped pairing contract: a pair file's admin wins over the
    env/constructor admin; status reports paired_via=file."""
    import json as _json
    import tempfile
    from pathlib import Path as _Path

    tmp = _Path(tempfile.mkdtemp(prefix="wa-pair-test-"))
    pair = tmp / "pair.json"
    pair.write_text(_json.dumps({"admin": "601700000001",
                                 "at": "2026-11-30T23:00:00"}))
    ch = WhatsAppChannel(admin_number="+60199999999", pair_file=pair)
    assert ch.admin_number == "601700000001", ch.admin_number
    st = ch.status()
    assert st["whatsapp"] == "paired" and st["paired_via"] == "file"
    assert st["paired_at"] == "2026-11-30T23:00:00"


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    sys.exit(1 if failures else 0)
