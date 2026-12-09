"""JEBAT Memory Tools — agent-callable memory operations.

Exposes MemoryManager.store/search/delete/forget as registered tools so
the agent can persist facts across sessions without user intervention.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from jebat.core.memory import MemoryImportance, MemoryLayer, MemoryManager, MemoryMetadata
from jebat.tools import register_tool

# Shared with AutoMimpi: traces must carry this tag to be seen by the project's
# own dream/analyze cycle (see jebat/tools/automimpi_tools.py PROJECT_TAG).
PROJECT_TAG = "project"

MEMORY_BASE_DIR = Path.home() / ".jebat" / "memory"

# ── Singleton MemoryManager instance ─────────────────────────────────────
# Created lazily and shared across all tool calls. The in-memory store
# persists for the lifetime of the agent process.
_memory_manager: MemoryManager | None = None


def _get_manager() -> MemoryManager:
    global _memory_manager
    if _memory_manager is None:
        _memory_manager = MemoryManager(config={"storage_path": str(MEMORY_BASE_DIR)})
    return _memory_manager


# ── Memory Store ─────────────────────────────────────────────────────────

@register_tool(
    "memory_store",
    schema={
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "The fact, preference, or information to remember. Be concise — one sentence is ideal.",
            },
            "category": {
                "type": "string",
                "enum": ["user", "memory"],
                "default": "memory",
                "description": "'user' for personal details about the user, 'memory' for environment facts and lessons learned.",
            },
            "importance": {
                "type": "string",
                "enum": ["critical", "high", "medium", "low"],
                "default": "medium",
                "description": "How important this memory is. Critical/high memories survive longer.",
            },
        },
        "required": ["content"],
    },
    safety_tier="auto",
    timeout=10,
    description="Save a durable fact to memory. The agent uses this to remember user preferences, "
                "environment details, project conventions, and lessons learned across sessions.",
)
async def memory_store(
    content: str,
    category: str = "memory",
    importance: str = "medium",
) -> dict[str, Any]:
    """Store a memory."""
    mgr = _get_manager()

    # Map category to memory layer
    layer_map = {
        "user": MemoryLayer.M3_CONCEPTUAL,   # User facts are permanent
        "memory": MemoryLayer.M2_SEMANTIC,   # Environment facts are long-lived
    }
    layer = layer_map.get(category, MemoryLayer.M2_SEMANTIC)

    # Project-scope the fact. AutoMimpi's dream/analyze read only traces tagged
    # `project:<name>` (and matching `context.project_root`), so an untagged
    # fact was invisible to the project's own consolidation while still leaking
    # into every other project's global reads. Mirror project_remember.
    project_root = Path.cwd().resolve()
    project = project_root.name or "workspace"
    importance_enum = {
        "critical": MemoryImportance.CRITICAL,
        "high": MemoryImportance.HIGH,
        "medium": MemoryImportance.MEDIUM,
        "low": MemoryImportance.LOW,
    }.get(importance, MemoryImportance.MEDIUM)
    metadata = MemoryMetadata(
        user_id="default",
        source="memory_store",
        tags=[PROJECT_TAG, f"project:{project}", f"category:{category}"],
        importance=importance_enum,
        context={"project_root": str(project_root)},
    )

    try:
        memory_id = await mgr.store(
            content=content,
            layer=layer,
            metadata=metadata,
        )
        return {
            "status": "stored",
            "memory_id": memory_id,
            "category": category,
            "layer": layer.value,
            "project": project,
            "quality": 1.0,
            "content_preview": content[:100],
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


# ── Memory Search ─────────────────────────────────────────────────────────

@register_tool(
    "memory_search",
    schema={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query to find relevant memories. Use keywords, not full sentences.",
            },
            "category": {
                "type": "string",
                "enum": ["user", "memory", "all"],
                "default": "all",
                "description": "Filter by category: 'user' for personal details, 'memory' for environment facts, 'all' for everything.",
            },
            "limit": {
                "type": "integer",
                "default": 5,
                "minimum": 1,
                "maximum": 20,
                "description": "Maximum number of results to return.",
            },
        },
        "required": ["query"],
    },
    safety_tier="auto",
    timeout=10,
    description="Search saved memories. Use this to recall user preferences, environment setup, "
                "project conventions, or past lessons before answering or taking action.",
)
async def memory_search(
    query: str,
    category: str = "all",
    limit: int = 5,
) -> dict[str, Any]:
    """Search for memories."""
    mgr = _get_manager()

    # `asearch` (not the sync `search`) so enhanced-memory recall — similarity
    # and Ghost DB vector results — is included. The HTTP router already uses
    # it; this tool used the sync substring search, so the agent-facing surface
    # silently returned a strictly weaker result set than `/api/memory/search`.
    try:
        results = await mgr.asearch(query=query, user_id="default", limit=limit)
    except Exception as e:
        return {"status": "error", "error": str(e), "results": []}

    # Filter by category if requested
    if category != "all":
        target_layer = MemoryLayer.M3_CONCEPTUAL if category == "user" else MemoryLayer.M2_SEMANTIC
        results = [r for r in results if r.layer == target_layer]

    formatted = []
    for mem in results[:limit]:
        heat_val = round(mem.heat.calculate(), 3)
        quality = getattr(mem, "quality", None)
        if quality is None:
            quality = round(min(1.0, heat_val * 0.5 + 0.5), 3)
        formatted.append({
            "memory_id": mem.memory_id,
            "content": mem.content,
            "layer": mem.layer.value,
            "heat": heat_val,
            "quality": quality,
            "created": mem.created_at.isoformat(),
        })
    return {
        "status": "ok",
        "query": query,
        "count": len(formatted),
        "results": formatted,
    }


# ── Memory Forget ─────────────────────────────────────────────────────────

@register_tool(
    "memory_forget",
    schema={
        "type": "object",
        "properties": {
            "memory_id": {
                "type": "string",
                "description": "The memory_id to forget. Get this from memory_search results.",
            },
        },
        "required": ["memory_id"],
    },
    safety_tier="confirm",  # Deletion requires user confirmation
    timeout=10,
    description="Delete a memory by its ID. Use when information is outdated, wrong, "
                "or the user asks to forget something.",
)
async def memory_forget(memory_id: str) -> dict[str, Any]:
    """Delete a memory by ID."""
    mgr = _get_manager()

    # Manager clears the legacy record AND the linked enhanced trace, then
    # persists. Offloaded because the enhanced store rewrites traces.json.
    removed = await asyncio.to_thread(mgr.forget, memory_id)

    if removed:
        return {"status": "deleted", "memory_id": memory_id}
    return {"status": "not_found", "memory_id": memory_id}


# ── Memory Stats ──────────────────────────────────────────────────────────

@register_tool(
    "memory_stats",
    schema={
        "type": "object",
        "properties": {},
    },
    safety_tier="auto",
    timeout=5,
    description="Get memory system statistics: total memories, breakdown by layer, consolidation status.",
)
async def memory_stats() -> dict[str, Any]:
    """Get memory statistics."""
    mgr = _get_manager()
    return await asyncio.to_thread(mgr.get_stats)