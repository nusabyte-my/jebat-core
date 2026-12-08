"""Fanout regression: a successful subagent must return a dict, never None.

This bug (a dropped `return` in the success path) silently degraded every
confer since session 17 into an error-fallback reply — the officers' real
counsel never reached the synthesis. Pin the contract so it cannot recur.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness import orchestrate  # noqa: E402


class _StubLLM:
    def chat(self, *a, **k):
        return {"text": "counsel text", "tokens": 10}


class _StubLedger:
    def record(self, *a, **k):
        return {}


class _StubEngine:
    llm = _StubLLM()
    ledger = _StubLedger()


def test_fanout_returns_dicts_not_none():
    jobs = [
        {"agent": "Hang Lekiu", "domain": "security", "task": "a"},
        {"agent": "Walinong Sari", "domain": "seo", "task": "b"},
    ]
    subs = orchestrate.fanout(_StubEngine(), jobs)
    assert len(subs) == 2, subs
    for s in subs:
        assert isinstance(s, dict), f"subagent returned {s!r}, not dict"
        assert s["ok"] is True
        assert s["agent"] in ("Hang Lekiu", "Walinong Sari")
        assert s["text"] == "counsel text"


def test_fanout_degrades_failed_agent_to_dict():
    class _BoomLLM:
        def chat(self, *a, **k):
            raise RuntimeError("unreachable")

    class _BoomEngine:
        llm = _BoomLLM()
        ledger = _StubLedger()

    subs = orchestrate.fanout(
        _BoomEngine(), [{"agent": "Hang Lekiu", "domain": "s", "task": "x"}])
    assert len(subs) == 1
    assert isinstance(subs[0], dict)
    assert subs[0]["ok"] is False
    assert "unavailable" in subs[0]["text"]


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
