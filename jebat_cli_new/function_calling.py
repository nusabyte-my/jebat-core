"""Native function calling: shared wire-format helpers.

JEBAT's agent loop used to ask the model to emit tool calls as text and
regex-parse them back. These helpers let adapters use each API's native
tool format instead:

    openai_messages()/openai_tools()      OpenAI-compatible chat APIs
    anthropic_messages()/anthropic_tools()  Anthropic Messages API
    openai_tool_calls()/anthropic_tool_calls()  parse the response back

A message is a plain dict:
    {"role": "system"|"user"|"assistant"|"tool", "content": str,
     "tool_calls": [ToolCall], "tool_call_id": str}
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from jebat_cli_new.models import ToolCall

SYSTEM_ROLES = ("system",)


# ── OpenAI-compatible dialect ─────────────────────────────────────────────
def openai_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for m in messages:
        role = m.get("role", "user")
        if role == "tool":
            out.append({"role": "tool", "tool_call_id": m.get("tool_call_id", ""),
                        "content": str(m.get("content", ""))})
        elif role == "assistant" and m.get("tool_calls"):
            out.append({
                "role": "assistant",
                "content": m.get("content") or None,
                "tool_calls": [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.name,
                                  "arguments": json.dumps(tc.args, ensure_ascii=False)}}
                    for tc in m["tool_calls"]
                ],
            })
        else:
            out.append({"role": role, "content": str(m.get("content", ""))})
    return out


def openai_tools(schemas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Our tool schemas are already JSON Schema; wrap them as functions."""
    return [{"type": "function",
             "function": {"name": s["name"], "description": s.get("description", ""),
                          "parameters": s.get("parameters") or {"type": "object", "properties": {}}}}
            for s in schemas if s.get("name")]


def openai_tool_calls(raw_message: Dict[str, Any]) -> List[ToolCall]:
    calls = []
    for i, tc in enumerate(raw_message.get("tool_calls") or []):
        fn = tc.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {}
        calls.append(ToolCall(id=tc.get("id") or f"call_{i}",
                              name=fn.get("name", ""),
                              args=args if isinstance(args, dict) else {}))
    return calls


# ── Anthropic Messages dialect ───────────────────────────────────────────
def anthropic_messages(messages: List[Dict[str, Any]]):
    """Return (system_text, messages) in Anthropic's shape.

    Tool results travel as user messages carrying tool_result blocks, and
    assistant tool calls as tool_use blocks.
    """
    system_parts, out = [], []
    for m in messages:
        role = m.get("role", "user")
        if role in SYSTEM_ROLES:
            if m.get("content"):
                system_parts.append(str(m["content"]))
            continue
        if role == "tool":
            out.append({"role": "user", "content": [{
                "type": "tool_result",
                "tool_use_id": m.get("tool_call_id", ""),
                "content": str(m.get("content", "")),
            }]})
            continue
        if role == "assistant" and m.get("tool_calls"):
            blocks = []
            if m.get("content"):
                blocks.append({"type": "text", "text": str(m["content"])})
            blocks += [{"type": "tool_use", "id": tc.id, "name": tc.name,
                        "input": tc.args} for tc in m["tool_calls"]]
            out.append({"role": "assistant", "content": blocks})
            continue
        out.append({"role": role, "content": str(m.get("content", ""))})
    return "\n\n".join(system_parts), out


def anthropic_tools(schemas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"name": s["name"], "description": s.get("description", ""),
             "input_schema": s.get("parameters") or {"type": "object", "properties": {}}}
            for s in schemas if s.get("name")]


def anthropic_tool_calls(content: List[Dict[str, Any]]) -> List[ToolCall]:
    return [ToolCall(id=b.get("id") or f"toolu_{i}", name=b.get("name", ""),
                     args=b.get("input") or {})
            for i, b in enumerate(content or []) if b.get("type") == "tool_use"]


# ── Usage ────────────────────────────────────────────────────────────────
def openai_usage(usage: Dict[str, Any]) -> int:
    return int((usage or {}).get("total_tokens") or
               (int((usage or {}).get("prompt_tokens") or 0) +
                int((usage or {}).get("completion_tokens") or 0)))


def anthropic_usage(usage: Dict[str, Any]) -> int:
    usage = usage or {}
    return int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
