"""Tool-enabled chat for Hang Tuah: a bounded single round behind the persona.

The persona has no hands by default. When the round-1 call returns a
tool JSON line (and only then), we execute exactly one tool and let the
persona answer with the result in round 2. Failures degrade to a direct
answer — tools never silence the chat.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TOOLS = ("memory_recall", "search_web", "web_extract", "skill")

DECISION_SUFFIX = (
    "\n\nTOOLS (use only when you genuinely lack the fact): if you need "
    "remembered context, the live web, or a skill's instructions, reply "
    "with ONLY one JSON line, no other text: "
    '{"tool": "memory_recall" | "search_web" | "web_extract" | "skill", '
    '"arg": "the query, URL, or skill name"}. '
    "If the user asks for real work (verify/build/analyze/monitor…), reply "
    'with ONLY: {"escalate": "the task in their words"}. '
    "Otherwise answer directly in character."
)


def parse_decision(text: str) -> dict | None:
    """First {...} block that parses, else None (= direct answer)."""
    m = re.search(r"\{.*\}", (text or "").strip(), re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except (ValueError, TypeError):
        return None
    return d if isinstance(d, dict) else None


def _result_text(res) -> str:
    if isinstance(res, dict):
        if res.get("error"):
            raise RuntimeError(str(res["error"])[:200])
        for k in ("text", "result", "content", "output"):
            v = res.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()[:1500]
        return json.dumps(res)[:1500]
    return str(res)[:1500]


def run_tool(engine, name: str, arg: str) -> str:
    """Execute one chat tool. Raises on failure (caller degrades)."""
    arg = (arg or "").strip()
    if name == "memory_recall":
        parts = []
        try:
            res = engine.mcp.call_tool(
                "memory_search", {"query": arg}, confirmed=False,
                initiator="channel", run_id="chat")
            sem = _result_text(res)
            if sem and '"count":0' not in sem.replace(" ", ""):
                parts.append("Semantic memory:\n" + sem)
        except Exception:
            pass  # semantic index may be empty; raw dump below covers it
        l1 = engine.memory.read_l1() or ""
        l3 = engine.memory.read_l3(tail=1500) or ""
        parts.append("MEMORY (L1 index):\n" + (l1 or "(empty)")
                     + "\n\nRecent lessons (L3):\n" + (l3 or "(none)"))
        out = "\n\n".join(parts)
        engine.ledger.record(
            "Warkah", "chat.tool", {"tool": name, "len": len(arg)},
            {"len": len(out)}, metadata={"initiator": "channel"})
        return out
    if name in ("search_web", "web_extract"):
        key = "query" if name == "search_web" else "url"
        res = engine.mcp.call_tool(name, {key: arg}, confirmed=False,
                                   initiator="channel", run_id="chat")
        return _result_text(res)
    if name == "skill":
        safe = re.fullmatch(r"[a-z0-9][a-z0-9\-]{1,48}", arg or "")
        if not safe:
            raise RuntimeError(f"unknown skill: {arg!r:.60}")
        roots = [Path(__file__).resolve().parent.parent.parent
                 / "skills" / arg / "SKILL.md"]
        for cand in roots:
            if cand.is_file():
                return cand.read_text(encoding="utf-8")[:3000]
        raise RuntimeError(f"unknown skill: {arg}")
    raise RuntimeError(f"unknown tool: {name}")
