"""HTTPS MITM recording proxy: CONNECT interception, CA issuance, allowlist.

Run: python -m pytest tests/test_mitm.py -q
"""

import http.server
import socket
import ssl
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.features.pentest import mitm  # noqa: E402
from jebat.features.pentest.traffic_record import read_log  # noqa: E402

pytestmark = pytest.mark.unit


class _Origin(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"path={self.path}".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _serve(tls_ctx=None):
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Origin)
    if tls_ctx is not None:
        httpd.socket = tls_ctx.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def _read_all(sock):
    data = b""
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            return data
        data += chunk


def test_connect_is_mitmed_and_recorded(tmp_path):
    ca_cert, _ = mitm.ca_material(tmp_path / "ca")
    cert, key = mitm.issue_cert("127.0.0.1", tmp_path / "ca")
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(cert, key)
    origin, oport = _serve(server_ctx)
    client_ctx = ssl.create_default_context(cafile=str(ca_cert))
    proxy = mitm.MitmProxy(tmp_path / "traffic.jsonl", ca_directory=tmp_path / "ca",
                           upstream_context=client_ctx)
    port = proxy.start()
    try:
        raw = socket.create_connection(("127.0.0.1", port), timeout=10)
        raw.sendall(f"CONNECT 127.0.0.1:{oport} HTTP/1.1\r\nHost: 127.0.0.1:{oport}\r\n\r\n".encode())
        assert b"200" in raw.recv(4096)
        tls = client_ctx.wrap_socket(raw, server_hostname="127.0.0.1")
        tls.sendall(f"GET /secure?q=1 HTTP/1.1\r\nHost: 127.0.0.1:{oport}\r\nConnection: close\r\n\r\n".encode())
        data = _read_all(tls)
        tls.close()
    finally:
        proxy.stop()
        origin.shutdown()
        origin.server_close()
    assert b"path=/secure?q=1" in data
    entries = read_log(tmp_path / "traffic.jsonl")
    assert len(entries) == 1
    entry = entries[0]
    assert entry["url"] == f"https://127.0.0.1:{oport}/secure?q=1"
    assert entry["status"] == 200 and "path=/secure?q=1" in entry["response_body"]


def test_connect_allowlist_refuses_other_hosts(tmp_path):
    proxy = mitm.MitmProxy(tmp_path / "t.jsonl", ca_directory=tmp_path / "ca",
                           allow_hosts=["example.com"])
    port = proxy.start()
    try:
        raw = socket.create_connection(("127.0.0.1", port), timeout=10)
        raw.sendall(b"CONNECT blocked.test:443 HTTP/1.1\r\nHost: blocked.test:443\r\n\r\n")
        response = raw.recv(4096)
        raw.close()
    finally:
        proxy.stop()
    assert b"403" in response
    assert read_log(tmp_path / "t.jsonl") == []


def test_plain_http_is_recorded(tmp_path):
    origin, oport = _serve()
    proxy = mitm.MitmProxy(tmp_path / "t.jsonl", ca_directory=tmp_path / "ca")
    port = proxy.start()
    try:
        raw = socket.create_connection(("127.0.0.1", port), timeout=10)
        raw.sendall(f"GET http://127.0.0.1:{oport}/plain HTTP/1.1\r\nHost: 127.0.0.1:{oport}\r\n"
                    f"Connection: close\r\n\r\n".encode())
        data = _read_all(raw)
        raw.close()
    finally:
        proxy.stop()
        origin.shutdown()
        origin.server_close()
    assert b"path=/plain" in data
    entries = read_log(tmp_path / "t.jsonl")
    assert entries[0]["url"] == f"http://127.0.0.1:{oport}/plain"
    assert entries[0]["status"] == 200


def test_ca_is_created_once_and_key_is_private(tmp_path):
    ca_cert, ca_key = mitm.ca_material(tmp_path / "ca")
    assert ca_cert.exists() and ca_key.exists()
    assert (ca_key.stat().st_mode & 0o777) == 0o600
    again_cert, again_key = mitm.ca_material(tmp_path / "ca")
    assert again_cert.read_bytes() == ca_cert.read_bytes()      # reused, not rotated
    cert, key = mitm.issue_cert("api.example.com", tmp_path / "ca")
    assert cert.exists() and key.exists()
    assert (key.stat().st_mode & 0o777) == 0o600


def test_shared_proxy_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("JEBAT_DATA_DIR", str(tmp_path))
    try:
        info = mitm.start_shared(tmp_path / "t.jsonl")
        assert info["port"] > 0 and Path(info["ca_cert"]).exists()
        assert mitm.shared_status()["running"] is True
    finally:
        assert mitm.stop_shared() is True
    assert mitm.shared_status() == {"running": False}
    assert mitm.stop_shared() is False
