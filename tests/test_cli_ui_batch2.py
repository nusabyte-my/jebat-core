"""The second batch of UI quick wins.

Plan review before execution, quiet Mimpi when there is nothing to
consolidate, gitignore-aware fuzzy @-file completion, and the ledger row
that makes a desktop action auditable.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new import command_palette, repl_console  # noqa: E402


def _capture(fn):
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        out = fn()
    return buf.getvalue(), out


# ── fuzzy @-file completion ─────────────────────────────────────────
def test_fuzzy_matches_subsequence():
    assert command_palette._fuzzy("repl_console.py", "rpco")
    assert command_palette._fuzzy("repl_console.py", "console")
    assert not command_palette._fuzzy("repl_console.py", "xyz")


def test_project_files_respects_gitignore(tmp_path, monkeypatch):
    (tmp_path / ".gitignore").write_text("secret.log\n")
    for name in ("a.py", "secret.log", "sub"):
        if name == "sub":
            (tmp_path / "sub").mkdir()
            (tmp_path / "sub" / "b.py").write_text("")
        else:
            (tmp_path / name).write_text("")
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    files = {p.name for p in command_palette._project_files(tmp_path)}
    assert "a.py" in files and "b.py" in files
    assert "secret.log" not in files, "gitignored files must not be offered"


def test_project_files_falls_back_outside_a_repo(tmp_path):
    (tmp_path / "x.py").write_text("")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "junk.js").write_text("")
    names = {p.name for p in command_palette._project_files(tmp_path)}
    assert "x.py" in names and "junk.js" not in names


# ── plan review ────────────────────────────────────────────────────
class PlanAgent:
    def __init__(self):
        self.prompts = []

    def chat(self, prompt):
        self.prompts.append(prompt)
        return "1. read the file\n2. fix the bug"


def test_plan_review_approve(monkeypatch):
    agent = PlanAgent()
    monkeypatch.setattr("builtins.input", lambda _p="": "")
    text, out = _capture(lambda: repl_console._review_plan(agent, "fix it"))
    assert "1. read the file" in text
    assert out and out.startswith("fix it")
    assert "Follow this approved plan" in out


def test_plan_review_cancel(monkeypatch):
    agent = PlanAgent()
    monkeypatch.setattr("builtins.input", lambda _p="": "n")
    _, out = _capture(lambda: repl_console._review_plan(agent, "fix it"))
    assert out is None, "a cancelled plan must not run"


def test_plan_review_edit(monkeypatch):
    agent = PlanAgent()
    monkeypatch.setattr("builtins.input", lambda _p="": "e")
    monkeypatch.setattr(repl_console, "_editor_input", lambda prefill="": "1. edited plan")
    _, out = _capture(lambda: repl_console._review_plan(agent, "fix it"))
    assert "1. edited plan" in out


def test_plan_review_empty_edit_cancels(monkeypatch):
    agent = PlanAgent()
    monkeypatch.setattr("builtins.input", lambda _p="": "e")
    monkeypatch.setattr(repl_console, "_editor_input", lambda prefill="": "   ")
    _, out = _capture(lambda: repl_console._review_plan(agent, "fix it"))
    assert out is None


# ── quiet Mimpi ───────────────────────────────────────────────────
def test_mimpi_is_quiet_when_nothing_to_consolidate(monkeypatch, capsys):
    from jebat.tools import automimpi_tools

    async def nothing(force=False):
        return {"status": "ok", "memories_processed": 0, "patterns_extracted": 0,
                "memories_pruned": 0, "kb_record_id": "kb-1"}

    monkeypatch.setattr(automimpi_tools, "mimpi_dream", nothing)
    text, _ = _capture(lambda: J._run_dream(None))
    assert "nothing new" in text
    assert "╭" not in text, "no box when there is nothing to report"


def test_mimpi_reports_real_work(monkeypatch):
    from jebat.tools import automimpi_tools

    async def worked(force=False):
        return {"status": "ok", "memories_processed": 4, "patterns_extracted": 2,
                "memories_pruned": 1, "kb_record_id": "kb-9"}

    monkeypatch.setattr(automimpi_tools, "mimpi_dream", worked)
    text, _ = _capture(lambda: J._run_dream(None))
    assert "Processed: 4" in text and "Patterns: 2" in text


# ── desktop ledger row ────────────────────────────────────────────
def test_desktop_action_is_ledgered(monkeypatch, tmp_path):
    from jebat.harness.ledger import Ledger

    monkeypatch.setenv("JEBAT_HARNESS_WORKSPACE", str(tmp_path))
    from jebat_cli_new import desktop_bridge

    monkeypatch.setattr(desktop_bridge, "available", lambda: True)

    class FakeBridge:
        def call(self, tool, args):
            return "clicked"

    monkeypatch.setattr(desktop_bridge, "DeskDiveBridge", FakeBridge)
    out = desktop_bridge.handle_desktop_tool("desktop_act", {"action": "click"})
    assert out == "clicked"
    rows = Ledger(tmp_path).tail(5)
    row = next(r for r in rows if r["action"] == "computer_use.desktop_act")
    assert row["actor"] == "desktop"
    ok, _ = Ledger(tmp_path).verify()
    assert ok, "the ledger stays a valid hash chain"


def test_failed_desktop_action_is_ledgered_too(monkeypatch, tmp_path):
    from jebat.harness.ledger import Ledger

    monkeypatch.setenv("JEBAT_HARNESS_WORKSPACE", str(tmp_path))
    from jebat_cli_new import desktop_bridge

    monkeypatch.setattr(desktop_bridge, "available", lambda: True)

    class DeadBridge:
        def call(self, tool, args):
            raise RuntimeError("no display")

    monkeypatch.setattr(desktop_bridge, "DeskDiveBridge", DeadBridge)
    out = desktop_bridge.handle_desktop_tool("desktop_observe", {})
    assert out.startswith("Error:")
    row = next(r for r in Ledger(tmp_path).tail(5) if r["action"] == "computer_use.desktop_observe")
    # The ledger stores hashes, not payloads: the failure is recorded as the
    # hash of the outcome it wrote, and the chain still verifies.
    from jebat.harness.ledger import canonical, sha

    expected = sha(canonical({"ok": False, "tool": "desktop_observe",
                              "error": "RuntimeError: no display"}))
    assert row["output_hash"] == expected
    assert Ledger(tmp_path).verify() == (True, -1)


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
