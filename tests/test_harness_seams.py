"""Harness seams are swappable without forking the loop.

The Engine hard-wired its context assembly and tool calls. A deployment
can now pass its own ContextPolicy or ToolExecutor and the loop uses it,
while the defaults reproduce the original behavior exactly.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness.engine import Engine  # noqa: E402
from jebat.harness.seams import ContextPolicy, ToolExecutor  # noqa: E402

ROOT = Path(tempfile.mkdtemp(prefix="seams-test-"))


class ScriptedLLM:
    def __init__(self):
        self.seen = []

    def chat(self, system, user, temperature=0.2, max_tokens=600, history=None, timeout=None):
        self.seen.append((system, user))
        if "Panglima" in system:
            return {"text": "1. Answer.", "tokens": 1}
        if "Hakim" in system:
            return {"text": "{}", "tokens": 1}
        if "Jurutulis" in system:
            return {"text": "report", "tokens": 1}
        return {"text": "ANSWER: ok", "tokens": 1}


def _workspace():
    root = Path(tempfile.mkdtemp(prefix="seams-test-"))
    (root / "mission.md").write_text("test mission\n")
    (root / "eval_criteria.json").write_text('{"gates": [], "circuit_breaker": 2}')
    return root


def test_custom_context_policy_is_used():
    class Tagging(ContextPolicy):
        def system_prompt(self, engine, role_key, role):
            return "CUSTOM-SYSTEM " + super().system_prompt(engine, role_key, role)

        def user_prompt(self, task, context):
            return "CUSTOM-USER " + super().user_prompt(task, context)

    llm = ScriptedLLM()
    eng = Engine(root=_workspace(), llm=llm, context_policy=Tagging())
    eng.run(task="hi", max_iterations=1)
    system, user = llm.seen[0]
    assert system.startswith("CUSTOM-SYSTEM")
    assert user.startswith("CUSTOM-USER")


def test_default_context_policy_matches_engine_behavior():
    llm = ScriptedLLM()
    eng = Engine(root=_workspace(), llm=llm)
    eng.memory.add_l3("a memory")
    eng.run(task="hi", max_iterations=1)
    system, user = llm.seen[0]
    assert "MEMORY (L1):" in system
    assert user.startswith("TASK:\nhi")


def test_custom_tool_executor_is_used():
    calls = []

    class Recording(ToolExecutor):
        def call(self, engine, tool, args, parent_id=None):
            calls.append(tool)
            return {"result": "from-seam"}

    eng = Engine(root=_workspace(), llm=ScriptedLLM(), tools=Recording())
    out = eng._dispatch("some_tool", {"x": 1})
    assert calls == ["some_tool"]
    assert out == {"result": "from-seam"}


def test_defaults_are_installed():
    eng = Engine(root=_workspace(), llm=ScriptedLLM())
    assert isinstance(eng.context_policy, ContextPolicy)
    assert isinstance(eng.tool_executor, ToolExecutor)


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
