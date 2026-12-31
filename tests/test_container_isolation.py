"""Container isolation argv + dispatch (no daemon needed).

Run: python -m pytest tests/test_container_isolation.py -q
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.features.pentest import container, sandbox  # noqa: E402

pytestmark = pytest.mark.unit


def test_container_command_is_confined(tmp_path):
    argv = container.container_command(
        ["nmap", "-sV", "example.com"], runtime_name="podman", image_name="jebat-pentest:local",
        limits=container.ContainerLimits(workspace=str(tmp_path)))
    assert argv[:3] == ["podman", "run", "--rm"]
    assert argv[argv.index("--network") + 1] == "none"
    assert "--read-only" in argv
    assert argv.count("--cap-drop") == 1 and "ALL" in argv
    assert "no-new-privileges" in argv
    assert f"{tmp_path}:/work:rw" in argv
    assert argv[-4:] == ["jebat-pentest:local", "nmap", "-sV", "example.com"]


def test_container_command_egress_proxy_env(tmp_path):
    argv = container.container_command(
        ["curl", "https://example.com"], runtime_name="docker", network="bridge",
        egress_proxy="http://127.0.0.1:8888",
        limits=container.ContainerLimits(workspace=str(tmp_path)))
    joined = " ".join(argv)
    assert "https_proxy=http://127.0.0.1:8888" in joined
    assert "no_proxy=127.0.0.1,localhost" in joined


def test_runtime_detection_and_required(monkeypatch):
    monkeypatch.setattr(container.shutil, "which",
                        lambda name: "/usr/bin/podman" if name == "podman" else None)
    assert container.runtime() == "podman"
    monkeypatch.setattr(container.shutil, "which", lambda name: None)
    assert container.runtime() is None
    with pytest.raises(RuntimeError, match="container runtime"):
        container.container_command(["true"])


def test_isolate_command_dispatches_on_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("JEBAT_PENTEST_SANDBOX", "container")
    argv = sandbox.isolate_command(["nmap", "x"], cwd=tmp_path)
    assert argv[0] in ("podman", "docker")
    assert "nmap" in argv and argv[argv.index("--network") + 1] == "none"
    monkeypatch.setenv("JEBAT_PENTEST_SANDBOX", "off")
    monkeypatch.setattr(sandbox, "available", lambda: True)
    monkeypatch.setattr(sandbox, "BWRAP", "/usr/bin/bwrap")
    assert sandbox.isolate_command(["nmap", "x"], cwd=tmp_path)[0] == "/usr/bin/bwrap"


def test_probe_command_container_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("JEBAT_PENTEST_SANDBOX", "podman")
    argv = sandbox.probe_command(["dig", "example.com"], cwd=tmp_path)
    assert argv[0] in ("podman", "docker")
    assert argv[argv.index("--network") + 1] == "bridge"       # probes need the network


def test_run_container_against_fake_runtime(tmp_path, monkeypatch):
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\nprintf 'ARG:%s\\n' \"$@\"\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    out = asyncio.run(container.run_container(
        ["echo", "hi"], runtime_name="docker", image_name="img",
        limits=container.ContainerLimits(workspace=str(tmp_path))))
    assert out["ran"] and out["exit"] == 0
    assert "ARG:run" in out["output"] and "ARG:echo" in out["output"] and "ARG:hi" in out["output"]


def _origin_server():
    import http.server
    import threading

    class Origin(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = f"path={self.path}".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def _read_all(sock):
    data = b""
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            return data
        data += chunk


def test_egress_proxy_allows_and_blocks():
    import socket

    from jebat.features.pentest.egress_proxy import EgressProxy

    origin, oport = _origin_server()
    proxy = EgressProxy(["127.0.0.1"])
    pport = proxy.start()
    try:
        def send(url):
            sock = socket.create_connection(("127.0.0.1", pport), timeout=10)
            sock.sendall(f"GET {url} HTTP/1.1\r\nHost: h\r\n\r\n".encode())
            data = _read_all(sock)
            sock.close()
            return data

        allowed = send(f"http://127.0.0.1:{oport}/ok")
        blocked = send("http://blocked.test/x")
    finally:
        proxy.stop()
        origin.shutdown()
        origin.server_close()
    assert b"200 OK" in allowed and b"path=/ok" in allowed
    assert b"403 Forbidden" in blocked


def test_egress_proxy_connect_tunnel():
    import socket

    from jebat.features.pentest.egress_proxy import EgressProxy

    origin, oport = _origin_server()
    proxy = EgressProxy(["127.0.0.1"])
    pport = proxy.start()
    try:
        sock = socket.create_connection(("127.0.0.1", pport), timeout=10)
        sock.sendall(f"CONNECT 127.0.0.1:{oport} HTTP/1.1\r\nHost: 127.0.0.1:{oport}\r\n\r\n".encode())
        head = sock.recv(1024)
        sock.sendall(b"GET /tunnel HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        data = _read_all(sock)
        sock.close()
        blocked = socket.create_connection(("127.0.0.1", pport), timeout=10)
        blocked.sendall(b"CONNECT blocked.test:443 HTTP/1.1\r\nHost: blocked.test:443\r\n\r\n")
        denied = blocked.recv(1024)
        blocked.close()
    finally:
        proxy.stop()
        origin.shutdown()
        origin.server_close()
    assert b"200" in head and b"path=/tunnel" in data
    assert b"403" in denied


def test_container_egress_orchestration(tmp_path, monkeypatch):
    fake = tmp_path / "docker"
    fake.write_text(f"#!/bin/sh\necho \"$@\" >> {tmp_path / 'calls.log'}\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    egress = container.ContainerEgress(allow=["example.com"], runtime_name="docker",
                                       network="jebat-test-net", proxy_name="jebat-test-proxy")
    info = egress.start()
    assert info == {"network": "jebat-test-net", "proxy": "http://jebat-egress:8080",
                     "proxy_container": "jebat-test-proxy"}
    assert egress.container_kwargs() == {"network": "jebat-test-net",
                                         "egress_proxy": "http://jebat-egress:8080"}
    egress.stop()
    calls = (tmp_path / "calls.log").read_text()
    assert "network create jebat-test-net" in calls
    assert "run -d --name jebat-test-proxy" in calls
    assert "network connect jebat-test-net jebat-test-proxy --alias jebat-egress" in calls
    assert "/egress_proxy.py --port 8080 --allow example.com" in calls
    assert "rm -f jebat-test-proxy" in calls and "network rm jebat-test-net" in calls


def test_docker_network_none_really_isolates(tmp_path):
    import subprocess

    rt = container.runtime()
    if rt is None:
        pytest.skip("no container runtime")
    if subprocess.run([rt, "image", "inspect", "python:3.11-slim"],
                       capture_output=True).returncode != 0:
        pytest.skip("python:3.11-slim image not present")
    out = asyncio.run(container.run_container(
        ["python", "-c", "import socket; socket.create_connection(('1.1.1.1', 80), timeout=2)"],
        runtime_name=rt, image_name="python:3.11-slim", timeout=60,
        limits=container.ContainerLimits(workspace=str(tmp_path))))
    assert out["ran"] and out["exit"] != 0          # no network -> connect raises
    ok = asyncio.run(container.run_container(
        ["python", "-c", "print('inside-ok')"], runtime_name=rt,
        image_name="python:3.11-slim", timeout=60,
        limits=container.ContainerLimits(workspace=str(tmp_path))))
    assert ok["ran"] and ok["exit"] == 0 and "inside-ok" in ok["output"]
