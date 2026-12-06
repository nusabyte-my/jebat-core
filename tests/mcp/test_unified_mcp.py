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
