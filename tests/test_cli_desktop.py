"""Governed computer use: DeskDive is the hands, JEBAT is the gate.

The point of the integration is not the clicking -- DeskDive does that --
but that every desktop action passes JEBAT's approval and is recorded.
These tests stub the bridge, so no real desktop is touched.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import desktop_bridge, tools  # noqa: E402


def test_acting_tools_are_classified():
    assert desktop_bridge.is_acting("desktop_act")
    assert desktop_bridge.is_acting("session_stop")
    assert not desktop_bridge.is_acting("desktop_observe")
    assert not desktop_bridge.is_acting("session_status")


def test_toolset_respects_agent_profile():
    names = {s["name"] for s in desktop_bridge.tool_schemas()}
    assert {"desktop_observe", "desktop_act"} <= names
    limited = {s["name"] for s in desktop_bridge.tool_schemas({"desktop_observe"})}
    assert limited == {"desktop_observe"}


def test_missing_binary_degrades_cleanly(monkeypatch):
    monkeypatch.setattr(desktop_bridge, "available", lambda: False)
    out = desktop_bridge.handle_desktop_tool("desktop_observe", {})
    assert out.startswith("Error:") and "not installed" in out
    assert "https://github.com/lymvista/DeskDive" in out


def test_acting_call_is_gated_and_allowed(monkeypatch):
    from jebat_cli_new import tools as t

    seen = []
    monkeypatch.setattr(t, "prompt_tool_approval",
                        lambda tool, preview, command="": seen.append((tool, command)) or "yes")
    monkeypatch.setattr(desktop_bridge, "handle_desktop_tool",
                        lambda name, args, yolo=False: "acted")
    t._ALWAYS_APPROVED.discard("desktop_act")
    out = t.execute_tool("desktop_act", {"action": "click", "target": "#3"}, yolo=False)
    assert out == "acted"
    assert seen and seen[0][0] == "desktop_act"
    assert "click" in seen[0][1], "the exact action is the approvable unit"


def test_acting_call_can_be_refused(monkeypatch):
    from jebat_cli_new import tools as t

    ran = []
    monkeypatch.setattr(t, "prompt_tool_approval", lambda tool, preview, command="": "no")
    monkeypatch.setattr(desktop_bridge, "handle_desktop_tool",
                        lambda name, args, yolo=False: ran.append(name) or "acted")
    t._ALWAYS_APPROVED.discard("desktop_act")
    out = t.execute_tool("desktop_act", {"action": "click"}, yolo=False)
    assert "blocked by user" in out
    assert ran == [], "a refused action must never reach the hands"


def test_observe_runs_without_a_prompt(monkeypatch):
    from jebat_cli_new import tools as t

    prompted = []
    monkeypatch.setattr(t, "prompt_tool_approval",
                        lambda *a, **k: prompted.append(a) or "no")
    monkeypatch.setattr(desktop_bridge, "handle_desktop_tool",
                        lambda name, args, yolo=False: "screen contents")
    assert t.execute_tool("desktop_observe", {}) == "screen contents"
    assert prompted == [], "reading the screen is not a state change"


def test_yolo_skips_the_gate(monkeypatch):
    from jebat_cli_new import tools as t

    prompted = []
    monkeypatch.setattr(t, "prompt_tool_approval",
                        lambda *a, **k: prompted.append(a) or "no")
    monkeypatch.setattr(desktop_bridge, "handle_desktop_tool",
                        lambda name, args, yolo=False: "acted")
    assert t.execute_tool("desktop_act", {"action": "click"}, yolo=True) == "acted"
    assert prompted == []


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
