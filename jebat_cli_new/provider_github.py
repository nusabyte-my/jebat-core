"""
JEBAT — GitHub Models provider implementation (OpenAI-compatible).
"""

from __future__ import annotations

import json, time, urllib.request
from typing import Callable, Optional

from jebat_cli_new.models import ProviderConfig, CompletionRequest, CompletionResponse, resolve_api_key
from jebat_cli_new.provider_openai import read_openai_sse


class GitHubModelsProviderImpl:
    def __init__(self, config: ProviderConfig):
        self.config = config
        self.api_base = (config.api_base or "https://models.github.ai/inference").rstrip("/")
        self.api_key = resolve_api_key(config)

    def complete(self, request: CompletionRequest) -> CompletionResponse:
        url = f"{self.api_base}/chat/completions"
        native = bool(request.messages or request.tool_schemas)
        if native:
            from jebat_cli_new.provider_openai import openai_native_body, openai_native_response

            body = openai_native_body(request, model=request.model or self.config.model)
        else:
            body = {
                "model": request.model or self.config.model,
                "messages": [{"role": "user", "content": request.prompt}],
                "temperature": request.temperature,
                "max_tokens": request.max_tokens,
                "stream": False,
            }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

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
        """Stream tokens: GitHub Models speaks the OpenAI SSE dialect."""
        url = f"{self.api_base}/chat/completions"
        body = {
            "model": request.model or self.config.model,
            "messages": [{"role": "user", "content": request.prompt}],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": True,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        t0 = time.perf_counter()
        _usage: dict = {}
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                full_text = read_openai_sse(resp, on_token, _usage)
        except Exception as e:
            full_text = f"[Stream Error: {e}]"
        return CompletionResponse(
            text=full_text,
            model=request.model or self.config.model,
            provider=self.config.id,
            tokens_used=(_usage.get("total_tokens") or len(full_text.split())),
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
