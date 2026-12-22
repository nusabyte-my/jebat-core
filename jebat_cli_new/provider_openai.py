"""
JEBAT — OpenAI provider implementation (stdlib urllib, no deps).
"""

from __future__ import annotations
import json, time, urllib.request
from typing import Callable, Optional

from jebat_cli_new.models import ProviderConfig, CompletionRequest, CompletionResponse, resolve_api_key, BROWSER_UA


def read_openai_sse(resp, on_token=None, usage_out: dict | None = None) -> str:
    """Collect an OpenAI-style chat SSE stream, yielding content deltas.

    Shared by every OpenAI-compatible adapter (OpenAI, GitHub Models) so
    there is one stream reader, not one per provider. A slow model pausing
    mid-stream is not a dead stream: give up only after several stalls.
    When usage_out is a dict, the stream's final `usage` block (when the API
    sends one) is written into it, so callers report real token counts.
    """
    collected: list[str] = []
    stalls = 0
    while True:
        try:
            raw_line = resp.readline()
        except TimeoutError:
            stalls += 1
            if stalls > 3:
                raise
            continue
        if not raw_line:
            break
        stalls = 0
        line = raw_line.decode("utf-8").strip()
        if not line or not line.startswith("data:"):
            continue
        payload_str = line[5:].strip()
        if payload_str == "[DONE]":
            break
        try:
            chunk = json.loads(payload_str)
            if usage_out is not None and chunk.get("usage"):
                usage_out.update(chunk["usage"])
            choices = chunk.get("choices", [])
            if choices:
                content = choices[0].get("delta", {}).get("content", "")
                if content:
                    collected.append(content)
                    if on_token:
                        on_token(content)
        except Exception:
            continue
    return "".join(collected).strip()



def openai_native_body(request: CompletionRequest, model: str | None = None) -> dict:
    """Request body for the native tool-calling path (any OpenAI-compatible API)."""
    from jebat_cli_new.function_calling import openai_messages, openai_tools

    body = {
        "model": model or request.model,
        "messages": openai_messages(request.messages or
                                    [{"role": "user", "content": request.prompt}]),
        "temperature": request.temperature,
        "max_tokens": request.max_tokens,
        "stream": False,
    }
    if request.tool_schemas:
        body["tools"] = openai_tools(request.tool_schemas)
    return body


def openai_native_response(raw: dict, provider: str, request: CompletionRequest) -> CompletionResponse:
    """Parse a native tool-calling reply (any OpenAI-compatible API)."""
    from jebat_cli_new.function_calling import openai_tool_calls, openai_usage

    msg = raw["choices"][0]["message"]
    return CompletionResponse(
        text=msg.get("content") or "",
        model=raw.get("model", request.model),
        provider=provider,
        tokens_used=openai_usage(raw.get("usage")),
        latency_ms=0,
        tool_calls=openai_tool_calls(msg),
    )


class OpenAIProviderImpl:
    def __init__(self, config: ProviderConfig):
        self.config = config
        self.api_base = (config.api_base or "https://api.openai.com/v1").rstrip("/")
        self.api_key = resolve_api_key(config)

    def complete(self, request: CompletionRequest) -> CompletionResponse:
        url = f"{self.api_base}/chat/completions"
        native = bool(request.messages or request.tool_schemas)
        if native:
            body = openai_native_body(request)
        else:
            body = {
                "model": request.model or self.config.model,
                "messages": [{"role": "user", "content": request.prompt}],
                "temperature": request.temperature,
                "max_tokens": request.max_tokens,
                "stream": False,
            }
        headers = {"Content-Type": "application/json", "User-Agent": BROWSER_UA}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        latency_ms = int((time.perf_counter() - t0) * 1000)

        if native:
            out = openai_native_response(raw, self.config.id, request)
            out.latency_ms = latency_ms
            return out

        text = raw["choices"][0]["message"]["content"]
        usage = raw.get("usage", {})
        tokens = usage.get("total_tokens", 0)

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
        """Stream completion tokens in real-time via SSE."""
        url = f"{self.api_base}/chat/completions"
        body = {
            "model": request.model or self.config.model,
            "messages": [{"role": "user", "content": request.prompt}],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": True,
        }
        headers = {"Content-Type": "application/json", "User-Agent": BROWSER_UA}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        t0 = time.perf_counter()
        _usage: dict = {}

        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                full_text = read_openai_sse(resp, on_token, _usage)
        except Exception as e:
            full_text = f"[Stream Error: {e}]"

        latency_ms = int((time.perf_counter() - t0) * 1000)
        return CompletionResponse(
            text=full_text,
            model=request.model or self.config.model,
            provider=self.config.id,
            tokens_used=(_usage.get("total_tokens") or len(full_text.split())),
            latency_ms=latency_ms,
        )
