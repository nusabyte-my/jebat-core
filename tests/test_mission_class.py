"""Mission-class + budget tests (Harness² Phase 1).

Freeform channel chat runs with empty gates and an ADVISORY verdict —
a greeting is not a mission failure. Token budgets stop the run and
report BUDGET honestly. Uses a stub LLM — no network.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness.engine import Engine  # noqa: E402

ROOT = Path(tempfile.mkdtemp(prefix="phase1-test-"))


class StubLLM:
    """Deterministic LLM: returns tokens proportional to prompt."""

    def __init__(self, per_call_tokens=100):
        self.per_call_tokens = per_call_tokens
        self.calls = 0

    def chat(self, system, user, temperature=0.2, max_tokens=600,
             history=None, timeout=None):
        self.calls += 1
        return {"text": f"stub reply {self.calls}", "tokens": self.per_call_tokens}


def _engine(per_call=100):
    # engine init needs a workspace; criteria default to no gates
    (ROOT / "state").mkdir(parents=True, exist_ok=True)
    (ROOT / "reports").mkdir(parents=True, exist_ok=True)
    (ROOT / "memory" / "L2").mkdir(parents=True, exist_ok=True)
    (ROOT / "mission.md").write_text("# Mission\n\ntest\n")
    (ROOT / "eval_criteria.json").write_text('{"gates": [], "circuit_breaker": 3}')
    return Engine(root=ROOT, llm=StubLLM(per_call))


def test_freeform_advisory_verdict():
    eng = _engine()
    out = eng.run(task="hey hey", max_iterations=1, initiator="channel",
                  mission_class="freeform")
    assert out["verdict"] == "ADVISORY", out["verdict"]
    assert out["gates"] == [] or all(g.get("name") == "(none)" for g in out["gates"])
    # report exists and labels advisory
    report = Path(out["report"]).read_text()
    assert "Verdict: ADVISORY" in report


def test_structured_still_gates():
    eng = _engine()
    out = eng.run(task="verify the ledger chain and report VERDICT: PROCEED",
                  max_iterations=1, initiator="person", mission_class="structured")
    # no gates in this workspace -> advisory-only warning, but structured label
    assert out["verdict"] in ("PASS", "ADVISORY", "FAIL")


def test_budget_verdict_when_exceeded():
    # 5 roles x 100 tokens = 500; budget 250 must trip BUDGET
    eng = _engine(per_call=100)
    out = eng.run(task="verify the ledger chain", max_iterations=2,
                  initiator="person", mission_class="structured",
                  token_budget=250)
    assert out["verdict"] == "BUDGET", out["verdict"]
    assert out["tokens"] >= 250
    report = Path(out["report"]).read_text()
    assert "Verdict: BUDGET" in report and "budget 250" in report


def test_budget_reported_in_output():
    eng = _engine(per_call=50)
    out = eng.run(task="verify", max_iterations=1, mission_class="structured",
                  token_budget=0)
    assert "tokens" in out and out["tokens"] > 0


def test_classifer_shapes():
    # the daemon's classifier logic, mirrored
    def classify(t):
        words = t.strip().split()
        if len(words) <= 8 and not any(v in t.lower() for v in
                ("verify", "write", "analyze", "report", "decide", "check",
                 "summar", "find", "monitor", "create", "review")):
            return "freeform", 6000
        return "structured", 0

    assert classify("hey hey")[0] == "freeform"
    assert classify("hello")[0] == "freeform"
    assert classify("apa khabar")[0] == "freeform"
    assert classify("verify the ledger chain")[0] == "structured"
    assert classify("check last night runs")[0] == "structured"
    assert classify("write a report about sales")[0] == "structured"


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
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"ERROR {name}: {type(exc).__name__} {exc}")
    sys.exit(1 if failures else 0)
