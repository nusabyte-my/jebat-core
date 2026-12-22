"""JEBAT Harness tools — the ultra-harness (Pencak) over MCP.

Registers the governed autonomy loop into the shared TOOL_REGISTRY so the
CLI agent, the REPL and the MCP server all expose the same surface:

- harness_status   : workspace, mission, gates, ledger chain, memory sizes
- harness_verify   : walk the hash chain, report OK / BROKEN
- harness_trace    : evidence lineage for one run or evidence id
- harness_mcp      : probe the jebat.online MCP tool plane (tool/tier counts)
- harness_run      : plan -> dispatch -> execute -> gate -> record -> report

Roles are least-privilege (roles.py); gates are machine-verifiable
(evaluate.py); memory promotes to L2/L1 only after gates pass; the ledger is
append-only and hash-chained (ledger.py). The bridge in mcp.py enforces the
safety tiers the remote MCP declares (default / confirm / dangerous).
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from jebat.tools import register_tool


def _engine():
    """Build an Engine lazily; import errors surface as tool errors, not crashes."""
    from jebat.harness.engine import Engine
    return Engine()


def _json(result) -> str:
    return json.dumps(result, indent=2, ensure_ascii=False, default=str)


@register_tool(
    "harness_status",
    schema={"type": "object", "properties": {
        "root": {"type": "string", "description": "Optional workspace root (default: ~/.nusabyte/pencak-workspace)."},
    }},
    safety_tier="auto",
    timeout=30,
    description="JEBAT ultra-harness status: workspace, mission header, gate count, evidence ledger chain state, L1 memory size.",
)
async def harness_status(root: str | None = None):
    eng = _engine()
    if root:
        from jebat.harness.config import ensure_workspace
        eng.root = ensure_workspace(root)
        eng.ledger = eng.ledger.__class__(eng.root)
        eng.memory = eng.memory.__class__(eng.root)
    ok, idx = eng.ledger.verify()
    try:
        mission_head = eng.mission().splitlines()[0]
    except Exception as exc:  # noqa: BLE001 — unreadable mission must not kill status
        mission_head = f"unreadable: {exc}"
    return {
        "workspace": str(eng.root),
        "mission": mission_head,
        "gates": len(eng.criteria().get("gates", [])),
        "ledger_entries": len(eng.ledger.tail(999)),
        "ledger_chain": "OK" if ok else f"BROKEN at index {idx}",
        "l1_memory_bytes": len(eng.memory.read_l1()),
        "usage": _usage_totals(eng),
        "mcp_url": eng.mcp.url,
    }


def _usage_totals(eng) -> dict:
    from jebat.harness.usage import summarize
    return summarize(eng.ledger.path)["totals"]


@register_tool(
    "harness_usage",
    schema={"type": "object", "properties": {
        "last": {"type": "integer", "description": "How many recent runs to list (default 20)."},
        "root": {"type": "string", "description": "Optional workspace root."},
    }},
    safety_tier="auto",
    timeout=30,
    description="Token usage and estimated cost per harness run, derived from the hash-chained evidence ledger (Bendahara's account book). Unpriced models are flagged, never shown as free.",
)
async def harness_usage(last: int = 20, root: str | None = None):
    eng = _engine()
    if root:
        from jebat.harness.config import ensure_workspace
        eng.ledger = eng.ledger.__class__(ensure_workspace(root))
    from jebat.harness.usage import summarize
    return summarize(eng.ledger.path, last=last)


@register_tool(
    "harness_verify",
    schema={"type": "object", "properties": {
        "root": {"type": "string", "description": "Optional workspace root."},
    }},
    safety_tier="auto",
    timeout=30,
    description="Verify the harness evidence ledger hash chain. Returns OK or the broken index.",
)
async def harness_verify(root: str | None = None):
    eng = _engine()
    if root:
        from jebat.harness.config import ensure_workspace
        eng.ledger = eng.ledger.__class__(ensure_workspace(root))
    ok, idx = eng.ledger.verify()
    return {"chain": "OK" if ok else "BROKEN", "broken_index": idx}


@register_tool(
    "harness_trace",
    schema={"type": "object", "properties": {
        "id": {"type": "string", "description": "Run id or evidence id to trace (required)."},
        "root": {"type": "string", "description": "Optional workspace root."},
    }},
    safety_tier="auto",
    timeout=30,
    description="Trace harness evidence lineage for a run id or evidence id from the hash-chained ledger.",
)
async def harness_trace(id: str, root: str | None = None):
    if not id:
        return {"error": "harness_trace requires an id (see harness_status for recent ids)"}
    eng = _engine()
    if root:
        from jebat.harness.config import ensure_workspace
        eng.ledger = eng.ledger.__class__(ensure_workspace(root))
    rows = eng.ledger.trace(id)
    return {"id": id, "records": rows, "count": len(rows)}


@register_tool(
    "harness_mcp",
    schema={"type": "object", "properties": {
        "url": {"type": "string", "description": "Optional MCP endpoint override (default https://mcp.jebat.online/mcp)."},
    }},
    safety_tier="auto",
    timeout=90,
    description="Probe the jebat.online MCP tool plane: total tools and count per safety tier (default/confirm/dangerous).",
)
async def harness_mcp(url: str | None = None):
    eng = _engine()
    if url:
        eng.mcp.url = url
    tools = eng.mcp.tools()
    tiers: dict[str, int] = {}
    for t in tools:
        k = (t.get("_meta") or {}).get("jebat/safetyTier", "default")
        tiers[k] = tiers.get(k, 0) + 1
    return {"url": eng.mcp.url, "tools": len(tools), "tiers": tiers}


@register_tool(
    "harness_stream",
    schema={"type": "object", "properties": {
        "task": {"type": "string", "description": "Mission text. Omit to use the workspace mission.md."},
        "iterations": {"type": "integer", "description": "Max execute->gate cycles (default 2)."},
        "root": {"type": "string", "description": "Optional workspace root."},
    }},
    safety_tier="confirm",
    timeout=600,
    description="Run the harness loop and return the full event stream (turn.started, agent.*, gate.evaluated, memory.promoted, turn.finished) alongside the final result. Use to watch a mission's phases without attaching to SSE.",
)
async def harness_stream(task: str | None = None, iterations: int = 2,
                         root: str | None = None):
    eng = _engine()
    if root:
        from jebat.harness.config import ensure_workspace
        eng.root = ensure_workspace(root)
        eng.ledger = eng.ledger.__class__(eng.root)
        eng.memory = eng.memory.__class__(eng.root)
    events: list[dict] = []
    q = eng.bus.subscribe()

    def _drain():
        try:
            while True:
                events.append(q.get(timeout=0.5))
        except Exception:
            return

    import threading as _threading
    t = _threading.Thread(target=_drain, daemon=True)
    t.start()
    try:
        result = await asyncio.to_thread(eng.run, task=task, max_iterations=max(1, int(iterations)))
    finally:
        t.join(timeout=1)
        eng.bus.unsubscribe(q)
    return {"events": events, "result": result}


@register_tool(
    "harness_run",
    schema={"type": "object", "properties": {
        "task": {"type": "string", "description": "Mission text. Omit to use the workspace mission.md."},
        "iterations": {"type": "integer", "description": "Max execute->gate cycles (default 3)."},
        "confirmed": {"type": "boolean", "description": "Auto-confirm CONFIRM/DANGEROUS MCP tools (default false)."},
        "root": {"type": "string", "description": "Optional workspace root."},
    }},
    safety_tier="confirm",
    timeout=600,
    description="Run the JEBAT ultra-harness autonomy loop (Pencak): plan -> dispatch -> execute -> machine-verifiable gates -> evidence ledger -> report. Read-only roles stay read-only; the evidence ledger is append-only.",
)
async def harness_run(task: str | None = None, iterations: int = 3,
                      confirmed: bool = False, root: str | None = None):
    eng = _engine()
    if root:
        from jebat.harness.config import ensure_workspace
        eng.root = ensure_workspace(root)
        eng.ledger = eng.ledger.__class__(eng.root)
        eng.memory = eng.memory.__class__(eng.root)
    eng.auto_confirm = bool(confirmed)
    # The engine loop is synchronous (blocking I/O); run it off the event loop
    # so MCP servers and the CLI agent stay responsive while a mission runs.
    return await asyncio.to_thread(eng.run, task=task, max_iterations=max(1, int(iterations)))
