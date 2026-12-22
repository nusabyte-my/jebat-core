"""The rate limiter, context tracker and retry policy actually run.

All three existed but were never wired: the limiter was display-only, the
tracker was never fed, and a transient provider error ended the turn.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new.models import CompletionResponse  # noqa: E402


def test_rate_limiter_blocks_after_limit():
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    agent.rate_limiter = J.RateLimiter(max_per_minute=2)
    calls = []

    class Impl:
        def complete(self, req):
            calls.append(1)
            return CompletionResponse(text="ok", model="m", provider="x")

    agent._provider_impl = lambda cfg: Impl()
    cfg = J.ProviderConfig(id="x", name="X", api_base="http://localhost", kind="openai", model="m")
    agent._call_llm([{"role": "user", "content": "a"}])
    agent._call_llm([{"role": "user", "content": "b"}])
    try:
        agent._call_llm([{"role": "user", "content": "c"}])
        raise AssertionError("third call should have been rate limited")
    except J.ProviderError as exc:
        assert "rate limit" in str(exc).lower()
    assert len(calls) == 2, "a refused call must never reach the provider"


def test_retry_backs_off_then_succeeds(monkeypatch):
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    agent.rate_limiter = J.RateLimiter(max_per_minute=1000)
    monkeypatch.setattr("time.sleep", lambda s: None)
    attempts = []

    class Impl:
        def complete(self, req):
            attempts.append(1)
            if len(attempts) < 3:
                raise TimeoutError("timed out")
            return CompletionResponse(text="ok", model="m", provider="x")

    agent._provider_impl = lambda cfg: Impl()
    resp = agent._call_llm([{"role": "user", "content": "a"}])
    assert resp.text == "ok"
    assert len(attempts) == 3


def test_non_retryable_error_fails_fast(monkeypatch):
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)
    agent.rate_limiter = J.RateLimiter(max_per_minute=1000)
    monkeypatch.setattr("time.sleep", lambda s: None)
    attempts = []

    class Impl:
        def complete(self, req):
            attempts.append(1)
            raise ValueError("invalid api key")

    agent._provider_impl = lambda cfg: Impl()
    try:
        agent._call_llm([{"role": "user", "content": "a"}])
        raise AssertionError("should raise")
    except J.ProviderError:
        pass
    assert len(attempts) == 1, "a non-transient error must not be retried"


def test_context_tracker_records_tool_activity(tmp_path):
    agent = J.Agent(registry=J.ProviderRegistry(), yolo=True)

    class Impl:
        def complete(self, req):
            return CompletionResponse(
                text=f'<tool_call>read_file<arg_key>path</arg_key>'
                     f'<arg_value>{tmp_path / "a.py"}</arg_value></tool_call>',
                model="m", provider="x")

    agent._provider_impl = lambda cfg: Impl()
    (tmp_path / "a.py").write_text("x = 1\n")
    agent.step("read it")
    tracker = agent.context_tracker
    assert tracker.tools_used and tracker.tools_used[0]["name"] == "read_file"
    assert str(tmp_path / "a.py") in tracker.files_read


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
