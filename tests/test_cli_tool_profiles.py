"""Agent tool profiles are enforced, not just declared.

AGENT_PROFILES lists each role's tools, but the list was ignored: a
delegated reviewer could call terminal. The allowlist now narrows the
advertised tools and refuses out-of-profile calls in the step loop.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new.chat_agents import ChatAgents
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


def test_chat_profile_survives_restart_without_switching_unasked(tmp_path):
    agent = RecordingAgent([_tool_call("terminal"), "FINAL_ANSWER: OK"])
    key = ChatAgents(agent, tmp_path).create("Docs Guide", "Check every example.", "chat")
    profiles = ChatAgents(agent, tmp_path)
    assert profiles.current == "code"
    profiles.select(key)
    assert profiles.label == "Docs Guide"
    assert not agent._native_tools() and "- terminal(" not in agent._tools_prompt()
    agent.step("Look at the docs")
    assert "Check every example." in agent.prompts[0]
    assert "TOOL_DENIED[terminal]" in agent.prompts[1]
    profiles.select("reviewer")
    assert "senior code reviewer" in agent._tools_prompt()
    assert "Check every example." not in agent._tools_prompt()
    assert agent.messages[0].content == "Look at the docs"
    profiles.select("code")
    assert agent._tools_prompt() == J.SYSTEM_PROMPT
    assert agent.allowed_tools is None


def test_chat_profile_cannot_broaden_launch_permissions(tmp_path):
    agent = RecordingAgent([])
    agent.allowed_tools = {"read_file"}
    profiles = ChatAgents(agent, tmp_path)
    for key in ("coder", profiles.create("Writer", "Write guides", "edit"), "code"):
        profiles.select(key)
        assert agent.allowed_tools == {"read_file"}
        assert {schema["name"] for schema in agent._native_tools()} == {"read_file"}


def test_invalid_profiles_cannot_replace_working_agents(tmp_path):
    agent = RecordingAgent([])
    store = ChatAgents(agent, tmp_path)
    store.create("Guide", "Read docs", "read")
    for name in ("Code", "../outside", "new", "guide"):
        with pytest.raises(ValueError):
            store.create(name, "Wrong role", "session")
    (store.home / "broken.json").write_text('{"name":"broken","instructions":"Run commands","access":"unknown"}')
    restored = ChatAgents(agent, tmp_path)
    assert "broken" not in restored.profiles
    restored.select("guide")
    assert "Read docs" in agent._tools_prompt()
    assert "write_file" not in agent.allowed_tools


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
