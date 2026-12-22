"""Agent context fixes: conversation history and tool results reach the model.

Both bugs shared one root: the prompt was flattened to system + messages[-1],
so a tool loop forgot every earlier TOOL_RESULT and a follow-up turn had no
conversation to refer to. These tests pin the prompt the provider receives.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new.models import CompletionResponse  # noqa: E402


class RecordingAgent(J.Agent):
    """Agent whose provider records every prompt instead of calling out."""

    def __init__(self, replies):
        super().__init__(registry=J.ProviderRegistry(), yolo=True)
        self.prompts = []
        self._replies = list(replies)

    def _complete_with(self, cfg, prompt, model, on_token=None,
                       messages=None, tool_schemas=None):
        self.prompts.append(prompt)
        text = self._replies.pop(0) if self._replies else "done"
        return CompletionResponse(text=text, model="stub", provider="stub",
                                  tokens_used=7, latency_ms=1)


def test_tool_results_stay_in_loop_context():
    # First reply calls a tool, second is the final answer.
    agent = RecordingAgent([
        '<tool_call>file_read<arg_key>path</arg_key><arg_value>README.md</arg_value></tool_call>',
        "FINAL_ANSWER: read it",
    ])
    agent.step("read the readme")
    second = agent.prompts[1]
    assert "TOOL_RESULT[file_read]" in second, "tool result was dropped from the loop context"


def test_prior_turns_ride_along():
    agent = RecordingAgent(["FINAL_ANSWER: first", "FINAL_ANSWER: second"])
    agent.step("first question")
    agent.step("now refactor that")
    second_prompt = agent.prompts[1]
    assert "first question" in second_prompt, "prior user turn missing from follow-up prompt"
    assert "first" in second_prompt, "prior assistant turn missing from follow-up prompt"


def test_turn_tokens_are_per_turn():
    agent = RecordingAgent(["FINAL_ANSWER: a", "FINAL_ANSWER: b"])
    first = agent.step("q1")
    second = agent.step("q2")
    assert first.tokens == 7 and second.tokens == 7, "tokens leaked across turns"
    assert agent.total_tokens == 14, "session total must accumulate"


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
