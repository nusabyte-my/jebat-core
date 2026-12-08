"""JEBAT MCP -- one package for every side of the Model Context Protocol.

``server``   the one MCP server: the JEBAT tool registry plus the dev tools folded in from the
             old ``mcp_registry`` server, spoken over stdio or Streamable HTTP.
``client``   the client that calls other MCP servers as native tools.
``protocol`` the wire constants and server identity, the single source for all of it.

The old split (``jebat.features.mcp`` and ``jebat.mcp_registry``) is gone; both were merged here.
"""

from .protocol import (
    CLIENT_NAME,
    CLIENT_VERSION,
    JSONRPC_VERSION,
    MCP_PROTOCOL_VERSION,
    SERVER_NAME,
    SERVER_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
)

__all__ = [
    "CLIENT_NAME",
    "CLIENT_VERSION",
    "JSONRPC_VERSION",
    "MCP_PROTOCOL_VERSION",
    "SERVER_NAME",
    "SERVER_VERSION",
    "SUPPORTED_PROTOCOL_VERSIONS",
]
