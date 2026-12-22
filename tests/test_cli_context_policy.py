"""Context policy: keep the recent tail verbatim when compacting.

/compact replaced the whole transcript with one summary, losing the turn
in progress. The policy keeps the last few messages intact and runs
automatically once the transcript is large.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new.jebat import AgentMessage  # noqa: E402


class SummaryAgent:
    def chat(self, prompt):
        return "SUMMARY of the earlier work"


def _messages(n):
    return [AgentMessage(role="user" if i % 2 == 0 else "assistant", content=f"msg {i}")
            for i in range(n)]


def test_compact_keeps_recent_tail():
    msgs = _messages(10)
    out = J._compact_messages(SummaryAgent(), msgs, keep_recent=4)
    assert out[0].role == "system" and "SUMMARY" in out[0].content
    assert [m.content for m in out[1:]] == ["msg 6", "msg 7", "msg 8", "msg 9"]


def test_compact_without_tail_keeps_old_behavior():
    out = J._compact_messages(SummaryAgent(), _messages(10))
    assert len(out) == 1 and out[0].role == "system"


def test_auto_compact_triggers_on_large_context(monkeypatch):
    class Agent:
        def __init__(self, messages):
            self.messages = messages
            self._estimate_context_tokens = J.Agent._estimate_context_tokens.__get__(self)

        def chat(self, prompt):
            return "SUMMARY"

    small = Agent(_messages(4))
    assert J._maybe_auto_compact(small) is False

    big = Agent([AgentMessage(role="user", content="x" * 300_000)] * 12)
    assert J._maybe_auto_compact(big) is True
    assert len(big.messages) < 12
    assert big.messages[-1].content == "x" * 300_000, "recent tail must survive"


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
