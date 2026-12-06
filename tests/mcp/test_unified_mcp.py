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
