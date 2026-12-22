"""Recording proxy + replay, and the bubblewrap sandbox.

Run: python -m pytest tests/test_traffic_record.py tests/test_pentest_sandbox.py -q
"""

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.features.pentest import sandbox, traffic_record  # noqa: E402

pytestmark = pytest.mark.unit


async def _origin_server():
    """A tiny HTTP origin: /page returns a stable body, /flip alternates."""
    state = {"flip": 0}

    async def handle(reader, writer):
        try:
            request = (await reader.readline()).decode()
            while (await reader.readline()).strip():
                pass
            path = request.split(" ")[1]
            if path == "/flip":
                state["flip"] += 1
            body = f"path={path} flip={state['flip']}".encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode()
                         + b"\r\nConnection: close\r\n\r\n" + body)
            await writer.drain()
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


def test_proxy_records_and_redacts(tmp_path):
    async def main():
        origin, oport = await _origin_server()
        proxy = traffic_record.RecordingProxy(tmp_path / "traffic.jsonl")
        pport = await proxy.start()
        try:
            import httpx

            async with httpx.AsyncClient(proxy=f"http://127.0.0.1:{pport}", timeout=10) as c:
                r = await c.get(f"http://127.0.0.1:{oport}/page",
                                headers={"Authorization": "Bearer supersecret"})
            return r.status_code, r.text
        finally:
            await proxy.stop()
            origin.close()

    status, text = asyncio.run(main())
    assert status == 200 and "path=/page" in text
    entries = traffic_record.read_log(tmp_path / "traffic.jsonl")
    assert len(entries) == 1
    e = entries[0]
    assert e["url"].endswith("/page") and e["status"] == 200
    assert "supersecret" not in json.dumps(e)           # redacted
    assert e["request_headers"]["Authorization"] == "[REDACTED]"


def test_replay_reports_change(tmp_path):
    async def main():
        origin, oport = await _origin_server()
        proxy = traffic_record.RecordingProxy(tmp_path / "traffic.jsonl")
        pport = await proxy.start()
        try:
            import httpx

            async with httpx.AsyncClient(proxy=f"http://127.0.0.1:{pport}", timeout=10) as c:
                await c.get(f"http://127.0.0.1:{oport}/flip")
            # The same origin still serves /flip; its counter has moved on,
            # so a replay must notice the body changed.
            return await traffic_record.replay(tmp_path / "traffic.jsonl")
        finally:
            await proxy.stop()
            origin.close()

    same = asyncio.run(main())
    assert same["status_after"] == 200
    assert same["changed"] is True                      # flip counter advanced
    assert same["body_after_len"] > 0


@pytest.mark.skipif(not sandbox.available(), reason="bubblewrap not installed")
def test_sandbox_confines_and_blocks_network(tmp_path):
    import subprocess

    cmd = sandbox.sandbox_command(
        ["sh", "-c", "echo x > f && getent hosts example.com || echo no-dns"], cwd=tmp_path)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert (tmp_path / "f").exists()
    assert "no-dns" in r.stdout                          # no network by default
    cmd = sandbox.sandbox_command(["sh", "-c", "echo x"], cwd=tmp_path, allow_network=True)
    assert "--unshare-net" not in cmd
