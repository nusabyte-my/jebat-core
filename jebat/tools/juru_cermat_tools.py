"""Juru Cermat tools — JEBAT's token governor over MCP.

Exposes the token_saver feature (Juru Cermat, the Savings Clerk) in the
shared TOOL_REGISTRY so the CLI agent, the REPL and the MCP server all offer
the same surface:

- juru_cermat_count    : tokens + estimated cost for a text, no model call
- juru_cermat_pack     : files -> one budgeted block, optionally signatures only
- juru_cermat_squash   : verbose command/tool output -> bounded head/tail
- juru_cermat_compress : conversation history -> system + summary + recent turns
- juru_cermat_report   : measured usage, cache hit rate and cost from the local log

Every tool is read-only and deterministic: none calls a model, none sends data
anywhere, and each result states whether it is lossy so a caller never treats
a thinned result for the full one. Reported savings are measured token counts
of before/after text, never estimates of what a model "would have" spent.
"""
from __future__ import annotations

from typing import Any

from jebat.tools import register_tool


async def count_text(text: str, model: str = "") -> dict[str, Any]:
    """Count tokens and estimate cost for a text. Makes no model call."""
    from jebat.features.token_saver import count_tokens, estimate_cost

    tokens = count_tokens(text, model=model)
    return {
        "tokens": tokens,
        "chars": len(text),
        "estimated_cost_usd_if_sent": round(estimate_cost(tokens, 0, model), 6),
        "model": model or "default-tokenizer",
        "lossy": False,
    }


async def pack(
    paths: list[str],
    max_tokens: int = 4000,
    signatures_only: bool = False,
) -> dict[str, Any]:
    """Pack files into one block under a token budget."""
    from jebat.features.token_saver import pack_files

    if max_tokens < 100:
        raise ValueError("max_tokens must be at least 100")
    res = pack_files(list(paths), max_tokens=max_tokens, signatures_only=signatures_only)
    res["content_tokens"] = res.pop("tokens")
    return res


async def squash(text: str, max_lines: int = 200, max_line_chars: int = 400) -> dict[str, Any]:
    """Collapse verbose output: bounded lines, repeated runs, head + tail."""
    from jebat.features.token_saver import count_tokens, squash_output

    if max_lines < 2:
        raise ValueError("max_lines must be at least 2")
    res = squash_output(text, max_lines=max_lines, max_line_chars=max_line_chars)
    before, after = count_tokens(text), count_tokens(res["content"])
    res["tokens_before"] = before
    res["tokens_after"] = after
    res["saved_pct"] = round((before - after) / before * 100, 1) if before else 0.0
    return res


async def compress(
    messages: list[dict[str, str]],
    max_prompt_tokens: int = 2000,
    max_recent_turns: int = 3,
) -> dict[str, Any]:
    """Compress conversation history to a system line, a summary and recent turns."""
    from jebat.features.token_saver import compress_conversation, count_tokens

    if max_recent_turns < 1:
        raise ValueError("max_recent_turns must be at least 1")
    out = compress_conversation(
        list(messages), max_prompt_tokens=max_prompt_tokens, max_recent_turns=max_recent_turns
    )
    before = sum(count_tokens(m.get("content", "")) for m in messages)
    after = sum(count_tokens(m.get("content", "")) for m in out)
    return {
        "messages": out,
        "turns_in": len(messages),
        "turns_out": len(out),
        "tokens_before": before,
        "tokens_after": after,
        "saved_pct": round((before - after) / before * 100, 1) if before else 0.0,
        "lossy": after != before,
    }


async def report(days: int = 7) -> dict[str, Any]:
    """Measured usage, cache hit rate and cost from the local token log."""
    from jebat.features.token_saver import summarize_savings

    if days < 1:
        raise ValueError("days must be at least 1")
    return summarize_savings(days=days)


register_tool(
    name="juru_cermat_count",
    description=(
        "Count tokens and estimate cost for a text before sending it. Deterministic, "
        "makes no model call. Use to decide whether to pack or squash first."
    ),
    handler=count_text,
    schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to measure."},
            "model": {"type": "string", "description": "Optional model name for tokenizer/pricing.", "default": ""},
        },
        "required": ["text"],
    },
)

register_tool(
    name="juru_cermat_pack",
    description=(
        "Pack files into one block under a token budget instead of reading them one "
        "by one. signatures_only keeps imports, decorators, def/class headers and "
        "comments. Reports which files were cut or thinned; result is lossy when it says so."
    ),
    handler=pack,
    schema={
        "type": "object",
        "properties": {
            "paths": {"type": "array", "items": {"type": "string"}, "description": "File paths to pack."},
            "max_tokens": {"type": "integer", "description": "Total token budget (minimum 100).", "default": 4000},
            "signatures_only": {"type": "boolean", "description": "Keep only signatures, not bodies.", "default": False},
        },
        "required": ["paths"],
    },
)

register_tool(
    name="juru_cermat_squash",
    description=(
        "Collapse verbose command or tool output before it floods context: bounds long "
        "lines, folds repeated lines, squeezes blanks, keeps head and tail with an "
        "explicit elision marker. Does not re-run anything."
    ),
    handler=squash,
    schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Raw output to squash."},
            "max_lines": {"type": "integer", "description": "Maximum lines kept (minimum 2).", "default": 200},
            "max_line_chars": {"type": "integer", "description": "Maximum characters per line.", "default": 400},
        },
        "required": ["text"],
    },
)

register_tool(
    name="juru_cermat_compress",
    description=(
        "Compress conversation history: keeps the first message, a one-line summary of "
        "older turns, and the most recent turns verbatim in chronological order."
    ),
    handler=compress,
    schema={
        "type": "object",
        "properties": {
            "messages": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"role": {"type": "string"}, "content": {"type": "string"}},
                    "required": ["role", "content"],
                },
                "description": "Conversation messages, oldest first.",
            },
            "max_prompt_tokens": {"type": "integer", "description": "Token budget for the result.", "default": 2000},
            "max_recent_turns": {"type": "integer", "description": "Turns kept verbatim (minimum 1).", "default": 3},
        },
        "required": ["messages"],
    },
)

register_tool(
    name="juru_cermat_report",
    description=(
        "Measured token usage, cache hit rate and estimated cost from the local log. "
        "Reads only records already written; reports zero when nothing was logged."
    ),
    handler=report,
    schema={
        "type": "object",
        "properties": {
            "days": {"type": "integer", "description": "Window in days (minimum 1).", "default": 7},
        },
        "required": [],
    },
)
