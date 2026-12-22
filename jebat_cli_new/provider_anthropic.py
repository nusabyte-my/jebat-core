"""
JEBAT — Anthropic provider implementation (stdlib urllib, no deps).
"""

from __future__ import annotations

import json, time, urllib.request
from typing import Callable, Optional

from jebat_cli_new.models import ProviderConfig, CompletionRequest, CompletionResponse, resolve_api_key

# Reasoning effort -> extended-thinking token budget. "off"/"auto"/unknown
# send no thinking block at all.
_THINKING_BUDGET = {
    "minimal": 1024,
    "low": 2048,
    "medium": 4096,
    "high": 8192,
    "xhigh": 16384,
    "max": 32768,
}


class AnthropicProviderImpl:
    def __init__(self, config: ProviderConfig):
        self.config = config
        self.api_base = (config.api_base or "https://api.anthropic.com").rstrip("/")
        self.api_key = resolve_api_key(config)

    def complete(self, request: CompletionRequest) -> CompletionResponse:
        url = f"{self.api_base}/v1/messages"
        native = bool(request.messages or request.tool_schemas)
        if native:
            from jebat_cli_new.function_calling import (
                anthropic_messages, anthropic_tools, anthropic_tool_calls, anthropic_usage,
            )

            system_text, convo = anthropic_messages(
                request.messages or [{"role": "user", "content": request.prompt}])
            body = {
                "model": request.model or self.config.model,
                "max_tokens": request.max_tokens,
                "messages": convo,
                "temperature": request.temperature,
            }
            if system_text:
                # Prompt caching: the system block is identical every turn
                # (banner, skills, tool docs), so cache it and pay for it once.
                body["system"] = [{"type": "text", "text": system_text,
                                   "cache_control": {"type": "ephemeral"}}]
            if request.tool_schemas:
                tools = anthropic_tools(request.tool_schemas)
                # The tool schemas are stable too: cache through the last one.
                if tools:
                    tools[-1]["cache_control"] = {"type": "ephemeral"}
                body["tools"] = tools
        else:
            body = {
                "model": request.model or self.config.model,
                "max_tokens": request.max_tokens,
                "messages": [{"role": "user", "content": request.prompt}],
                "temperature": request.temperature,
            }
        # Extended thinking: a reasoning budget in tokens. The API caps it
        # below max_tokens and requires temperature 1 while it is active.
        budget = _THINKING_BUDGET.get((request.thinking or "").lower())
        if budget:
            body["thinking"] = {"type": "enabled", "budget_tokens": min(budget, max(1024, request.max_tokens // 2))}
            body["temperature"] = 1
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            "x-api-key": self.api_key,
        }

        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        latency_ms = int((time.perf_counter() - t0) * 1000)

        if native:
            content = raw.get("content") or []
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
            return CompletionResponse(
                text=text,
                model=raw.get("model", request.model),
                provider=self.config.id,
                tokens_used=anthropic_usage(raw.get("usage")),
                latency_ms=latency_ms,
                tool_calls=anthropic_tool_calls(content),
            )

        text = raw["content"][0]["text"] if raw.get("content") else ""
        usage = raw.get("usage", {})
        tokens = usage.get("input_tokens", 0) + usage.get("output_tokens", 0)

        return CompletionResponse(
            text=text,
            model=raw.get("model", request.model),
            provider=self.config.id,
            tokens_used=tokens,
            latency_ms=latency_ms,
        )

    def complete_stream(
        self,
        request: CompletionRequest,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> CompletionResponse:
        """Stream tokens via the Messages SSE API.

        Anthropic emits `content_block_delta` events whose delta carries
        `text_delta` (thinking deltas use a different type and are skipped).
        """
        url = f"{self.api_base}/v1/messages"
        body = {
            "model": request.model or self.config.model,
            "max_tokens": request.max_tokens,
            "messages": [{"role": "user", "content": request.prompt}],
            "temperature": request.temperature,
            "stream": True,
        }
        budget = _THINKING_BUDGET.get((request.thinking or "").lower())
        if budget:
            body["thinking"] = {"type": "enabled", "budget_tokens": min(budget, max(1024, request.max_tokens // 2))}
            body["temperature"] = 1
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            "x-api-key": self.api_key,
        }
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        t0 = time.perf_counter()
        collected: list[str] = []
        stream_usage: dict = {}
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    if event.get("type") == "content_block_delta":
                        text = (event.get("delta") or {}).get("text", "")
                        if text:
                            collected.append(text)
                            if on_token:
                                on_token(text)
                    elif event.get("type") == "message_delta":
                        # Final usage rides on message_delta.
                        stream_usage.update(event.get("usage") or {})
                    elif event.get("type") == "message_stop":
                        break
        except Exception as e:
            collected.append(f"[Stream Error: {e}]")
        full_text = "".join(collected).strip()
        from jebat_cli_new.function_calling import anthropic_usage

        return CompletionResponse(
            text=full_text,
            model=request.model or self.config.model,
            provider=self.config.id,
            tokens_used=anthropic_usage(stream_usage) or len(full_text.split()),
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
