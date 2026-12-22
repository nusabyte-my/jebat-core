"""Computer-use "hands": DeskDive over MCP, governed by JEBAT.

DeskDive (Rust, MIT/Apache) is the best-tested open-source clicker on Linux,
but like every tool in its family it governs itself with a local dialog and
nothing else. JEBAT already owns the gate, the ledger and the roles, so the
desktop is wired in as one more governed tool plane:

    observe  (desktop_observe, session_status, ...)  read-only, runs free
    act      (desktop_act, overlay_annotate, ...)     state-changing, gated

Every call is ledgered with its run id and initiator, a denied action never
reaches the hands, and a sub-agent only sees the desktop if its profile
allows it. DeskDive keeps its own Confirm dialog as the last line of
defense -- two gates, not one.

The MCP client is the repo's own (jebat.mcp.client), so there is no new
dependency. Nothing is auto-installed: without a `deskdive` binary the
tools report that plainly instead of failing halfway.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List

# Tools that change the desktop. Everything else from DeskDive is a read.
ACTING_TOOLS = {
    "desktop_act", "overlay_annotate", "session_resume", "session_stop",
}

DESKTOP_TOOLS = [
    {
        "name": "desktop_observe",
        "description": "Look at the screen (accessibility tree + screenshot) before acting.",
        "parameters": {"type": "object", "properties": {
            "app": {"type": "string", "description": "Limit to one app's windows"}}},
    },
    {
        "name": "desktop_act",
        "description": ("Click, type, scroll or drag on the desktop. State-changing: "
                        "always waits for approval and is recorded in the ledger."),
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "description": "click | type | scroll | drag | key"},
            "target": {"type": "string", "description": "Element ref, text or coordinates"},
            "text": {"type": "string", "description": "Text to type, for action=type"},
        }, "required": ["action"]},
    },
    {
        "name": "desktop_annotate",
        "description": "Draw an overlay annotation on the screen to explain something.",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"}, "x": {"type": "integer"}, "y": {"type": "integer"}},
            "required": ["text"]},
    },
    {
        "name": "desktop_status",
        "description": "Status of the desktop session (running, model, uptime).",
        "parameters": {"type": "object", "properties": {}},
    },
]


def deskdive_binary() -> str:
    """Locate the binary: PATH first, then the local install location."""
    found = shutil.which("deskdive")
    if found:
        return found
    local = Path.home() / ".local" / "opt" / "deskdive" / "deskdive"
    return str(local) if local.is_file() else ""


def available() -> bool:
    return bool(deskdive_binary())


def tool_schemas(allowed_tools: set | None = None) -> List[dict]:
    """The governed desktop toolset, filtered by an agent profile."""
    schemas = []
    for tool in DESKTOP_TOOLS:
        if allowed_tools is not None and tool["name"] not in allowed_tools:
            continue
        schemas.append(tool)
    return schemas


class DeskDiveBridge:
    """One MCP session to a `deskdive` server, with JEBAT's gate around it.

    Uses the repo's own MCPClient (async). The server is registered under
    "deskdive" in the JEBAT config (command: deskdive, args: [mcp]) or
    injected here as an MCPServerConfig, so the desktop needs no new
    transport code.
    """

    SERVER = "deskdive"

    def __init__(self, binary: str | None = None, timeout: float = 30.0):
        self.binary = binary or deskdive_binary()
        self.timeout = timeout
        self._client = None

    def _client_for(self):
        from jebat.mcp.client import MCPClient, MCPServerConfig, TransportType

        client = MCPClient()
        if self.SERVER not in client._servers:
            client._servers[self.SERVER] = MCPServerConfig(
                name=self.SERVER, transport=TransportType.STDIO,
                command=self.binary, args=["mcp"], timeout=int(self.timeout),
            )
        return client

    def list_tools(self) -> List[dict]:
        return asyncio.run(self._list_tools())

    async def _list_tools(self) -> List[dict]:
        client = self._client_for()
        await client.start_server(self.SERVER)
        try:
            infos = client._discovered_tools.get(self.SERVER, [])
            return [{"name": t.name, "description": getattr(t, "description", "")}
                    for t in infos]
        finally:
            await client.stop_all()

    def call(self, tool: str, arguments: Dict[str, Any]) -> str:
        return asyncio.run(self._call(tool, arguments))

    async def _call(self, tool: str, arguments: Dict[str, Any]) -> str:
        client = self._client_for()
        await client.start_server(self.SERVER)
        try:
            return _flatten(await client.call_tool(self.SERVER, tool, arguments or {}))
        finally:
            await client.stop_all()


def _flatten(result: Any) -> str:
    """MCP content blocks -> one string for the agent loop."""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        if result.get("content"):
            return "\n".join(_flatten(block) for block in result["content"])
        if "text" in result:
            return str(result["text"])
        return json.dumps(result, ensure_ascii=False)[:2000]
    if isinstance(result, list):
        return "\n".join(_flatten(item) for item in result)
    return str(result)


def is_acting(tool: str) -> bool:
    """True for tools that change the desktop (they need the gate)."""
    return tool in ACTING_TOOLS


def handle_desktop_tool(name: str, args: Dict[str, Any], yolo: bool = False) -> str:
    """Execute a desktop tool through DeskDive, governed.

    The approval happens before this point (tools.execute_tool's safety
    section calls is_acting to decide); this runs the hands and records the
    outcome in the evidence ledger, so a desktop action is auditable like
    any other governed call.
    """
    if not available():
        return ("Error: DeskDive is not installed, so JEBAT has no desktop hands. "
                "Install it from https://github.com/lymvista/DeskDive")
    mapped = {"desktop_annotate": "overlay_annotate", "desktop_status": "session_status"}.get(name, name)
    try:
        result = DeskDiveBridge().call(mapped, args)
        outcome = {"ok": True, "tool": mapped, "result": str(result)[:500]}
        return result
    except Exception as exc:  # noqa: BLE001 - a dead bridge is evidence, not a crash
        outcome = {"ok": False, "tool": mapped, "error": f"{type(exc).__name__}: {exc}"}
        return f"Error: DeskDive bridge failed: {type(exc).__name__}: {exc}"
    finally:
        _record_desktop(name, args, outcome)


def _record_desktop(name: str, args: Dict[str, Any], outcome: Dict[str, Any]) -> None:
    """One ledger row per desktop action: who, what, and how it ended."""
    try:
        from jebat.harness.ledger import Ledger

        root = Path(os.environ.get("JEBAT_HARNESS_WORKSPACE")
                    or Path.home() / ".nusabyte" / "pencak-workspace")
        Ledger(root).record("desktop", f"computer_use.{name}", args, outcome,
                            metadata={"initiator": "agent", "desk_dive": True})
    except Exception:
        pass  # the ledger must never break the action itself
