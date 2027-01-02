"""Tests for the MCP bridge (mcp_describe / mcp_call) and the from-mcp foundry.

Everything runs against tests/mock_mcp_server.py through a temp config file
(JEBAT_MCP_CONFIG), so no real MCP server or provider is touched.
"""

import json
import socket
import sys
import textwrap
from pathlib import Path

import pytest

from jebat_cli_new import mcp_bridge
from jebat_cli_new.agentix_auto import AgentixAutoError
from jebat_cli_new.agentix_mcp import from_mcp

MOCK_SERVER = Path(__file__).resolve().parent / "mock_mcp_server.py"


@pytest.fixture()
def mock_config(tmp_path, monkeypatch):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        textwrap.dedent(
            f"""\
            mcp:
              mock:
                transport: stdio
                command: {sys.executable}
                args: ["{MOCK_SERVER.as_posix()}"]
                enabled: true
                timeout: 20
              gated:
                transport: stdio
                command: {sys.executable}
                args: ["{MOCK_SERVER.as_posix()}"]
                enabled: true
                timeout: 20
                require_approval: true
              offline:
                transport: stdio
                command: {sys.executable}
                args: ["{MOCK_SERVER.as_posix()}"]
                enabled: false
            """
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("JEBAT_MCP_CONFIG", str(cfg))
    return cfg


@pytest.mark.parametrize("reference", ["${MCP_TEST_TOKEN}", "{env:MCP_TEST_TOKEN}"])
@pytest.mark.asyncio
async def test_http_credentials_expand_once_in_both_clients(mock_config, monkeypatch, reference):
    from jebat.mcp.client import HTTPTransport, MCPClient

    entry = {"transport": "http", "url": "https://example.invalid/mcp",
             "headers": {"Authorization": "Bearer " + reference, "X-Client": "literal"}}
    config = {"mcp": {"demo": entry}}
    mock_config.write_text(json.dumps(config))
    monkeypatch.setenv("MCP_TEST_TOKEN", "opaque{env:OTHER}")
    monkeypatch.setenv("OTHER", "must-not-expand")
    for cfg in (mcp_bridge._server_config("demo"), MCPClient(config)._servers["demo"]):
        transport = HTTPTransport(cfg)
        await transport.start()
        try:
            assert transport.client.headers["Authorization"] == "Bearer opaque{env:OTHER}"
            assert transport.client.headers["X-Client"] == "literal"
        finally:
            await transport.stop()


@pytest.mark.parametrize("empty", [False, True])
def test_missing_header_variable_fails_before_connection(mock_config, monkeypatch, empty):
    monkeypatch.delenv("MCP_TEST_TOKEN", raising=False)
    if empty:
        monkeypatch.setenv("MCP_TEST_TOKEN", "")
    entry = {"transport": "http", "url": "https://example.invalid/mcp",
             "headers": {"Authorization": "private-prefix ${MCP_TEST_TOKEN}"}}
    mock_config.write_text(json.dumps({"mcp": {"demo": entry}}))
    error = mcp_bridge.handle_mcp_describe({"server": "demo"})
    assert "Missing MCP header environment variable: MCP_TEST_TOKEN" in error
    assert "private-prefix" not in error


def test_console_reuses_jebat_connection_and_closes_it(mock_config, monkeypatch):
    mock_config.write_text(mock_config.read_text().replace("  mock:", "  jebat-mcp:"))
    with mcp_bridge.ConsoleMCP() as console:
        assert console.ready.wait(3) and console.status == "connected"
        assert console.count >= 2
        process = console.session.transport.process
        # No second process is necessary to inspect or use the connected server.
        def reject_new_session(*args):
            pytest.fail("launched a second session")
        monkeypatch.setattr(mcp_bridge, "_Session", reject_new_session)
        console.start()
        assert mcp_bridge.describe_server(console.name)["server_info"]["name"] == "mock-mcp"
        assert mcp_bridge.call_tool(console.name, "echo", {"text": "one"})["text"] == "one"
    assert process.returncode is not None


def test_refused_loopback_uses_approved_stdio_for_this_console_only(mock_config, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(mcp_bridge, "_builtin_server", lambda: {
        "command": sys.executable, "args": [str(MOCK_SERVER)], "require_approval": True,
    })
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{reserved.getsockname()[1]}/mcp"
        mock_config.write_text(f"mcp:\n  jebat:\n    transport: http\n    url: {url}\n")
        with mcp_bridge.ConsoleMCP() as console:
            # Issue the first request before the startup thread finishes choosing a transport.
            assert mcp_bridge.server_requires_approval("jebat")
            assert mcp_bridge.describe_server("jebat")["server_info"]["name"] == "mock-mcp"
            assert "local stdio" in console.summary()
            assert mcp_bridge.list_servers()[0]["transport"] == "stdio"
            assert mcp_bridge.check_servers(["jebat"]) == {"jebat": "reachable"}
            process = console.session.transport.process
            assert mcp_bridge.call_tool("jebat", "echo", {"text": "ready"})["text"] == "ready"
            mock_config.write_text("mcp:\n  jebat:\n    enabled: false\n")
            assert not mcp_bridge.list_servers(include_disabled=False)
        assert process.returncode is not None


@pytest.mark.parametrize("url, options", [
    ("http://example.invalid:8101/mcp", {}),
    ("http://localhost:8101/mcp", {"headers": {"Authorization": "test"}}),
    ("http://127.0.0.1:8101/mcp", {"allow_stdio_fallback": False}),
    ("http://127.0.0.1:8101/mcp?tenant=local", {}),
])
def test_http_refusal_does_not_replace_custom_service(mock_config, monkeypatch, url, options):
    import httpx
    from jebat.mcp.client import HTTPTransport, MCPError

    async def refuse(self, request):
        try:
            raise httpx.ConnectError("refused", request=httpx.Request("POST", url)) from ConnectionRefusedError()
        except httpx.ConnectError as exc:
            raise MCPError(-1, "connection failed") from exc

    monkeypatch.setattr(HTTPTransport, "send_request", refuse)
    entry = {"transport": "http", "url": url, **options}
    mock_config.write_text(json.dumps({"mcp": {"jebat": entry}}))
    with mcp_bridge.ConsoleMCP() as console:
        assert console.ready.wait(3) and console.status == "failed"
        assert mcp_bridge.list_servers()[0]["url"] == url


def test_http_rejection_keeps_configured_transport(mock_config, monkeypatch):
    from jebat.mcp.client import HTTPTransport, MCPError

    async def reject(self, request):
        raise MCPError(-1, "HTTP 401")

    monkeypatch.setattr(HTTPTransport, "send_request", reject)
    mock_config.write_text("mcp:\n  jebat:\n    transport: http\n    url: http://localhost:8101/mcp\n")
    with mcp_bridge.ConsoleMCP() as console:
        assert console.ready.wait(3) and console.status == "failed"
        assert mcp_bridge.list_servers()[0]["transport"] == "http"


def test_console_respects_disabled_alias(mock_config):
    mock_config.write_text("mcp:\n  jebat:\n    enabled: false\n")
    with mcp_bridge.ConsoleMCP() as console:
        assert console.status == "disabled"
        assert not mcp_bridge.list_servers(include_disabled=False)


def test_console_failed_launch_is_safe_to_report(mock_config):
    mock_config.write_text("mcp:\n  jebat-mcp:\n    command: /missing/private-server\n")
    with mcp_bridge.ConsoleMCP() as console:
        assert console.ready.wait(3)
        assert "failed" in console.summary()
        assert "private-server" not in console.summary()


def test_startup_probes_enabled_catalogs_and_prompts_for_repair(mock_config, monkeypatch):
    from jebat_cli_new.load_jebat import Startup
    monkeypatch.setenv("JEBAT_NO_UPDATE_CHECK", "1")
    mock_config.write_text(mock_config.read_text().replace("  mock:", "  jebat:") +
                           "  broken:\n    command: /missing/secret-path\n")
    with mcp_bridge.ConsoleMCP() as console:
        startup = Startup(console)
        assert console.ready.wait(4)
        startup.health.thread.join(5)
        assert startup.health.states["gated"].endswith(" tools")
        assert "offline" not in startup.health.states
        assert startup.health.failures == ["broken"]
        report = startup.report(100)
        assert "/update" in report and "secret-path" not in report
        mock_config.write_text(mock_config.read_text().replace("  broken:", "  broken:\n    enabled: false"))
        startup.health.start()
        startup.health.thread.join(4)
        assert not startup.health.failures
        assert not startup.health.issues


@pytest.mark.asyncio
async def test_inventory_validates_all_pages_and_never_calls_tools():
    class Server:
        server_info = {"protocolVersion": "test"}
        second = [{"name": "two", "inputSchema": {}}]

        async def request(self, method, params):
            assert method == "tools/list"
            if not params:
                return {"tools": [{"name": "one", "inputSchema": {}}], "nextCursor": "more"}
            assert params == {"cursor": "more"}
            return {"tools": self.second}

    server = Server()
    assert await mcp_bridge._catalog(server) == 2
    for invalid in ([{"name": "one", "inputSchema": {}}], [{"name": "two"}], None):
        server.second = invalid
        with pytest.raises(mcp_bridge.MCPBridgeError, match="invalid catalog"):
            await mcp_bridge._catalog(server)


def test_inventory_flags_missing_local_handler(monkeypatch):
    from jebat_cli_new import load_jebat, tools
    monkeypatch.setitem(tools.HANDLERS, "mcp_describe", None)
    assert "mcp_describe" in load_jebat.local_inventory()[1]


def test_console_mcp_checks_only_enabled_servers(mock_config, capsys):
    from jebat_cli_new import jebat, repl_console

    with mock_config.open("a") as config:
        config.write("  broken:\n    command: /missing/test-server\n    args: ['private-argument']\n")
    st = repl_console.ReplState(None, None, None, None, cmd="/mcp")
    repl_console._dispatch_command(st)
    listing = capsys.readouterr().out
    assert "configured" in listing and "offline" in listing and "reachable" not in listing
    st.arg = "check"
    repl_console._dispatch_command(st)
    report = capsys.readouterr().out
    assert report.count("reachable") == 2 and "disabled" in report and "failed" in report
    assert "private-argument" not in report and "test-server" not in report
    st.arg = "check mock"
    repl_console._dispatch_command(st)
    single = capsys.readouterr().out
    assert "reachable" in single and "gated" not in single


def test_list_servers_reports_transport_and_flags(mock_config):
    names = {s["name"]: s for s in mcp_bridge.list_servers()}
    assert set(names) == {"mock", "gated", "offline"}
    assert names["mock"]["transport"] == "stdio"
    assert names["mock"]["enabled"] is True
    assert names["offline"]["enabled"] is False
    assert names["gated"]["require_approval"] is True
    assert mcp_bridge.server_requires_approval("gated") is True
    assert mcp_bridge.server_requires_approval("mock") is False


def test_describe_lists_tools_with_annotations(mock_config):
    info = mcp_bridge.describe_server("mock")
    tools = {t["name"]: t for t in info["tools"]}
    assert info["tool_count"] == 2
    assert set(tools) == {"echo", "write_note"}
    assert tools["echo"]["read_only_hint"] is True
    assert tools["write_note"]["read_only_hint"] is False
    assert tools["write_note"]["required"] == ["path", "text"]
    assert info["server_info"]["name"] == "mock-mcp"


def test_call_echo_returns_text(mock_config):
    out = mcp_bridge.call_tool("mock", "echo", {"text": "hello mcp"})
    assert out["is_error"] is False
    assert out["text"] == "hello mcp"


def test_call_write_note_writes_file(mock_config, tmp_path):
    target = tmp_path / "note.txt"
    out = mcp_bridge.call_tool("mock", "write_note", {"path": str(target), "text": "hi"})
    assert out["is_error"] is False
    assert target.read_text(encoding="utf-8") == "hi"


def test_call_unknown_tool_reports_error_text(mock_config):
    out = mcp_bridge.call_tool("mock", "nope", {})
    assert out["is_error"] is True
    assert "unknown tool" in out["text"]


def test_execute_tool_surface(mock_config, monkeypatch):
    from jebat_cli_new.tools import HANDLERS, TOOL_DEFINITIONS, execute_tool

    assert "mcp_describe" in HANDLERS and "mcp_call" in HANDLERS
    names = {d["name"] for d in TOOL_DEFINITIONS}
    assert {"mcp_describe", "mcp_call"} <= names

    described = execute_tool("mcp_describe", {"server": "mock"}, yolo=True)
    assert "echo" in described and "write_note" in described

    called = execute_tool(
        "mcp_call", {"server": "mock", "tool": "echo", "arguments": {"text": "via execute"}},
        yolo=True,
    )
    assert "via execute" in called


def test_execute_tool_unknown_server_is_error_string(mock_config):
    from jebat_cli_new.tools import execute_tool

    out = execute_tool("mcp_call", {"server": "ghost", "tool": "x", "arguments": {}}, yolo=True)
    assert out.startswith("[MCP_ERROR]")
    assert "unknown MCP server" in out


# ── from-mcp foundry ─────────────────────────────────────────────────────────

VALID_DRAFT = {
    "name": "mock-ops",
    "description": "Runs mock operations over the mock MCP server. Use for mock, echo, or note tasks.",
    "doctrine": (
        "# Mock-ops doctrine\n\n"
        "Mission: exercise the mock server with evidence for every claim.\n\n"
        "Method:\n1. mcp_describe the server.\n2. mcp_call echo for the input text.\n\n"
        "Output: note.md with the echoed text and the exact calls made."
    ),
    "tools": ["read_file", "write_file"],
    "max_iterations": 8,
    "jailed": False,
}

SNAPSHOT = {
    "server": "mock",
    "protocol": "2024-11-05",
    "server_info": {"name": "mock-mcp", "version": "0.0.1"},
    "tool_count": 2,
    "tools": [
        {"name": "echo", "description": "Echo back the provided text.", "required": ["text"], "read_only_hint": True},
        {"name": "write_note", "description": "Write text to a file path.", "required": ["path", "text"], "read_only_hint": False},
    ],
}


def test_from_mcp_with_injected_draft(tmp_path):
    outcome = from_mcp(
        "mock",
        target_dir=tmp_path,
        draft=VALID_DRAFT,
        tools_snapshot=SNAPSHOT,
    )
    spec = outcome["spec"]
    assert spec["name"] == "mock-ops"
    assert "mcp_describe" in spec["tools"] and "mcp_call" in spec["tools"]
    sol = Path(outcome["path"])
    assert (sol / "mcp-snapshot.json").is_file()
    snapshot = json.loads((sol / "mcp-snapshot.json").read_text(encoding="utf-8"))
    assert snapshot["tool_count"] == 2
    doctrine = (sol / "agent.md").read_text(encoding="utf-8")
    assert "mcp_call" in doctrine and "mcp-snapshot.json" in doctrine
    manifest = (sol / "agentix.yaml").read_text(encoding="utf-8")
    assert "mcp_describe" in manifest and "mcp_call" in manifest
    assert outcome["build"]["manifest_sha256"]


def test_from_mcp_introspects_live_server(mock_config, tmp_path):
    # No snapshot injection: the real (mock) server is spawned for tools/list.
    outcome = from_mcp("mock", target_dir=tmp_path, draft=VALID_DRAFT)
    assert outcome["mcp"]["tool_count"] == 2
    assert (Path(outcome["path"]) / "mcp-snapshot.json").is_file()


def test_from_mcp_unknown_server_raises(mock_config, tmp_path):
    with pytest.raises(AgentixAutoError):
        from_mcp("nope", target_dir=tmp_path, draft=VALID_DRAFT)


def test_from_mcp_rejects_bad_deploy(tmp_path):
    with pytest.raises(AgentixAutoError):
        from_mcp("mock", target_dir=tmp_path, deploy="vps", draft=VALID_DRAFT, tools_snapshot=SNAPSHOT)
    assert list(tmp_path.iterdir()) == []
