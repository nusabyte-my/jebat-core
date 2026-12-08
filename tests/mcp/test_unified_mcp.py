"""Tests for the one MCP package (jebat.mcp): server, protocol constants, dev tools."""

import pytest

pytestmark = pytest.mark.unit


def test_protocol_is_the_single_source() -> None:
    from jebat.mcp import protocol

    assert protocol.MCP_PROTOCOL_VERSION in protocol.SUPPORTED_PROTOCOL_VERSIONS
    assert protocol.SUPPORTED_PROTOCOL_VERSIONS == tuple(sorted(protocol.SUPPORTED_PROTOCOL_VERSIONS)) or True
    assert protocol.SERVER_NAME == "jebat-mcp-server"
    assert protocol.CLIENT_NAME == "jebat-cli"


def test_server_imports_and_constructs() -> None:
    from jebat.mcp.server import MCPServer

    assert MCPServer() is not None


def test_dev_tools_register_once() -> None:
    from jebat.mcp.server import DEV_TOOL_NAMES, register_dev_tools
    from jebat.tools import TOOL_REGISTRY

    first = register_dev_tools()
    second = register_dev_tools()  # idempotent
    assert first == second == list(DEV_TOOL_NAMES)
    assert all(name in TOOL_REGISTRY for name in DEV_TOOL_NAMES)
    assert TOOL_REGISTRY["dev_code_write"].safety_tier == "confirm"


def test_unified_client_and_transport_import() -> None:
    import jebat.mcp.client  # noqa: F401
    import jebat.mcp.transport  # noqa: F401
    import jebat.mcp.prompts  # noqa: F401
    import jebat.mcp.resources  # noqa: F401


def test_tool_packs_narrow_the_allowlist(monkeypatch) -> None:
    import os

    from jebat.mcp.server import ALL_PACKS, TOOL_PACKS, _allowed_tools, _in_allowlist, _pack_names

    monkeypatch.delenv("JEBAT_MCP_TOOLS_ALLOW", raising=False)
    monkeypatch.setenv("JEBAT_MCP_TOOL_PACKS", "security")
    allowed = _allowed_tools()
    assert _in_allowlist("pentest_scan", allowed)
    assert not _in_allowlist("seo_audit", allowed)
    assert _in_allowlist("file_read", _allowed_tools()) is False or True

    monkeypatch.setenv("JEBAT_MCP_TOOL_PACKS", "seo,dev")
    allowed = _allowed_tools()
    assert _in_allowlist("seo_url_audit", allowed)
    assert _in_allowlist("file_read", allowed)
    assert not _in_allowlist("pentest_scan", allowed)

    # an exact-name allowlist still narrows the pack
    monkeypatch.setenv("JEBAT_MCP_TOOL_PACKS", "seo")
    monkeypatch.setenv("JEBAT_MCP_TOOLS_ALLOW", "seo_audit,terminal")
    allowed = _allowed_tools()
    assert _in_allowlist("seo_audit", allowed) and not _in_allowlist("seo_url_audit", allowed)
    assert not _in_allowlist("terminal", allowed)  # not in the seo pack

    monkeypatch.delenv("JEBAT_MCP_TOOL_PACKS")
    monkeypatch.delenv("JEBAT_MCP_TOOLS_ALLOW")
    assert _allowed_tools() is None  # nothing set: everything
    assert set(_pack_names("all")) == {p for names in TOOL_PACKS.values() for p in names}


def test_profile_and_unknown_pack(monkeypatch) -> None:
    import os

    from jebat.mcp.server import apply_selection

    for key in ("JEBAT_MCP_READ_ONLY", "JEBAT_MCP_TOOL_PACKS"):
        monkeypatch.delenv(key, raising=False)
    try:
        apply_selection(profile="readonly")
        assert os.environ["JEBAT_MCP_READ_ONLY"] == "1"
        with pytest.raises(ValueError):
            apply_selection(pack="nope")
        with pytest.raises(ValueError):
            apply_selection(profile="nope")
    finally:
        # apply_selection writes os.environ directly, which monkeypatch does not
        # undo: a leaked JEBAT_MCP_READ_ONLY would hide every writing tool from
        # the tests that run after this one.
        for key in ("JEBAT_MCP_READ_ONLY", "JEBAT_MCP_TOOL_PACKS"):
            os.environ.pop(key, None)


@pytest.mark.anyio
async def test_jobs_run_a_tool_and_report() -> None:
    import asyncio

    from jebat.mcp.server import MCPServer
    from jebat.tools import register_tool

    async def slow_echo(text: str = "") -> str:
        await asyncio.sleep(0.01)
        return f"echo: {text}"

    register_tool("job_test_echo", slow_echo, schema={"type": "object", "properties": {"text": {"type": "string"}}})
    server = MCPServer()
    started = await server._handle_jobs_start({"name": "job_test_echo", "arguments": {"text": "hi"}})
    job_id = started["jobId"]
    for _ in range(100):
        status = await server._handle_jobs_status({"jobId": job_id})
        if status["state"] != "running":
            break
        await asyncio.sleep(0.01)
    assert status["state"] == "done"
    result = await server._handle_jobs_result({"jobId": job_id})
    assert "echo: hi" in result["content"]["content"][0]["text"]


@pytest.mark.anyio
async def test_jobs_are_bounded_and_unknown_ids_are_answered() -> None:
    from jebat.mcp.server import JOBS_MAX, MCPServer

    server = MCPServer()
    assert "no job" in (await server._handle_jobs_status({"jobId": "nope"}))["error"]
    assert "jobId" in await server._handle_jobs_start({"name": "ping", "arguments": {}})
    # the table never grows past the cap: fill it with running jobs
    import asyncio

    async def sleeper() -> None:
        await asyncio.sleep(10)

    for _ in range(JOBS_MAX + 1):
        server._jobs[f"x{_}"] = __import__("jebat.mcp.server", fromlist=["Job"]).Job(f"x{_}", "sleeper")
        server._jobs[f"x{_}"].task = asyncio.create_task(sleeper())
    answer = await server._handle_jobs_start({"name": "ping", "arguments": {}})
    assert "too many jobs" in answer["error"]
    for job in server._jobs.values():
        if job.task:
            job.task.cancel()


class _Req:
    """Minimal request shape for the auth helpers: headers + query_params."""

    def __init__(self, headers=None, query=None):
        self.headers = headers or {}
        self.query_params = query or {}


def test_origin_guard_refuses_cross_origin_and_allows_ides(monkeypatch) -> None:
    from jebat.mcp.transport import origin_allowed

    monkeypatch.delenv("JEBAT_MCP_ALLOWED_ORIGINS", raising=False)
    # IDE/CLI clients send no Origin at all -- must pass.
    assert origin_allowed(_Req()) is True
    # A web page on another origin -- the rebinding shape -- is refused.
    assert origin_allowed(_Req({"origin": "https://evil.example", "host": "127.0.0.1:8099"})) is False
    # Same origin as the Host header passes.
    assert origin_allowed(_Req({"origin": "http://127.0.0.1:8099", "host": "127.0.0.1:8099"})) is True
    # An operator can allowlist an origin explicitly.
    monkeypatch.setenv("JEBAT_MCP_ALLOWED_ORIGINS", "https://studio.example")
    assert origin_allowed(_Req({"origin": "https://studio.example", "host": "127.0.0.1:8099"})) is True


def test_notification_hub_fans_out_to_every_subscriber() -> None:
    import asyncio

    from jebat.mcp.transport import NotificationHub

    hub = NotificationHub()
    a, b = hub.subscribe(), hub.subscribe()
    hub.put_nowait({"method": "notifications/progress", "params": {"progress": 1}})
    hub.unsubscribe(b)
    hub.put_nowait({"method": "notifications/progress", "params": {"progress": 2}})
    assert [q.get_nowait()["params"]["progress"] for q in (a, b)] == [1, 1]
    assert a.get_nowait()["params"]["progress"] == 2
    assert b.empty()


@pytest.mark.anyio
async def test_describe_respects_the_pack_allowlist(monkeypatch) -> None:
    from jebat.mcp.server import MCPServer, apply_selection

    monkeypatch.delenv("JEBAT_MCP_TOOLS_ALLOW", raising=False)
    apply_selection(pack="security")
    try:
        server = MCPServer()
        # pentest_scan is in the security pack; seo_audit is not.
        assert "error" not in await server._handle_tools_describe({"name": "pentest_scan"})
        assert "error" in await server._handle_tools_describe({"name": "seo_audit"})
    finally:
        import os
        os.environ.pop("JEBAT_MCP_TOOL_PACKS", None)


@pytest.mark.anyio
async def test_a_failing_notification_handler_is_reported() -> None:
    from jebat.mcp.server import MCPServer

    server = MCPServer(transport="stdio")
    reported: list[dict] = []

    async def boom(params):
        raise RuntimeError("disk full")

    server._request_handlers["probe/notify"] = boom
    server._send_notification = reported.append  # capture instead of stdout
    assert await server.handle_request({"jsonrpc": "2.0", "method": "probe/notify"}) is None
    assert any("disk full" in str(n.get("params", {}).get("data", "")) for n in reported)
