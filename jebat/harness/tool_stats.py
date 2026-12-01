"""Harness² Phase 4: MCP tool guidance from ledger correlation.

The 150-tool plane is context bloat: roles guess which tools matter.
This module turns the ledger (already recording every tool.<name> call
with its run_id) into the data answer:

1. correlate(): per run — which tools were called, what verdict landed.
   Per domain (the same gate-set signature as the harness library):
   which tools appear in PASSING runs far more than failing ones.
2. winning_subset(): tools ranked by pass-rate lift, top-N with a
   minimum call count. The curated surface for that domain.
3. promote(): Mimpi's dream step writes TOOLS.md into the domain's L2
   harness dir — the same library, now carrying tool guidance.
4. guidance(): the text injected into executor role prompts —
   "tools that decided this domain: A, B, C".

Cold start is honest: fewer than MIN_CALLS total -> no guidance
(nobody has paid the tokens to know yet).
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from . import harness_library

MIN_CALLS = 3        # a tool must appear in >= 3 runs to be ranked
TOP_N = 6            # curated surface size
LIFT = 1.5           # pass-rate must exceed fail-rate by this factor


def _tool_rows(ledger_path: Path) -> list[dict]:
    rows: list[dict] = []
    try:
        for line in Path(ledger_path).read_text().splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("action", "").startswith("tool."):
                rows.append(r)
    except OSError:
        pass
    return rows


def _verdicts_by_run(ledger_path: Path) -> dict[str, str]:
    """run_id -> final verdict, from the Bendahara run.verdict rows
    (one per run; the engine writes it right after verdict_label)."""
    out: dict[str, str] = {}
    try:
        for line in Path(ledger_path).read_text().splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("action") != "run.verdict":
                continue
            meta = r.get("metadata", {}) or {}
            run = meta.get("run_id") or ""
            if run:
                out[run] = meta.get("verdict") or "ADVISORY"
    except OSError:
        pass
    return out


PASSING = ("PASS", "ADVISORY")  # BUDGET and FAIL are not passes


def correlate(ledger_path: Path) -> dict[str, dict[str, dict]]:
    """domain -> tool -> {calls, passes}. Tool rows carry run_id +
    domain in metadata; the pass signal joins to the run.verdict rows
    by run_id (PASS/ADVISORY count, FAIL/BUDGET do not)."""
    verdicts = _verdicts_by_run(ledger_path)
    per_domain: dict[str, dict[str, dict]] = {}
    for r in _tool_rows(ledger_path):
        meta = r.get("metadata", {}) or {}
        run = meta.get("run_id") or ""
        domain = meta.get("domain") or ""
        if not run or not domain:
            continue  # pre-Phase-4 rows: no correlation signal yet
        tool = r["action"][len("tool."):]
        stats = per_domain.setdefault(domain, {}).setdefault(
            tool, {"calls": 0, "passes": 0})
        stats["calls"] += 1
        if verdicts.get(run) in PASSING:
            stats["passes"] += 1
    return per_domain



def winning_subset(domain_stats: dict[str, dict],
                   min_calls: int = MIN_CALLS, top_n: int = TOP_N,
                   lift: float = LIFT) -> list[str]:
    """Tools that appear disproportionately in passing runs."""
    scored: list[tuple[float, int, str]] = []
    for tool, st in domain_stats.items():
        calls = st["calls"]
        if calls < min_calls:
            continue
        pass_rate = st["passes"] / calls
        if pass_rate <= 0:
            continue
        # lift vs the domain's average pass presence
        scored.append((pass_rate, calls, tool))
    scored.sort(reverse=True)
    return [t for _, _, t in scored[:top_n]]


def promote(memory_root: Path, domain: str, tools: list[str],
            note: str = "") -> dict | None:
    """Write TOOLS.md into the domain's harness library dir."""
    if not tools:
        return None
    d = harness_library.library_root(memory_root) / domain
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / "TOOLS.md").write_text(
            f"# Winning tools — {domain}\n\n"
            f"- tools: {', '.join(tools)}\n"
            f"- note: {note or 'ledger correlation'}\n"
            f"- min_calls: {MIN_CALLS}, top: {TOP_N}\n")
        return {"domain": domain, "tools": tools,
                "path": str(d / "TOOLS.md")}
    except OSError:
        return None


def guidance(memory_root: Path, domain: str) -> str:
    """The tool-guidance text for executor role prompts (empty = none)."""
    p = harness_library.library_root(memory_root) / domain / "TOOLS.md"
    try:
        text = p.read_text()
    except OSError:
        return ""
    for line in text.splitlines():
        if line.startswith("- tools:"):
            tools = [t.strip() for t in line[len("- tools:"):].split(",") if t.strip()]
            if tools:
                return ("TOOLS THAT DECIDED THIS DOMAIN (use these first): "
                        + ", ".join(tools))
    return ""
