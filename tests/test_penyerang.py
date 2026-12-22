"""Harness² Phase 2 tests — Penyerang propose/probe/contrast.

Stub LLM drives the whole loop offline: a mission that fails the same
gate twice must trigger the Penyerang edit, the probe must apply it
run-scoped, and the third iteration must run under the edited gate.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness.engine import Engine  # noqa: E402

ROOT = Path(tempfile.mkdtemp(prefix="phase2-test-"))


class ScriptedLLM:
    """Role-aware stub: Panglima plans, executor answers, Hakim fails
    gates twice then Penyerang proposes a gate edit, iteration 3
    passes under the edited gate."""

    def __init__(self):
        self.calls = 0

    def chat(self, system, user, temperature=0.2, max_tokens=600,
             history=None, timeout=None):
        self.calls += 1
        if "Panglima" in system:
            return {"text": "1. Answer the question directly.",
                    "tokens": 10}
        if "Penyerang" in system:
            return {"text": '{"component": "gate", "target": "has_answer", '
                            '"change": {"type": "contains", "value": "ANSWER:"}, '
                            '"reason": "gate demanded shape the output cannot produce"}',
                    "tokens": 10}
        if "Hakim" in system or "evaluator" in system.lower():
            # gate verdicts flow through check_gate, not here
            return {"text": '{"passed": true}', "tokens": 5}
        if "Jurutulis" in system:
            return {"text": "Final: the mission completed.", "tokens": 10}
        if "Mimpi" in system:
            return {"text": "lesson", "tokens": 5}
        # executor roles (Pawang/Hulubalang)
        return {"text": "ANSWER: forty-two", "tokens": 10}


def _workspace(gates):
    # A fresh root per test: the engine's ledger is append-only, so a shared
    # root carried an earlier test's harness.propose into the next one.
    global ROOT
    ROOT = Path(tempfile.mkdtemp(prefix="phase2-test-"))
    (ROOT / "state").mkdir(parents=True, exist_ok=True)
    (ROOT / "reports").mkdir(parents=True, exist_ok=True)
    (ROOT / "memory" / "L2").mkdir(parents=True, exist_ok=True)
    (ROOT / "mission.md").write_text("# Mission\n\ntest\n")
    (ROOT / "eval_criteria.json").write_text(
        __import__("json").dumps({"gates": gates, "circuit_breaker": 5}))


def test_penyerang_edits_gate_on_repeated_fail():
    # impossible gate: output can never contain XXY-ZZY
    _workspace([{"name": "has_answer", "type": "contains", "value": "XXY-ZZY"}])
    eng = Engine(root=ROOT, llm=ScriptedLLM())
    out = eng.run(task="Answer the ultimate question", max_iterations=3,
                  initiator="person")
    # run completes; the third iteration ran under the EDITED gate
    # (contains ANSWER:) which the stub executor satisfies
    assert out["verdict"] == "PASS", (out["verdict"], out.get("gates"))
    # the harness edit landed in the ledger as Penyerang evidence
    rows = [__import__("json").loads(l)
            for l in open(eng.ledger.path)]
    proposals = [r for r in rows if r["action"] == "harness.propose"]
    assert proposals and proposals[0]["actor"] == "Penyerang"
    # the workspace criteria file was NOT modified (run-scoped only)
    import json as _json
    crit = _json.loads((ROOT / "eval_criteria.json").read_text())
    assert crit["gates"][0]["value"] == "XXY-ZZY", "probe leaked to disk!"


def test_no_penyerang_when_gates_pass():
    _workspace([])
    eng = Engine(root=ROOT, llm=ScriptedLLM())
    out = eng.run(task="quick", max_iterations=1)
    rows = [__import__("json").loads(l) for l in open(eng.ledger.path)]
    assert not [r for r in rows if r["action"] == "harness.propose"]


def test_penyerang_rejects_malformed_edit():
    _workspace([{"name": "g1", "type": "contains", "value": "never"}])

    class BrokenLLM(ScriptedLLM):
        def chat(self, *a, **k):
            if "Penyerang" in a[0]:
                return {"text": "not json at all", "tokens": 5}
            return super().chat(*a, **k)

    eng = Engine(root=ROOT, llm=BrokenLLM())
    out = eng.run(task="t", max_iterations=3)
    # no valid edit -> loop continues unchanged -> FAIL verdict, no crash
    assert out["verdict"] in ("FAIL", "BUDGET")


def test_penyerang_role_edit_is_run_scoped():
    """A role edit must live on the engine, not the global ROLES table."""
    _workspace([{"name": "g1", "type": "contains", "value": "never"}])

    class RoleEditLLM(ScriptedLLM):
        def chat(self, system, user, *a, **k):
            if "Penyerang" in system:
                return {"text": '{"component": "role", "target": "hulubalang", '
                                '"change": "You are Hulubalang, edited."}',
                        "tokens": 5}
            return super().chat(system, user, *a, **k)

    from jebat.harness.roles import ROLES
    before = ROLES["hulubalang"]["system"]
    eng = Engine(root=ROOT, llm=RoleEditLLM())
    eng.run(task="t", max_iterations=3)
    assert eng.role_overrides.get("hulubalang") == "You are Hulubalang, edited."
    assert ROLES["hulubalang"]["system"] == before, "probe leaked into global ROLES!"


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
