"""Streaming adapters: one SSE reader, every provider that can stream.

Only OpenAI streamed before; the REPL never passed a callback, so the
interactive console always waited for the full answer. These tests feed
fake HTTP responses through each adapter's stream path.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new.models import CompletionRequest, ProviderConfig  # noqa: E402
from jebat_cli_new.provider_anthropic import AnthropicProviderImpl  # noqa: E402
from jebat_cli_new.provider_github import GitHubModelsProviderImpl  # noqa: E402
from jebat_cli_new.provider_openai import read_openai_sse  # noqa: E402


class FakeResp(io.BytesIO):
    """Just enough of an urllib response: iterate lines / readline."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _openai_lines(*texts):
    out = ""
    for t in texts:
        out += "data: " + json.dumps({"choices": [{"delta": {"content": t}}]}) + "\n"
    out += "data: [DONE]\n"
    return out.encode()


def test_shared_sse_reader_collects_and_emits():
    got = []
    text = read_openai_sse(FakeResp(_openai_lines("Hel", "lo")), on_token=got.append)
    assert text == "Hello"
    assert got == ["Hel", "lo"]


def test_shared_sse_reader_skips_noise():
    raw = b'event: ping\ndata: {"choices": []}\ndata: not json\ndata: [DONE]\n'
    assert read_openai_sse(FakeResp(raw)) == ""


def test_github_models_streams(monkeypatch):
    cfg = ProviderConfig(id="github", name="GitHub", api_key="k", kind="github")
    impl = GitHubModelsProviderImpl(cfg)
    monkeypatch.setattr("urllib.request.urlopen",
                        lambda req, timeout=None: FakeResp(_openai_lines("a", "b")))
    got = []
    resp = impl.complete_stream(CompletionRequest(provider="github", model="m", prompt="p"),
                                on_token=got.append)
    assert resp.text == "ab" and got == ["a", "b"]


def test_anthropic_streams_text_deltas(monkeypatch):
    cfg = ProviderConfig(id="anthropic", name="Anthropic", api_key="k", kind="anthropic")
    impl = AnthropicProviderImpl(cfg)
    events = [
        {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hmm"}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi "}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "there"}},
        {"type": "message_stop"},
    ]
    raw = "".join("data: " + json.dumps(e) + "\n" for e in events).encode()
    monkeypatch.setattr("urllib.request.urlopen",
                        lambda req, timeout=None: FakeResp(raw))
    got = []
    resp = impl.complete_stream(CompletionRequest(provider="anthropic", model="m", prompt="p"),
                                on_token=got.append)
    assert resp.text == "Hi there"
    assert got == ["Hi ", "there"], "thinking deltas must not be shown as answer text"


def test_request_carries_thinking_level():
    cfg = ProviderConfig(id="x", name="X", kind="openai", model="m")
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    agent.thinking_level = "high"
    seen = {}

    class Impl:
        def complete(self, req):
            seen["thinking"] = req.thinking
            from jebat_cli_new.models import CompletionResponse
            return CompletionResponse(text="ok", model="m", provider="x")

    agent._provider_impl = lambda cfg: Impl()
    agent._complete_with(cfg, "prompt", "m")
    assert seen["thinking"] == "high"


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
