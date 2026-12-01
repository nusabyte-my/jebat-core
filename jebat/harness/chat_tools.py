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

TOOLS = ("memory_recall", "search_web", "web_extract", "skill", "canon", "outbox")

DECISION_SUFFIX = (
    "\n\nTOOLS (use only when you genuinely lack the fact): if you need "
    "remembered context, the live web, a skill's instructions, or the Alam "
    "Melayu canon, reply with ONLY one JSON line, no other text: "
    '{"tool": "memory_recall" | "search_web" | "web_extract" | "skill" | "canon" | "outbox", '
    '"arg": "the query, URL, skill name, canon words, or agent codename"}. '
    "If the user asks for real work (verify/build/analyze/monitor…), reply "
    'with ONLY: {"escalate": "the task in their words"}. '
    "EXCEPTION: if the task names your officers or clearly belongs to their "
    "domains, never escalate to a lone mission — use confer and/or dispatch "
    "instead. Your officers do the domain work; missions are only for work "
    "no officer owns."
    "ORCHESTRATION (standing orders): when the request names one of your "
    "officers, or clearly belongs to one domain — security Hang Lekiu, "
    "pentest Hang Jebat, web/SEO Walinong Sari, build/deploy Hang Lekir, "
    "copy Cik Siti Wan Kembang, data Bentara — do NOT answer from your own "
    "deck: confer (quick counsel, max 3) for opinions, dispatch (bus task) "
    "for real work. Direct answers are for greetings, canon, and your own "
    "seas only."
    "If quick opinions from named specialists would help, reply with ONLY: "
    '{"confer": [{"agent": "Hang Lekiu", "task": "assess the security"}]} '
    "(max 3 — use each officer's EXACT codename from your FLEET roster). "
    "If REAL agents must act (their queues, their tools, async), reply with "
    'ONLY: {"dispatch": {"agent": "Hang Lekir", "brief": "a specific action"}}. '
    "Otherwise answer directly in character."
)


def parse_decision(text: str) -> dict | None:
    """First balanced {...} block that parses, else None (= direct answer).
    Brace counting (string-aware) handles nested objects like dispatch —
    a flat regex cannot, and greedy matches swallow trailing prose."""
    s = (text or "").strip()
    start = s.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    d = json.loads(s[start:i + 1])
                except ValueError:
                    return None
                return d if isinstance(d, dict) else None
    return None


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


def canon_search(arg: str) -> str:
    """Keyword search over the bundled Alam Melayu canon (peribahasa,
    sejarah). Keeper-supplied texts only — nothing invented."""
    import re as _re
    words = [w.lower() for w in _re.findall(r"[a-zA-Z']{3,}", arg or "")]
    if not words:
        raise RuntimeError("canon needs a query word")
    canon_dir = Path(__file__).resolve().parent / "personas" / "canon"
    hits: list[str] = []
    for cand in sorted(canon_dir.glob("*.md")):
        if cand.name in ("SOURCES.md", "README.md"):
            continue
        try:
            lines = cand.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        matched = [ln.strip() for ln in lines
                   if ln.strip() and not ln.startswith("#")
                   and any(w in ln.lower() for w in words)]
        if matched:
            hits.append(cand.stem.upper() + ":\n" + "\n".join(matched[:6]))
    if not hits:
        raise RuntimeError(f"canon holds nothing on {arg!r:.60}")
    return "\n\n".join(hits)[:2000]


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
    if name == "canon":
        out = canon_search(arg)
        engine.ledger.record(
            "Warkah", "chat.tool", {"tool": name, "len": len(arg)},
            {"len": len(out)}, metadata={"initiator": "channel"})
        return out
    if name == "outbox":
        from . import orchestrate as _orc
        res = _orc.read_outbox(arg)
        if not res["answers"]:
            out = res["note"]
        else:
            parts = [f"From {res['codename']} ({a['file']}):\n{a['content']}"
                     for a in res["answers"][:2]]
            out = "\n\n".join(parts)
        engine.ledger.record(
            "Warkah", "chat.tool", {"tool": name, "len": len(arg)},
            {"len": len(out)}, metadata={"initiator": "channel"})
        return out
    raise RuntimeError(f"unknown tool: {name}")
