"""Native function calling: adapters and the agent loop.

Tools used to be requested as free text and regex-parsed back. The
adapters now send the API's native tool format and return ToolCalls,
and the loop executes them and feeds results back as tool messages.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import function_calling as fc  # noqa: E402
from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new.models import (  # noqa: E402
    CompletionRequest, CompletionResponse, ProviderConfig, ToolCall,
)
from jebat_cli_new.provider_openai import OpenAIProviderImpl  # noqa: E402
from jebat_cli_new.provider_anthropic import AnthropicProviderImpl  # noqa: E402


class FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


SCHEMAS = [{"name": "read_file", "description": "Read a file",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}]


def test_openai_wire_format():
    tc = ToolCall(id="call_1", name="read_file", args={"path": "a.py"})
    msgs = [
        {"role": "system", "content": "be good"},
        {"role": "user", "content": "read it"},
        {"role": "assistant", "content": "", "tool_calls": [tc]},
        {"role": "tool", "tool_call_id": "call_1", "content": "file body"},
    ]
    out = fc.openai_messages(msgs)
    assert out[2]["tool_calls"][0]["function"]["name"] == "read_file"
    assert json.loads(out[2]["tool_calls"][0]["function"]["arguments"]) == {"path": "a.py"}
    assert out[3] == {"role": "tool", "tool_call_id": "call_1", "content": "file body"}
    assert fc.openai_tools(SCHEMAS)[0]["function"]["parameters"]["type"] == "object"


def test_anthropic_wire_format():
    tc = ToolCall(id="toolu_1", name="read_file", args={"path": "a.py"})
    msgs = [
        {"role": "system", "content": "be good"},
        {"role": "user", "content": "read it"},
        {"role": "assistant", "content": "", "tool_calls": [tc]},
        {"role": "tool", "tool_call_id": "toolu_1", "content": "file body"},
    ]
    system, convo = fc.anthropic_messages(msgs)
    assert system == "be good"
    assert convo[1]["content"][0]["type"] == "tool_use"
    assert convo[2]["content"][0]["type"] == "tool_result"
    assert convo[2]["content"][0]["tool_use_id"] == "toolu_1"
    assert fc.anthropic_tools(SCHEMAS)[0]["input_schema"]["type"] == "object"


def test_openai_adapter_returns_tool_calls(monkeypatch):
    cfg = ProviderConfig(id="o", name="O", api_base="http://x", model="m", kind="openai", api_key="k")
    impl = OpenAIProviderImpl(cfg)
    payload = {"model": "m", "usage": {"total_tokens": 42}, "choices": [{"message": {
        "content": None,
        "tool_calls": [{"id": "call_9", "type": "function",
                        "function": {"name": "read_file", "arguments": '{"path": "a.py"}'}}],
    }}]}
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResp(payload))
    resp = impl.complete(CompletionRequest(provider="openai", model="m", prompt="p",
                                           tool_schemas=SCHEMAS))
    assert resp.tool_calls[0].name == "read_file"
    assert resp.tool_calls[0].args == {"path": "a.py"}
    assert resp.tokens_used == 42


def test_anthropic_adapter_returns_tool_calls(monkeypatch):
    cfg = ProviderConfig(id="a", name="A", api_base="http://x", model="m", kind="anthropic", api_key="k")
    impl = AnthropicProviderImpl(cfg)
    payload = {"model": "m", "usage": {"input_tokens": 10, "output_tokens": 5},
               "content": [{"type": "text", "text": "let me check"},
                           {"type": "tool_use", "id": "toolu_7", "name": "read_file",
                            "input": {"path": "a.py"}}]}
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResp(payload))
    resp = impl.complete(CompletionRequest(provider="anthropic", model="m", prompt="p",
                                           tool_schemas=SCHEMAS))
    assert resp.text == "let me check"
    assert resp.tool_calls[0].id == "toolu_7"
    assert resp.tokens_used == 15


def test_agent_loop_executes_native_tool_call():
    class NativeAgent(J.Agent):
        def __init__(self):
            super().__init__(registry=J.ProviderRegistry(), yolo=True)
            self.sent = []

        def _complete_with(self, cfg, prompt, model, on_token=None, messages=None, tool_schemas=None):
            self.sent.append({"messages": [dict(m) for m in (messages or [])],
                              "schemas": tool_schemas})
            if len(self.sent) == 1:
                return CompletionResponse(text="", model="m", provider="x", tokens_used=1,
                                          tool_calls=[ToolCall(id="call_1", name="list_dir",
                                                               args={"path": "."})])
            return CompletionResponse(text="FINAL_ANSWER: listed", model="m", provider="x",
                                      tokens_used=1)

    agent = NativeAgent()
    step = agent.step("list the dir")
    assert step.response.text == "listed"
    second = agent.sent[1]["messages"]
    # the tool result went back as a structured tool message
    tool_msgs = [m for m in second if m.get("role") == "tool"]
    assert tool_msgs and tool_msgs[0]["tool_call_id"] == "call_1"
    # and schemas were advertised natively
    assert agent.sent[0]["schemas"], "tool schemas must be advertised"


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
