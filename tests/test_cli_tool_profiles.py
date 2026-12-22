"""Agent tool profiles are enforced, not just declared.

AGENT_PROFILES lists each role's tools, but the list was ignored: a
delegated reviewer could call terminal. The allowlist now narrows the
advertised tools and refuses out-of-profile calls in the step loop.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new.models import CompletionResponse  # noqa: E402


class RecordingAgent(J.Agent):
    def __init__(self, replies):
        super().__init__(registry=J.ProviderRegistry(), yolo=True)
        self.prompts = []
        self.ran = []
        self._replies = list(replies)

    def _complete_with(self, cfg, prompt, model, on_token=None,
                       messages=None, tool_schemas=None):
        self.prompts.append(prompt)
        text = self._replies.pop(0) if self._replies else "done"
        return CompletionResponse(text=text, model="stub", provider="stub",
                                  tokens_used=1, latency_ms=1)


def _tool_call(name):
    return f'<tool_call>{name}<arg_key>path</arg_key><arg_value>README.md</arg_value></tool_call>'


def test_profile_agent_only_runs_allowed_tools():
    agent = RecordingAgent([_tool_call("terminal"), "FINAL_ANSWER: done"])
    agent.allowed_tools = {"read_file", "search_files"}
    executed = []
    original = J.execute_tool
    J.execute_tool = lambda name, args, yolo=False: executed.append(name) or "ok"
    try:
        agent.step("read the readme")
    finally:
        J.execute_tool = original
    assert executed == [], f"terminal ran despite the profile: {executed}"
    assert "TOOL_DENIED[terminal]" in agent.prompts[1]


def test_tools_prompt_hides_disallowed_tools():
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    agent.allowed_tools = {"read_file"}
    prompt = agent._tools_prompt()
    assert "- read_file(" in prompt
    assert "- terminal(" not in prompt, "a disallowed tool must not be advertised"


def test_no_profile_means_no_restriction():
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    assert agent.allowed_tools is None
    assert agent._tools_prompt() == J.SYSTEM_PROMPT


def test_create_agent_sets_allowlist():
    agent = J._create_agent("reviewer", J.ProviderRegistry(), None, None)
    assert agent.allowed_tools == set(J.AGENT_PROFILES["reviewer"]["tools"])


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
