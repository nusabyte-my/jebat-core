"""Harness² Phase 3 tests — L2 harness library round-trip.

Write side: a run with a Penyerang edit that PASSES records the diff
in memory/L2/harnesses/<domain>/ + EXPERIENCE.md.
Read side: the next run with the SAME gate-set pre-applies the adopted
diff (passes without re-failing); a different gate-set is untouched.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness import harness_library  # noqa: E402
from jebat.harness.engine import Engine  # noqa: E402

ROOT = Path(tempfile.mkdtemp(prefix="phase3-test-"))


class GateEditLLM:
    """Run 1: executor output fails gate 'g1' (needs XXY) twice ->
    Penyerang edits it -> PASS. Library written.
    Run 2 with the same criteria: pre-applied edit should make the
    first iteration pass."""

    def __init__(self):
        self.calls = 0

    def chat(self, system, user, temperature=0.2, max_tokens=600,
             history=None, timeout=None):
        self.calls += 1
        if "Panglima" in system:
            return {"text": "1. Answer directly.", "tokens": 10}
        if "Penyerang" in system:
            return {"text": '{"component": "gate", "target": "g1", '
                            '"change": {"type": "contains", "value": "OK"}, '
                            '"reason": "shape mismatch"}',
                    "tokens": 10}
        if "Mimpi" in system:
            return {"text": "edits fix gate/output shape mismatches", "tokens": 5}
        if "Jurutulis" in system:
            return {"text": "done", "tokens": 5}
        return {"text": "OK result", "tokens": 10}


def _workspace(gates):
    (ROOT / "state").mkdir(parents=True, exist_ok=True)
    (ROOT / "reports").mkdir(parents=True, exist_ok=True)
    (ROOT / "memory" / "L2").mkdir(parents=True, exist_ok=True)
    (ROOT / "mission.md").write_text("# Mission\n\ntest\n")
    (ROOT / "eval_criteria.json").write_text(
        json.dumps({"gates": gates, "circuit_breaker": 5}))


def test_write_and_read_roundtrip():
    crit = [{"name": "g1", "type": "contains", "value": "XXY"}]
    _workspace(crit)
    eng = Engine(root=ROOT, llm=GateEditLLM())
    out = eng.run(task="t", max_iterations=3, initiator="person")
    assert out["verdict"] == "PASS", out["verdict"]

    # Library written under the FULL gate-set domain
    domain = harness_library.domain_key(["g1"])
    lib_root = harness_library.library_root(ROOT / "memory")
    harness_file = lib_root / domain / "harnesses"
    entries = list(harness_file.glob("*/HARNESS.json"))
    assert entries, "no HARNESS.json written"
    exp = (lib_root / domain / "EXPERIENCE.md").read_text()
    assert "lesson" in exp and domain.split("-")[0] in exp or "g1" in exp

    # Read side: retrieve returns the adopted edit
    prior = harness_library.retrieve(ROOT / "memory", domain)
    assert prior and prior["component"] == "gate"
    assert prior["change"]["value"] == "OK"


def test_preapply_on_second_run():
    # Same criteria: the library diff pre-applies -> PASS on iteration 1
    _workspace([{"name": "g1", "type": "contains", "value": "XXY"}])
    domain = harness_library.domain_key(["g1"])
    edit = {"component": "gate", "target": "g1",
            "change": {"type": "contains", "value": "OK"}, "reason": "x"}
    rec = harness_library.record(ROOT / "memory", domain, edit,
                                 "prior lesson", "seed")
    assert rec
    eng = Engine(root=ROOT, llm=GateEditLLM())
    out = eng.run(task="t", max_iterations=2)
    # gate pre-edited to contains OK; executor says "OK result" -> PASS
    assert out["verdict"] == "PASS", out["verdict"]


def test_no_preapply_for_different_gateset():
    _workspace([{"name": "g1", "type": "contains", "value": "XXY"},
                {"name": "g2", "type": "contains", "value": "XXY"}])
    # library only has domain for g1-alone; the 2-gate set differs
    prior = harness_library.retrieve(
        ROOT / "memory", harness_library.domain_key(["g1", "g2"]))
    assert prior is None


def test_no_write_on_fail():
    class FailLLM(GateEditLLM):
        def chat(self, *a, **k):
            if "Penyerang" in a[0]:
                return {"text": "garbage no json", "tokens": 5}
            return super().chat(*a, **k)

    _workspace([{"name": "gz", "type": "contains", "value": "never"}])
    eng = Engine(root=ROOT, llm=FailLLM())
    out = eng.run(task="t", max_iterations=3)
    assert out["verdict"] == "FAIL"
    domain = harness_library.domain_key(["gz"])
    entries = list((harness_library.library_root(ROOT / "memory")
                    / domain / "harnesses").glob("*/HARNESS.json"))
    assert not entries, "library written on FAIL"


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
