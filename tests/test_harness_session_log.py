"""Session log is derived from the ledger, not a second store.

One run, read three ways: the conversation shape (derive), a resumable
fork whose chain still verifies, and a markdown transcript. The source
ledger must be untouched by all of it.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness import session_log  # noqa: E402
from jebat.harness.engine import Engine  # noqa: E402
from jebat.harness.ledger import Ledger  # noqa: E402


class ScriptedLLM:
    def chat(self, system, user, temperature=0.2, max_tokens=600, history=None, timeout=None):
        if "Panglima" in system:
            return {"text": "1. Answer the question.", "tokens": 5}
        if "Penyerang" in system:
            return {"text": "not json", "tokens": 5}
        if "Mimpi" in system:
            return {"text": "lesson", "tokens": 5}
        return {"text": "ANSWER: forty-two", "tokens": 8}


def _run():
    root = Path(tempfile.mkdtemp(prefix="session-log-"))
    (root / "mission.md").write_text("what is the answer?\n")
    (root / "eval_criteria.json").write_text(
        '{"gates": [{"name": "has_answer", "type": "contains", "value": "ANSWER:"}],'
        ' "circuit_breaker": 2}')
    out = Engine(root=root, llm=ScriptedLLM()).run(task="answer it", max_iterations=1)
    return root, out


def test_derive_rebuilds_the_run_shape():
    root, out = _run()
    history = session_log.derive(root, out["run_id"])
    actions = [h["action"] for h in history]
    assert "plan" in actions and "execute" in actions
    # gate verdicts are judge turns, not worker turns
    gate_turns = [h for h in history if h["action"].startswith("gate.")]
    assert gate_turns and all(h["role"] == "judge" for h in gate_turns)
    # the run's own markers are not conversation
    assert "run.start" not in actions and "run.verdict" not in actions


def test_list_runs_reports_the_verdict():
    root, out = _run()
    runs = session_log.list_runs(root)
    entry = next(r for r in runs if r["run_id"] == out["run_id"])
    assert entry["verdict"] == out["verdict"]


def test_fork_creates_a_valid_resumable_chain():
    root, out = _run()
    dest = Path(tempfile.mkdtemp(prefix="session-fork-"))
    result = session_log.fork(root, out["run_id"], dest)
    assert result["rows"] > 0 and result["chain_ok"], result
    # mission travels with the fork so it can be resumed
    assert (dest / "mission.md").read_text().startswith("what is the answer?")
    assert len(session_log.derive(dest, out["run_id"])) == len(session_log.derive(root, out["run_id"]))


def test_export_is_a_transcript_with_chain_status():
    root, out = _run()
    text = session_log.export(root, out["run_id"])
    assert out["run_id"] in text
    assert out["verdict"] in text
    assert "verified: True" in text


def test_source_ledger_is_untouched():
    root, out = _run()
    before = Ledger(root).last
    dest = Path(tempfile.mkdtemp(prefix="session-fork-"))
    session_log.fork(root, out["run_id"], dest)
    session_log.export(root, out["run_id"])
    assert Ledger(root).last == before
    assert Ledger(root).verify() == (True, -1)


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
