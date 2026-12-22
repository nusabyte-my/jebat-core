"""findings_source: pentest evidence feeding the harness structured gates.

- _load_findings reads a list, a tool spec, and fails closed.
- A run with findings_source judges the real findings and records the load
  in the hash-chained ledger.
- A failed source leaves findings None: the gate FAILS, with the error in
  its reason, never a silent pass.

Run: python -m pytest tests/test_harness_findings_source.py -q
"""

import json
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness.engine import Engine, _load_findings  # noqa: E402

pytestmark = pytest.mark.unit

ROOT = Path(tempfile.mkdtemp(prefix="findings-source-"))


class PlainLLM:
    def chat(self, system, user, temperature=0.2, max_tokens=600, history=None, timeout=None):
        return {"text": "analysis done", "tokens": 5}


def _workspace(criteria):
    (ROOT / "state").mkdir(parents=True, exist_ok=True)
    (ROOT / "reports").mkdir(parents=True, exist_ok=True)
    (ROOT / "mission.md").write_text("# Mission\n\ntest\n")
    (ROOT / "eval_criteria.json").write_text(json.dumps(criteria))


def test_load_findings_from_list():
    findings, err = _load_findings([{"rule": "X", "severity": "low"}])
    assert findings == [{"rule": "X", "severity": "low"}] and err == ""


def test_load_findings_from_tool(monkeypatch):
    from jebat.features.pentest import pentest_tools

    async def fake_tool(path="."):
        return {"path": path, "ran": True, "findings": 2,
                "items": [{"rule": "B602", "severity": "medium"},
                          {"rule": "generic-api-key", "severity": "high"}]}

    monkeypatch.setattr(pentest_tools, "pentest_git_secrets", fake_tool)
    findings, err = _load_findings({"tool": "pentest_git_secrets", "args": {"path": "."}})
    assert err == "" and [f["rule"] for f in findings] == ["B602", "generic-api-key"]


def test_load_findings_fails_closed(monkeypatch):
    from jebat.features.pentest import pentest_tools

    assert _load_findings({"tool": "nope"}) [0] is None
    assert _load_findings("garbage")[0] is None

    async def boom(**kw):
        raise RuntimeError("scanner crashed")

    monkeypatch.setattr(pentest_tools, "pentest_secrets", boom)
    findings, err = _load_findings({"tool": "pentest_secrets"})
    assert findings is None and "scanner crashed" in err

    async def error_dict(**kw):
        return {"error": "not a directory"}

    monkeypatch.setattr(pentest_tools, "pentest_secrets", error_dict)
    findings, err = _load_findings({"tool": "pentest_secrets"})
    assert findings is None and "not a directory" in err


def test_run_judges_findings_and_records_the_load():
    # Each run needs its own ledger: append-only, and one chain per workspace.
    _workspace({
        "findings_source": [{"rule": "B602", "severity": "medium"}],
        "gates": [
            {"name": "sev", "type": "findings_max_severity", "severity": "high"},
            {"name": "no-shell", "type": "findings_absent", "field": "rule", "pattern": "B6*"},
        ],
    })
    out = Engine(root=ROOT, llm=PlainLLM()).run(task="t", max_iterations=1, initiator="person")
    gates = {g["name"]: g for g in out["gates"]}
    assert gates["sev"]["passed"] is True          # medium <= high
    # B602 matches B6*, so the absent-gate must fail on real evidence.
    assert gates["no-shell"]["passed"] is False
    # The load itself is recorded (hashed) in the ledger.
    assert '"findings.load"' in (ROOT / "state" / "ledger.ndjson").read_text()


def test_failed_source_fails_the_gate_with_the_error():
    _workspace({
        "findings_source": {"tool": "pentest_secrets", "args": {"path": "/nonexistent/xyz"}},
        "gates": [{"name": "sev", "type": "findings_max_severity", "severity": "critical"}],
    })
    out = Engine(root=ROOT, llm=PlainLLM()).run(task="t", max_iterations=1, initiator="person")
    gate = out["gates"][0]
    assert gate["passed"] is False
    assert "no findings supplied" in gate["reason"]
    assert "not a directory" in gate["reason"]  # the real cause, not just "no findings"
