"""ACP core + harness usage accounting.

ACP: drives jebat.harness.acp.AcpAgent over an in-memory transport (no
stdio), checking v1 handshake, streaming updates, cancel and load replay.
Usage: checks that token/cost metadata lands in the ledger and that
summarize() prices it, flags unpriced models, and prefers verdict totals.

Run: python tests/test_acp_and_usage.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness.acp import AcpAgent, AcpCancelled  # noqa: E402
from jebat.harness.ledger import Ledger  # noqa: E402
from jebat.harness.usage import (  # noqa: E402
    backfill_from_reports,
    estimate_cost,
    summarize,
    usage_by_run,
)


class SessionStore:
    """Minimal stand-in for jebat.workbench.sessions.SessionStore."""

    def __init__(self):
        self.sessions = {}
        self.messages = {}

    def create(self, title="", surface="cli", cwd="", meta=None):
        row = {"id": f"s{len(self.sessions) + 1}", "title": title, "surface": surface, "cwd": cwd}
        self.sessions[row["id"]] = row
        return row

    def get(self, sid):
        return self.sessions.get(sid)

    def history(self, sid, limit=40):
        return self.messages.get(sid, [])[-limit:]


class Transport:
    def __init__(self):
        self.sent = []

    def emit(self, payload):
        self.sent.append(payload)

    def notifications(self, method=None):
        return [p for p in self.sent if p.get("method") == method
                and (method is None or p.get("method") == method)]

    def responses(self):
        return [p for p in self.sent if "id" in p and ("result" in p or "error" in p)]


def _runner(text, on_delta, on_tool, history=None):
    on_delta("hello ")
    on_delta("world")
    on_tool("terminal", {"cmd": "ls"}, "files", 5, True)
    return "hello world", {"tokens": 42, "prompt_tokens": 10, "model": "gpt-4o-mini",
                           "provider": "p", "latency_ms": 1}


def _agent(transport, runner=_runner, store=None):
    return AcpAgent(runner, sessions=store, version="9.0.1",
                    cwd=Path("/tmp"), emit=transport.emit)


def test_initialize_negotiates_v1():
    t = Transport()
    agent = _agent(t)
    resp = agent.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                         "params": {"protocolVersion": 1}})
    assert resp["result"]["protocolVersion"] == 1
    assert resp["result"]["agentCapabilities"]["loadSession"] is True
    assert resp["result"]["agentInfo"]["name"] == "jebat"
    # unsupported future version -> our latest
    resp = agent.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": 99}})
    assert resp["result"]["protocolVersion"] == 1


def test_new_session_uses_store():
    t = Transport()
    store = SessionStore()
    agent = _agent(t, store=store)
    resp = agent.handle({"jsonrpc": "2.0", "id": 1, "method": "session/new",
                         "params": {"cwd": "/tmp", "mcpServers": []}})
    sid = resp["result"]["sessionId"]
    assert sid == "s1" and store.sessions[sid]["surface"] == "acp"


def test_prompt_streams_updates_then_stop_reason():
    t = Transport()
    agent = _agent(t)
    sid = agent.handle({"jsonrpc": "2.0", "id": 1, "method": "session/new",
                        "params": {"cwd": "/tmp"}})["result"]["sessionId"]
    resp = agent.handle({"jsonrpc": "2.0", "id": 2, "method": "session/prompt",
                         "params": {"sessionId": sid, "prompt": [
                             {"type": "text", "text": "hi"},
                             {"type": "resource", "resource": {"uri": "file:///a.py", "text": "x=1"}},
                         ]}})
    assert resp["result"]["stopReason"] == "end_turn"
    updates = [p["params"]["update"] for p in t.sent if p.get("method") == "session/update"]
    kinds = [u["sessionUpdate"] for u in updates]
    assert kinds.count("agent_message_chunk") == 2  # streamed deltas only, no duplicate
    assert "tool_call" in kinds and "tool_call_update" in kinds
    usage = [u for u in updates if u["sessionUpdate"] == "usage_update"]
    assert usage and usage[0]["used"] == 42 and usage[0]["size"] > 0


def test_prompt_without_stream_still_delivers_text():
    t = Transport()
    agent = _agent(t, runner=lambda text, on_delta, on_tool, history=None: ("full answer", {}))
    sid = agent.handle({"jsonrpc": "2.0", "id": 1, "method": "session/new",
                        "params": {"cwd": "/tmp"}})["result"]["sessionId"]
    agent.handle({"jsonrpc": "2.0", "id": 2, "method": "session/prompt",
                  "params": {"sessionId": sid, "prompt": [{"type": "text", "text": "hi"}]}})
    chunks = [p["params"]["update"]["content"]["text"] for p in t.sent
              if p.get("method") == "session/update"
              and p["params"]["update"]["sessionUpdate"] == "agent_message_chunk"]
    assert chunks == ["full answer"]


def test_cancel_mid_prompt_reports_cancelled():
    t = Transport()
    agent = _agent(t)

    def runner(text, on_delta, on_tool, history=None):
        on_delta("partial")
        threading.current_thread()
        # client sends session/cancel while we are still streaming
        agent.handle({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": sid}})
        on_delta("late")  # must raise AcpCancelled
        return "never", {}

    agent.runner = runner
    sid = agent.handle({"jsonrpc": "2.0", "id": 1, "method": "session/new",
                        "params": {"cwd": "/tmp"}})["result"]["sessionId"]
    resp = agent.handle({"jsonrpc": "2.0", "id": 2, "method": "session/prompt",
                         "params": {"sessionId": sid, "prompt": [{"type": "text", "text": "hi"}]}})
    assert resp["result"]["stopReason"] == "cancelled"


def test_unknown_method_and_missing_session():
    t = Transport()
    agent = _agent(t)
    resp = agent.handle({"jsonrpc": "2.0", "id": 1, "method": "nope", "params": {}})
    assert resp["error"]["code"] == -32601
    store = SessionStore()
    agent = _agent(Transport(), store=store)
    resp = agent.handle({"jsonrpc": "2.0", "id": 2, "method": "session/load",
                         "params": {"sessionId": "missing"}})
    assert resp["error"]["code"] == -32002


def test_load_session_replays_history():
    t = Transport()
    store = SessionStore()
    row = store.create(surface="acp")
    store.messages[row["id"]] = [
        {"role": "user", "content": "earlier question"},
        {"role": "assistant", "content": "earlier answer"},
    ]
    agent = _agent(t, store=store)
    resp = agent.handle({"jsonrpc": "2.0", "id": 1, "method": "session/load",
                         "params": {"sessionId": row["id"], "cwd": "/tmp"}})
    assert resp["result"] == {}
    replayed = [p["params"]["update"]["sessionUpdate"] for p in t.sent
                if p.get("method") == "session/update"]
    assert replayed == ["user_message_chunk", "agent_message_chunk"]
    # the loaded history is handed to the next prompt
    seen = {}

    def runner(text, on_delta, on_tool, history=None):
        seen["history"] = history
        return "ok", {}

    agent.runner = runner
    agent.handle({"jsonrpc": "2.0", "id": 2, "method": "session/prompt",
                  "params": {"sessionId": row["id"], "prompt": [{"type": "text", "text": "next"}]}})
    assert seen["history"][0]["content"] == "earlier question"


def test_serve_loop_answers_requests():
    import io
    t = Transport()
    agent = _agent(t)
    lines = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": 1}}),
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "session/new", "params": {"cwd": "/tmp"}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "session/prompt", "params": {
            "sessionId": "s1", "prompt": [{"type": "text", "text": "hi"}]}}),
    ]) + "\n"
    assert agent.serve(stdin=io.StringIO(lines)) == 0
    ids = [p["id"] for p in t.sent if "id" in p]
    assert ids == [0, 1, 2]


# ── usage accounting ────────────────────────────────────────────────────

def test_estimate_cost_known_and_unknown():
    usd, priced = estimate_cost("gpt-4o-mini", 1_000_000, 1_000_000)
    assert priced and abs(usd - (0.15 + 0.60)) < 1e-9
    assert estimate_cost("mystery-model", 100, 100) == (0.0, False)


def test_summarize_reads_role_rows_and_verdict():
    root = Path(tempfile.mkdtemp(prefix="usage-test-"))
    ledger = Ledger(root)
    ledger.record("Panglima", "plan", {"m": 1}, {"p": 1}, None,
                  {"run_id": "r1", "usage": {"prompt_tokens": 100, "completion_tokens": 50,
                                            "model": "gpt-4o-mini", "cost_usd": 0.000045}})
    ledger.record("Hulubalang", "execute", {"m": 2}, {"p": 2}, None,
                  {"run_id": "r1", "usage": {"prompt_tokens": 200, "completion_tokens": 100,
                                            "model": "gpt-4o-mini", "cost_usd": 0.00009}})
    ledger.record("Bendahara", "run.verdict", {"run_id": "r1"}, {"verdict": "PASS"}, None,
                  {"run_id": "r1", "verdict": "PASS", "tokens": 450,
                   "prompt_tokens": 300, "completion_tokens": 150,
                   "cost_usd": 0.000135, "usage_unpriced": False})
    # a run with an unpriced model and no verdict row yet
    ledger.record("Pawang", "execute", {"m": 3}, {"p": 3}, None,
                  {"run_id": "r2", "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                                            "model": "mystery-model"}})
    runs = usage_by_run(ledger.path)
    assert runs["r1"]["tokens"] == 450 and runs["r1"]["verdict"] == "PASS"
    assert abs(runs["r1"]["cost_usd"] - 0.000135) < 1e-12
    assert runs["r2"]["usage_unpriced"] is True
    out = summarize(ledger.path)
    assert out["totals"]["runs"] == 2
    assert out["totals"]["unpriced_runs"] == 1
    assert out["recent"][-1]["run_id"] == "r2"


def test_backfill_appends_and_keeps_chain():
    root = Path(tempfile.mkdtemp(prefix="backfill-test-"))
    reports = root / "reports"
    reports.mkdir()
    (reports / "r1.md").write_text("# run\n\nTokens: 1234 (budget 5000)\n")
    ledger = Ledger(root)
    ledger.record("Bendahara", "run.verdict", {"run_id": "r1"}, {"verdict": "FAIL"}, None,
                  {"run_id": "r1", "verdict": "FAIL"})
    before = len(ledger.tail(999))
    assert backfill_from_reports(ledger.path, reports) == 1
    assert backfill_from_reports(ledger.path, reports) == 0  # idempotent
    assert len(ledger.tail(999)) == before + 1               # appended, not rewritten
    assert Ledger(root).verify()[0] is True                  # chain intact
    run = usage_by_run(ledger.path)["r1"]
    assert run["tokens"] == 1234 and run["backfilled"] is True and run["usage_unpriced"] is True


def test_backfill_never_overrides_real_usage():
    root = Path(tempfile.mkdtemp(prefix="backfill-test-"))
    reports = root / "reports"
    reports.mkdir()
    (reports / "r1.md").write_text("Tokens: 999\n")
    ledger = Ledger(root)
    ledger.record("Bendahara", "run.verdict", {"run_id": "r1"}, {"verdict": "PASS"}, None,
                  {"run_id": "r1", "verdict": "PASS", "tokens": 50,
                   "cost_usd": 0.00001, "usage_unpriced": False})
    assert backfill_from_reports(ledger.path, reports) == 0
    assert usage_by_run(ledger.path)["r1"]["tokens"] == 50


def main():
    failures = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ok    {name}")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"  FAIL  {name}: {type(exc).__name__}: {exc}")
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
