"""The third UI quick-win batch.

Argument completion, sub-agent context sharing, session model restore,
the desktop line in /status, and the /clear confirmation.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new import repl_console, resume  # noqa: E402


def _capture(fn):
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        out = fn()
    return buf.getvalue(), out


class FakeRegistry:
    def __init__(self, cfg):
        self.cfg = cfg
        self.saved = 0

    def get_active(self):
        return self.cfg

    def list_all(self):
        return [self.cfg]

    def save(self):
        self.saved += 1

    def use(self, key):
        return True


# ── argument completers ──────────────────────────────────────────
def test_arg_completers_source_from_memory():
    cfg = J.ProviderConfig(id="x", name="X", api_base="http://x", model="m", kind="openai")
    completers = repl_console._arg_completers(FakeRegistry(cfg))
    assert callable(completers["/model"])
    assert "reviewer" in completers["/delegate"]()
    assert "art" in completers["/banner"]()


def test_arg_completer_never_hits_the_network(monkeypatch):
    called = []
    monkeypatch.setattr(repl_console, "_fetch_live_models",
                        lambda base, key=None: called.append(base) or ["live"])
    monkeypatch.setattr(repl_console, "_get_models_for_provider",
                        lambda kind: [("curated", "Curated", 1000, 100, 0, 0, ["code"])])
    cfg = J.ProviderConfig(id="x", name="X", api_base="http://x", model="m", kind="openai")
    assert repl_console._arg_completers(FakeRegistry(cfg))["/model"]() == ["curated", "list"]
    assert called == [], "completion must stay in memory"


# ── sub-agent context ───────────────────────────────────────────
def test_sub_agent_inherits_recent_turns():
    parent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    parent.messages = [J.AgentMessage(role="user", content=f"turn {i}") for i in range(12)]
    child = J._create_agent("reviewer", J.ProviderRegistry(), None, None, parent=parent)
    assert len(child.messages) == 8, "only recent turns, not the whole transcript"
    assert child.messages[-1].content == "turn 11"
    assert child.messages is not parent.messages, "history is copied, not shared"


def test_sub_agent_without_parent_starts_empty():
    child = J._create_agent("reviewer", J.ProviderRegistry(), None, None)
    assert child.messages == []


# ── session model restore ───────────────────────────────────────
def test_model_of_reads_the_meta_row(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "SESSIONS_DIR", tmp_path)
    path = tmp_path / "session_1.json"
    path.write_text(json.dumps([{"role": "user", "content": "hi"},
                                {"meta": "model", "model": "gpt-x"}]))
    assert resume.model_of(path) == "gpt-x"
    # Loaders keep only real messages, so the meta row never reaches the agent.
    hit = resume.load_by_id("session_1")
    assert hit and all("role" in m for m in hit[1]) and len(hit[1]) == 1


def test_model_of_old_session_is_empty(tmp_path):
    path = tmp_path / "session_old.json"
    path.write_text(json.dumps([{"role": "user", "content": "hi"}]))
    assert resume.model_of(path) == ""


def test_save_session_history_records_the_model(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "SESSIONS_DIR", tmp_path)
    messages = [J.AgentMessage(role="user", content="hi")]
    J._save_session_history(messages, None, model="gpt-x")
    saved = json.loads(next(tmp_path.glob("session_*.json")).read_text())
    assert saved[-1] == {"meta": "model", "model": "gpt-x"}


def test_resume_restores_the_model(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "SESSIONS_DIR", tmp_path)
    (tmp_path / "session_9.json").write_text(json.dumps(
        [{"role": "user", "content": "hi"}, {"meta": "model", "model": "gpt-x"}]))
    cfg = J.ProviderConfig(id="x", name="X", api_base="http://x", model="other", kind="openai")
    reg = FakeRegistry(cfg)
    st = repl_console.ReplState(agent=J.Agent(registry=J.ProviderRegistry()),
                                registry=reg, taskdb=object(), skills=object(), arg="session_9")
    _capture(lambda: repl_console._cmd_resume(st))
    assert cfg.model == "gpt-x"
    assert reg.saved == 1


# ── /status desktop line ───────────────────────────────────────
def test_status_reports_desktop_hands(monkeypatch):
    from jebat_cli_new import desktop_bridge

    cfg = J.ProviderConfig(id="x", name="X", api_base="http://x", model="m", kind="openai")
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    st = repl_console.ReplState(agent=agent, registry=FakeRegistry(cfg), taskdb=object(), skills=object())
    monkeypatch.setattr(desktop_bridge, "available", lambda: True)
    text, _ = _capture(lambda: repl_console._cmd_status(st))
    assert "Desktop" in text and "ON" in text
    monkeypatch.setattr(desktop_bridge, "available", lambda: False)
    text, _ = _capture(lambda: repl_console._cmd_status(st))
    assert "Desktop" in text and "off" in text


# ── /clear confirmation ──────────────────────────────────────
def test_clear_asks_before_wiping(monkeypatch):
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    agent.messages = [J.AgentMessage(role="user", content="keep me")]
    st = repl_console.ReplState(agent=agent, registry=FakeRegistry(None), taskdb=object(), skills=object())
    monkeypatch.setattr("builtins.input", lambda _p="": "n")
    _capture(lambda: repl_console._cmd_clear(st))
    assert agent.messages, "declining must keep the conversation"


def test_clear_wipes_after_yes(monkeypatch):
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    agent.messages = [J.AgentMessage(role="user", content="bye")]
    st = repl_console.ReplState(agent=agent, registry=FakeRegistry(None), taskdb=object(), skills=object())
    monkeypatch.setattr("builtins.input", lambda _p="": "y")
    monkeypatch.setattr(repl_console.os, "system", lambda _c: 0)
    _capture(lambda: repl_console._cmd_clear(st))
    assert not agent.messages


def test_clear_empty_is_immediate(monkeypatch):
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    st = repl_console.ReplState(agent=agent, registry=FakeRegistry(None), taskdb=object(), skills=object())
    asked = []
    monkeypatch.setattr("builtins.input", lambda p="": asked.append(p) or "y")
    monkeypatch.setattr(repl_console.os, "system", lambda _c: 0)
    _capture(lambda: repl_console._cmd_clear(st))
    assert asked == [], "nothing to lose, nothing to ask"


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
