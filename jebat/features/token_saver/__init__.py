"""Juru Cermat — JEBAT's token governor (the Savings Clerk).

Counts every token honestly and spends as few as possible. No fluff, no
stochastic parsing, no invented savings: what it reports is what it measured.

Five levers, each exposed over MCP as a ``juru_cermat_*`` tool:
  1. Cache tracking   — log cache_creation + cache_read tokens separately
  2. Token counting   — tiktoken when available, conservative 5-chars fallback
  3. Pack             — repo files into one budgeted block, signatures only
  4. Squash           — collapse verbose command/tool output before it hits context
  5. Compression      — rolling conversation compression: "30-turn convo, 3 lines"

The compression and packing are lossy by design and say so in their output.
"""

from __future__ import annotations

import os
import re
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SAVER_DATA_DIR = os.path.expanduser("~/.jebat/token_saver")
os.makedirs(SAVER_DATA_DIR, exist_ok=True)

# ── Tokenizer helpers ──────────────────────────────────────────────────────

def count_tokens(text: str, *, model: str = "", provider: str = "") -> int:
    """Count tokens using tiktoken if available, with a tight fallback.
    
    The fallback is 5 chars = 1 token (more conservative than 4:1, 
    avoids overestimating context capacity — RTK style).
    """
    if not text or not text.strip():
        return 0
    
    # Try tiktoken first
    try:
        import tiktoken
        try:
            if model:
                enc = tiktoken.encoding_for_model(model)
                return len(enc.encode(text))
        except KeyError:
            pass
        # Fallback encoder
        try:
            enc = tiktoken.get_encoding("o200k_base")
            return len(enc.encode(text))
        except Exception:
            pass
    except ImportError:
        pass
    
    # Conservative fallback: 5 chars ≈ 1 token
    return max(1, len(text.strip()) // 5)

def estimate_cost(prompt_tokens: int, completion_tokens: int, model: str = "") -> float:
    """Estimate USD cost from token counts.
    
    Falls back to a generic $3/M input, $15/M output (claude-sonnet-4-ish)
    when model is unknown.
    """
    pricing = {
        # OpenAI
        "gpt-4o": (2.50, 10.00),
        "gpt-4o-mini": (0.15, 0.60),
        "o1": (15.00, 60.00),
        "o1-mini": (3.00, 12.00),
        # Anthropic
        "claude-sonnet-4": (3.00, 15.00),
        "claude-sonnet-4-5": (3.00, 15.00),
        "claude-opus-4": (15.00, 75.00),
        "claude-haiku-3.5": (0.80, 4.00),
        # Google
        "gemini-2.5-pro": (1.25, 10.00),
        "gemini-2.5-flash": (0.15, 0.60),
        # Free models — cost is zero
        "kr/claude-sonnet-4.5": (0.0, 0.0),
        "kr/claude-opus-4": (0.0, 0.0),
        "oc/claude-sonnet-4.5": (0.0, 0.0),
        "vtx/gemini-2.5-pro": (0.0, 0.0),
        "llama3": (0.0, 0.0),
        "mistral": (0.0, 0.0),
    }
    input_rate, output_rate = pricing.get(model, (3.00, 15.00))
    return (prompt_tokens / 1_000_000 * input_rate) + (completion_tokens / 1_000_000 * output_rate)


# ── Cache-aware attestation ────────────────────────────────────────────────

def save_cache_attestation(
    session_id: str,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int,
    model: str,
    provider: str = "",
    operation: str = "chat",
) -> dict[str, Any]:
    """Log a token usage event with cache breakdown.
    
    RTK-style: we separate fresh vs cached tokens so you know what
    you actually burned vs what was served from prompt caching.
    """
    fresh_prompt = max(0, prompt_tokens - cached_tokens)
    cost = estimate_cost(prompt_tokens, completion_tokens, model)
    
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id or datetime.now().strftime("%Y%m%d"),
        "model": model,
        "provider": provider or "unknown",
        "operation": operation,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cached_tokens": cached_tokens,
        "fresh_prompt_tokens": fresh_prompt,
        "total_tokens": prompt_tokens + completion_tokens,
        "cost_usd": round(cost, 6),
    }
    
    # Append to daily JSON log
    date_str = datetime.now().strftime("%Y-%m-%d")
    log_path = os.path.join(SAVER_DATA_DIR, f"{date_str}.jsonl")
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    
    return record


def get_daily_log(date_str: str | None = None) -> list[dict[str, Any]]:
    """Read all token saver records for a given day."""
    date_str = date_str or datetime.now().strftime("%Y-%m-%d")
    log_path = os.path.join(SAVER_DATA_DIR, f"{date_str}.jsonl")
    if not os.path.exists(log_path):
        return []
    records: list[dict[str, Any]] = []
    with open(log_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def summarize_savings(days: int = 7) -> dict[str, Any]:
    """Summarize token usage and cache savings.
    
    Returns:
        dict with total/fresh/cached/completion token counts + cost
    """
    total_prompt = total_completion = total_cached = total_fresh = total_cost = 0
    record_count = 0
    
    for i in range(days):
        from datetime import timedelta
        date = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
        for rec in get_daily_log(date):
            total_prompt += rec.get("prompt_tokens", 0)
            total_completion += rec.get("completion_tokens", 0)
            total_cached += rec.get("cached_tokens", 0)
            total_fresh += rec.get("fresh_prompt_tokens", 0)
            total_cost += rec.get("cost_usd", 0)
            record_count += 1
    
    cache_hit_rate = (total_cached / total_prompt * 100) if total_prompt > 0 else 0.0
    cash_saved = estimate_cost(total_cached, 0, "")
    
    return {
        "records": record_count,
        "total_prompt_tokens": total_prompt,
        "total_completion_tokens": total_completion,
        "total_tokens": total_prompt + total_completion,
        "cached_tokens": total_cached,
        "fresh_tokens": total_fresh,
        "cache_hit_rate_pct": round(cache_hit_rate, 1),
        "total_cost_usd": round(total_cost, 4),
        "estimated_cache_savings_usd": round(cash_saved, 4),
    }


# ── RTK-style rolling compression ──────────────────────────────────────────

def compress_conversation(
    messages: list[dict[str, str]],
    *,
    max_prompt_tokens: int = 2000,
    max_recent_turns: int = 3,
    summary_chars: int = 350,
) -> list[dict[str, str]]:
    """Aggressively compress conversation history — caveman style.
    
    Rules:
    - Keep the first message (system prompt)
    - Keep the last N turns verbatim
    - Summarize everything in between to a single terse line
    - Drop any message that doesn't fit the budget
    """
    if not messages:
        return []
    
    # Estimate tokens for each message
    def msg_tokens(m: dict[str, str]) -> int:
        return count_tokens(m.get("content", ""))
    
    # Guard: first message (system)
    result = [messages[0]]
    remaining = max_prompt_tokens - msg_tokens(messages[0])
    
    if remaining <= 0:
        return result  # System prompt alone is over budget — return just it
    
    if len(messages) <= max_recent_turns + 1:
        # Small enough — keep as-is if within budget
        total = sum(msg_tokens(m) for m in messages[1:])
        if total <= remaining:
            return list(messages)
    
    # Keep the last N turns verbatim
    recent_turns = messages[-max_recent_turns:] if len(messages) > 1 else []
    recent_tokens = sum(msg_tokens(m) for m in recent_turns)

    # Everything between first message and recent turns gets summarized
    middle = messages[1:-max_recent_turns] if len(messages) > max_recent_turns + 1 else []

    # Summarize middle messages into one terse line
    if middle:
        roles_seen: set[str] = set()
        summary_parts: list[str] = []
        for m in middle:
            short = (m.get("content", "") or "")[:summary_chars].replace("\n", " ").strip()
            if short:
                role = m.get("role", "user")
                if role not in roles_seen:
                    summary_parts.append(f"[{role}]")
                    roles_seen.add(role)
                summary_parts.append(short[:60])

        if summary_parts:
            summary_line = f"[Conversation compressed — {len(middle)} turns] " + " | ".join(summary_parts[:5])
            if len(summary_line) > summary_chars:
                summary_line = summary_line[:summary_chars - 3] + "..."

            compressed_tokens = count_tokens(summary_line)
            if compressed_tokens + recent_tokens <= remaining:
                result.append({"role": "system", "content": summary_line})
                remaining -= compressed_tokens

    # Add recent turns in chronological order. When the budget runs short the
    # newest turns win, but older recent turns are still kept if they fit: an
    # oversize message is truncated to a fair share of what is left rather
    # than consuming the whole budget and starving the turns before it.
    kept: list[dict[str, str]] = []
    for msg in reversed(recent_turns):
        pending = len(recent_turns) - len(kept)
        t = msg_tokens(msg)
        if t <= remaining:
            kept.append(msg)
            remaining -= t
            continue
        # Truncate this message to its share of the remaining budget so every
        # turn older than it still has room; drop it only if nothing is left.
        share = remaining // pending if pending > 0 else 0
        content = msg.get("content", "")
        if content and share > 0:
            kept.append({**msg, "content": content[:share * 5]})
            remaining -= share
    kept.reverse()
    result.extend(kept)

    return result

# ── Cost-aware model selection ──────────────────────────────────────────────
# Maps profiles to recommended models. cavement = cheap/free, lean = balanced,
# deep = premium. Used by swarm dispatcher to auto-select model per profile.

PROFILE_MODELS: dict[str, str] = {
    "cavement": "kr/claude-sonnet-4.5",
    "lean": "claude-sonnet-4",
    "deep": "claude-sonnet-4",
}

FALLBACK_MODEL = "claude-sonnet-4"

def model_for_profile(profile: str) -> str:
    """Return the recommended model for a given prompt profile.
    
    cavement -> free/cheap tier (kr/*)
    lean     -> balanced paid (sonnet)
    deep     -> premium paid (sonnet/opus)
    """
    return PROFILE_MODELS.get(profile, FALLBACK_MODEL)


def is_cheap_model(provider: str, model: str) -> bool:
    """Check if a model+provider pair is free/cheap tier."""
    free_prefixes = ("kr/", "oc/", "vtx/")
    free_models = ("llama3", "mistral")
    if any(model.startswith(p) for p in free_prefixes):
        return True
    if model in free_models:
        return True
    return False


def format_live_summary() -> str:
    """Format a human-readable live cost summary with cache breakdown.
    
    Reads today's token_saver records and produces a compact terminal-friendly
    report including cache hit rate, estimated savings, and daily burn.
    """
    try:
        summary = summarize_savings(days=1)
    except Exception:
        return "  No cost data available yet. Run `jebat cost --live` after some usage."

    lines = []
    lines.append("  Token Saver - Live Summary")
    lines.append(f"  Records today: {summary['records']}")
    lines.append(f"  Total tokens:  {summary['total_tokens']:,}")
    lines.append(f"  Prompt tokens: {summary['total_prompt_tokens']:,}")
    lines.append(f"  Completion:    {summary['total_completion_tokens']:,}")
    lines.append(f"  Cached tokens: {summary['cached_tokens']:,}")
    if summary['total_prompt_tokens'] > 0:
        lines.append(f"  Cache hit rate: {summary['cache_hit_rate_pct']}%")
    lines.append(f"  Fresh tokens:  {summary['fresh_tokens']:,}")
    lines.append(f"  Burned:        ${summary['total_cost_usd']:.4f}")
    lines.append(f"  Cache savings:  ${summary['estimated_cache_savings_usd']:.4f}")

    # Per-model breakdown
    try:
        from datetime import datetime
        date_str = datetime.now().strftime("%Y-%m-%d")
        records = get_daily_log(date_str)
        model_buckets = {}
        for rec in records:
            m = rec.get("model", "unknown")
            if m not in model_buckets:
                model_buckets[m] = {"prompt": 0, "completion": 0, "cached": 0, "cost": 0.0, "count": 0}
            bucket = model_buckets[m]
            bucket["prompt"] += rec.get("prompt_tokens", 0)
            bucket["completion"] += rec.get("completion_tokens", 0)
            bucket["cached"] += rec.get("cached_tokens", 0)
            bucket["cost"] += rec.get("cost_usd", 0.0)
            bucket["count"] += 1

        if model_buckets:
            lines.append("")
            lines.append("  -- Per-model breakdown --")
            for model_name, b in sorted(model_buckets.items(), key=lambda x: -x[1]["cost"]):
                lines.append(
                    f"  {model_name}: {b['prompt']:,}p / {b['completion']:,}c / "
                    f"${b['cost']:.4f} ({b['count']} calls)"
                )
    except Exception:
        pass

    return "\n".join(lines)


# ── Pack: repo files into one budgeted block ───────────────────────────────

_SIGNATURE_RE = re.compile(
    r"^\s*(?:@\w[\w.]*\s*$|"                       # bare decorator line
    r"(?:from\s+[\w.]+\s+import|import)\s.+|"       # imports
    r"(?:(?:async\s+)?def\s+\w+\s*\([^)]*\)\s*(?:->\s*[^:]+)?\s*:|class\s+\w+[^:]*:)\s*$|"  # def / class headers
    r"#\s*.{0,80})",                               # comments, bounded
    re.MULTILINE,
)


def pack_files(
    paths: list[str],
    *,
    max_tokens: int = 4000,
    signatures_only: bool = False,
) -> dict[str, Any]:
    """Pack files into one block under a token budget (Repomix/Aider style).

    ``signatures_only`` keeps imports, decorators, def/class headers and
    comments, dropping bodies. Loss is reported, never hidden: the result
    states which files were skipped and whether each was thinned or cut.
    """
    blocks: list[str] = []
    used = 0
    packed: list[str] = []
    thinned: list[str] = []
    cut: list[str] = []
    skipped: list[str] = []
    for raw in paths:
        p = Path(raw).expanduser()
        try:
            if not p.is_file():
                skipped.append(raw)
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            skipped.append(raw)
            continue
        full_tokens = count_tokens(text)
        if signatures_only:
            kept_lines = [m.group(0).rstrip() for m in _SIGNATURE_RE.finditer(text)]
            body = "\n".join(kept_lines)
            mode = "signatures"
        else:
            body = text
            mode = "full"
        body_tokens = count_tokens(body)
        header = f"### {raw} ({mode}, {full_tokens} tokens)"
        cost = count_tokens(header) + body_tokens + 2
        if used + cost > max_tokens:
            (cut if mode == "full" else thinned).append(raw)
            continue
        blocks.append(f"{header}\n{body}\n")
        used += cost
        packed.append(raw)
    return {
        "content": "".join(blocks),
        "tokens": used,
        "packed": packed,
        "cut": cut,
        "thinned": thinned,
        "skipped": skipped,
        "lossy": bool(cut or thinned or skipped or signatures_only),
    }


def squash_output(text: str, *, max_lines: int = 200, max_line_chars: int = 400) -> dict[str, Any]:
    """Collapse verbose command/tool output before it reaches context.

    Deterministic, no model call: bound every line, run-length repeated
    lines, squeeze blank runs, then keep head and tail with an explicit
    elision marker. The marker always states how many lines were dropped so
    the caller never mistakes a squashed result for the full one.
    """
    if not text:
        return {"content": "", "lines_in": 0, "lines_out": 0, "elided": 0, "lossy": False}
    lines_in = text.splitlines()
    trailing_newline = text.endswith("\n")
    worked: list[str] = []
    prev: str | None = None
    run = 0
    for line in lines_in:
        if len(line) > max_line_chars:
            line = line[:max_line_chars] + f" …(+{len(line) - max_line_chars} chars)"
        if line == prev:
            run += 1
            continue
        if run >= 3:
            worked.append(f"  … repeated {run} more time{'s' if run != 1 else ''}")
        worked.append(line)
        prev = line
        run = 0
    if run >= 3:
        worked.append(f"  … repeated {run} more time{'s' if run != 1 else ''}")

    # squeeze runs of 2+ blank lines down to one
    squeezed: list[str] = []
    for line in worked:
        if line.strip() == "" and squeezed and squeezed[-1].strip() == "":
            continue
        squeezed.append(line)
    worked = squeezed

    if len(worked) <= max_lines:
        out = worked
        elided = 0
    else:
        head = max_lines // 2
        tail = max_lines - head
        elided = len(worked) - max_lines
        out = worked[:head] + [f"… {elided} lines elided ({len(worked)} total) …"] + worked[-tail:]
    content = "\n".join(out) + ("\n" if trailing_newline and elided == 0 else "")
    return {
        "content": content,
        "lines_in": len(lines_in),
        "lines_out": len(out),
        "elided": elided,
        "lossy": content != text,
    }
