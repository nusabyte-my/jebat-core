"""Tool dispatch for the REPL -- every call goes through one guard.

The REPL can reach tools three ways (``/tool name key=val``, an MCP tool the agent loop called,
or a tool the model asks for directly). They all come here, so argument errors, tool errors and
large results are handled once, and a tool can never take the REPL down with it.
"""

from __future__ import annotations

import json
from typing import Any

from ..tools import get_tool

# Result fields too big to echo back into a terminal: shown as a size, not the content.
_LARGE_FIELDS = ("content", "matches", "backup", "stdout", "stderr")


def handle_tool_call(tool_name: str, args: dict[str, Any]) -> str:
    """Look the tool up, execute it under its deadline, return one display string."""
    tool = get_tool(tool_name)
    if tool is None:
        return f"Unknown tool: {tool_name}"

    import asyncio
    import inspect

    handler = tool["handler"]
    timeout = float(tool.get("timeout") or 30)
    try:
        result = handler(**args)
        if inspect.isawaitable(result):
            result = asyncio.run(asyncio.wait_for(result, timeout=timeout))
    except asyncio.TimeoutError:
        return f"TIMEOUT: '{tool_name}' exceeded its {timeout:.0f}s deadline"
    except TypeError as e:
        return f"Tool argument error for '{tool_name}': {e}"
    except Exception as e:  # a tool must never take the REPL down
        return f"Tool error for '{tool_name}': {e}"

    if isinstance(result, dict):
        if result.get("error"):
            return f"[{tool_name}] error: {result['error']}"
        return f"[{tool_name}] {_format_result(result)}"

    return f"[{tool_name}] {result}"


def _format_result(d: dict[str, Any]) -> str:
    """One line of key=value pairs, large content fields folded to a size."""
    parts = []
    for k, v in sorted(d.items()):
        if k in _LARGE_FIELDS:
            if isinstance(v, str) and len(v) > 60:
                v = f"{v[:57]}...[{len(v)} chars]"
            elif isinstance(v, list):
                v = f"[{len(v)} items]"
            elif isinstance(v, (dict,)):
                v = json.dumps(v, separators=(",", ":"))[:60]
        parts.append(f"{k}={v}")
    return ", ".join(parts)


def parse_kv(arg: str) -> dict[str, str]:
    """Parse ``key=val key2=val2`` into a dict; a bare word becomes ``word=""``."""
    out: dict[str, str] = {}
    for kv in arg.strip().split():
        if "=" in kv:
            k, v = kv.split("=", 1)
            out[k] = v
        else:
            out[kv] = ""
    return out


__all__ = ["handle_tool_call", "parse_kv"]
