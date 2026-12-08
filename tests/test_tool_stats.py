"""Harness² Phase 4 tests — MCP tool guidance from ledger correlation.

Seeded ledgers (no LLM, no MCP): correlate joins tool rows to
run.verdict rows by run_id; winning subsets exclude failing tools;
promotion writes TOOLS.md; executor role prompts receive the guidance.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness import tool_stats  # noqa: E402

ROOT = Path(tempfile.mkdtemp(prefix="p4-test-"))
LEDGER = ROOT / "ledger.ndjson"


def _seed(rows: list[dict]) -> None:
    LEDGER.write_text("\n".join(json.dumps(r) for r in rows))


def _tool(run, tool, domain="dom-x"):
    return {"action": f"tool.{tool}", "actor": "mcp",
            "metadata": {"run_id": run, "domain": domain}}


def _verdict(run, verdict, domain="dom-x"):
    return {"action": "run.verdict", "actor": "Bendahara",
            "metadata": {"run_id": run, "verdict": verdict, "domain": domain}}


def test_correlate_joins_verdicts():
    _seed([
        _verdict("r1", "PASS"), _verdict("r2", "FAIL"),
        _tool("r1", "wiki_read"), _tool("r1", "wiki_read"),
        _tool("r2", "pentest_scan"),
    ])
    stats = tool_stats.correlate(LEDGER)
    d = stats["dom-x"]
    assert d["wiki_read"] == {"calls": 2, "passes": 2}
    assert d["pentest_scan"] == {"calls": 1, "passes": 0}


def test_winning_subset_excludes_losers():
    _seed([_verdict(f"r{i}", "PASS") for i in range(4)]
          + [_verdict("rf", "FAIL")]
          + [_tool(f"r{i}", "good") for i in range(4)]
          + [_tool("rf", "bad") for _ in range(5)])
    stats = tool_stats.correlate(LEDGER)
    subset = tool_stats.winning_subset(stats["dom-x"], min_calls=3)
    assert "good" in subset and "bad" not in subset


def test_budget_is_not_a_pass():
    _seed([_verdict("rb", "BUDGET"), _tool("rb", "t1"),
           _verdict("ra", "ADVISORY"), _tool("ra", "t2")])
    stats = tool_stats.correlate(LEDGER)
    assert stats["dom-x"]["t1"]["passes"] == 0
    assert stats["dom-x"]["t2"]["passes"] == 1  # ADVISORY counts


def test_promote_and_guidance_roundtrip():
    mem = ROOT / "memory"
    rec = tool_stats.promote(mem, "dom-x", ["a", "b"], "test")
    assert rec and Path(rec["path"]).exists()
    g = tool_stats.guidance(mem, "dom-x")
    assert "a" in g and "b" in g and "TOOLS THAT DECIDED" in g


def test_no_guidance_below_min_calls():
    _seed([_verdict("r1", "PASS"), _tool("r1", "solo")])
    stats = tool_stats.correlate(LEDGER)
    assert tool_stats.winning_subset(stats["dom-x"], min_calls=3) == []


def test_pre_phase4_rows_ignored():
    # tool rows without domain metadata: no signal, no crash
    _seed([{"action": "tool.old", "actor": "mcp",
            "metadata": {"run_id": "r0"}}])
    assert tool_stats.correlate(LEDGER) == {}


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    sys.exit(1 if failures else 0)
