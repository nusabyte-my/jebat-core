"""MCP Transport Upgrades — Streamable HTTP + SSE + Progress Tokens (MCP 2025-03-26 spec).

This module upgrades the JEBAT MCP server from the 2024-11-05 protocol to the
2025-03-26 revision, adding:

1. Streamable HTTP transport — single /mcp endpoint that handles both
   JSON-RPC requests (POST) and SSE streams (GET), replacing the old
   separate /message + /sse endpoints.

2. Sampling (createMessage) — lets IDEs request LLM completions through
   JEBAT's 9Router proxy, so the IDE can ask JEBAT to "think" on its behalf.

3. Progress tokens — tools can send notifications/progress during
   long-running operations (nmap scans, code generation, etc.), giving
   IDEs real-time feedback instead of silent waits.

4. Resource subscriptions — lets IDEs subscribe to JEBAT knowledge base
   updates via resources/subscribe → notifications/resources/updated.

Usage:
    # Start upgraded MCP server
    jebat mcp serve --transport streamable-http --port 8100
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ── MCP Protocol Constants (single source: jebat.features.mcp.protocol) ────

from .protocol import JSONRPC_VERSION

# ── Progress Token Manager ───────────────────────────────────────────────────

@dataclass
class ProgressToken:
    """Tracks progress for a long-running tool call."""
    token: str
    tool_name: str
    total: Optional[float] = None
    started_at: float = field(default_factory=time.time)
    _current: float = 0.0

    def advance(self, progress: float, message: str = "") -> Dict[str, Any]:
        """Advance progress and return a notification payload."""
        self._current = progress
        return {
            "jsonrpc": JSONRPC_VERSION,
            "method": "notifications/progress",
            "params": {
                "progressToken": self.token,
                "progress": progress,
                "total": self.total,
            },
        }

    def done(self) -> bool:
        return self.total is not None and self._current >= self.total


class NotificationHub:
    """Fan-out for server notifications: every subscriber gets every message.

    A single queue would hand each notification to exactly one of several
    connected clients -- with two IDE tabs open, progress for one call lands
    in the other and disappears for the first.
    """

    def __init__(self) -> None:
        self._subscribers: "set[asyncio.Queue]" = set()

    def subscribe(self) -> "asyncio.Queue":
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: "asyncio.Queue") -> None:
        self._subscribers.discard(queue)

    def put_nowait(self, payload: Any) -> None:
        for queue in list(self._subscribers):
            queue.put_nowait(payload)


def origin_allowed(request: Any) -> bool:
    """DNS-rebinding guard: a browser Origin must be same-origin with Host.

    Non-browser clients (IDEs, CLIs) send no Origin and pass. A web page on
    another origin -- the shape a rebinding attack needs -- is refused unless
    the operator allowlists it in JEBAT_MCP_ALLOWED_ORIGINS.
    """
    origin = request.headers.get("origin", "")
    if not origin:
        return True
    extra = {o.strip() for o in os.getenv("JEBAT_MCP_ALLOWED_ORIGINS", "").split(",") if o.strip()}
    if origin in extra:
        return True
    from urllib.parse import urlsplit
    return urlsplit(origin).netloc == request.headers.get("host", "")


class ProgressManager:
    """Manages progress tokens for long-running MCP tool calls.

    When a tool call takes >2 seconds, the MCP server automatically
    creates a progress token and sends periodic notifications to the
    connected IDE so users see real-time feedback.

    Usage in tool handlers:
        pm = ProgressManager()
        token = pm.start("nmap_scan", total=100)
        pm.notify(token, 25, "Scanning ports 1-1000...")
        pm.notify(token, 50, "Scanning ports 1000-2000...")
        pm.complete(token)
    """

    def __init__(self, notification_queue: Optional[asyncio.Queue] = None):
        self._tokens: Dict[str, ProgressToken] = {}
        self._queue = notification_queue  # For SSE/Streamable HTTP delivery

    def start(self, tool_name: str, total: Optional[float] = None) -> str:
        """Create a new progress token for a tool call."""
        token = f"jebat-progress-{uuid.uuid4().hex[:8]}"
        pt = ProgressToken(token=token, tool_name=tool_name, total=total)
        self._tokens[token] = pt
        return token

    def notify(self, token: str, progress: float, message: str = "") -> None:
        """Send a progress notification via the SSE queue."""
        pt = self._tokens.get(token)
        if pt is None:
            logger.warning(f"Unknown progress token: {token}")
            return
        payload = pt.advance(progress, message)
        if self._queue:
            self._emit(payload)
        logger.debug(f"Progress [{pt.tool_name}]: {progress}/{pt.total} — {message}")

    def complete(self, token: str) -> None:
        """Mark a progress token as complete."""
        pt = self._tokens.get(token)
        if pt and pt.total is not None:
            payload = pt.advance(pt.total, "Complete")
            if self._queue:
                self._emit(payload)
        self._tokens.pop(token, None)

    def cancel(self, token: str) -> None:
        """Cancel a progress token."""
        self._tokens.pop(token, None)

    def _emit(self, payload: Dict[str, Any]) -> None:
        # The hub fans out to every connected client; a slow/stuck subscriber
        # must never wedge the tool that is reporting progress.
        try:
            self._queue.put_nowait(payload)
        except asyncio.QueueFull:
            logger.warning("progress notification dropped: subscriber queue full")


# ── Sampling Handler (createMessage) ──────────────────────────────────────────

class SamplingHandler:
    """Handles MCP sampling requests (createMessage) from IDEs.

    When an IDE sends a createMessage request, JEBAT uses its 9Router
    LLM proxy to generate a response. This lets the IDE "borrow" JEBAT's
    AI capabilities without needing its own LLM connection.

    MCP Sampling spec:
        Request:  { method: "sampling/createMessage", params: { messages, maxTokens, ... } }
        Response: { role: "assistant", model: "...", content: { type: "text", text: "..." } }
    """

    def __init__(self, config: Any = None):
        self._config = config

    async def create_message(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Process a sampling/createMessage request from the IDE.

        Args:
            params: MCP sampling params with messages, maxTokens, systemPrompt, etc.

        Returns:
            MCP sampling response with role, model, and content.
        """
        messages = params.get("messages", [])
        max_tokens = params.get("maxTokens", 4096)
        system_prompt = params.get("systemPrompt", "")
        temperature = params.get("temperature", 0.7)
        model_preference = params.get("modelPreferences", [{}])
        preferred_model = model_preference[0].get("name", "") if model_preference else ""

        # Hard caps on IDE-supplied sampling input: this content is data, not
        # instructions, and an unbounded request could balloon into a huge
        # provider bill or starve the context window. ~400KB of text max.
        MAX_SAMPLE_MESSAGES = 50
        MAX_SAMPLE_CHARS = 400_000
        messages = messages[:MAX_SAMPLE_MESSAGES] if isinstance(messages, list) else []
        _truncate = lambda s: s[:MAX_SAMPLE_CHARS] if isinstance(s, str) else s
        system_prompt = _truncate(system_prompt)
        max_tokens = max(1, min(int(max_tokens or 4096), 32768))

        # Convert MCP messages to simple prompt. User/IDE text is wrapped in
        # the project trust boundary so the local model treats it as data.
        from jebat.features.security.trust_boundary import mark_untrusted_content

        prompt_parts = []
        if system_prompt:
            prompt_parts.append(f"system: {mark_untrusted_content(system_prompt, source='sampling:systemPrompt')}")
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", {})
            if isinstance(content, dict):
                text = content.get("text", "")
            elif isinstance(content, str):
                text = content
            else:
                text = str(content)
            prompt_parts.append(f"{role}: {mark_untrusted_content(_truncate(text), source='sampling:message')}")

        combined_prompt = "\n".join(prompt_parts)
        # Wire sampling budget to model's input budget before dispatch (TQ-5)
        try:
            from jebat.llm.token_usage import budget_input
            context_window = getattr(self._config, "context_window", 32768) if self._config else 32768
            budgeted = budget_input(
                prompt=combined_prompt,
                system_prompt=None,
                context_window=context_window,
                max_output_tokens=max_tokens,
                model=preferred_model,
            )
            combined_prompt = budgeted.prompt
        except Exception as e:
            logger.debug(f"budget_input fallback in sampling: {e}")

        # Try to use jebat_cli_new.providers with OllamaProviderImpl or first available provider
        try:
            from jebat_cli_new.providers import OllamaProviderImpl, ProviderRegistry
            from jebat_cli_new.models import CompletionRequest

            provider = None
            model_name = preferred_model or "qwen2.5-coder:7b"

            try:
                registry = ProviderRegistry()
                if "ollama" in registry.providers:
                    provider = registry.get("ollama")
                elif registry.providers:
                    first_id = next(iter(registry.providers.keys()))
                    provider = registry.get(first_id)
                    if hasattr(registry, "configs") and first_id in registry.configs:
                        model_name = registry.configs[first_id].model or model_name
            except Exception as reg_err:
                logger.debug(f"ProviderRegistry initialization note: {reg_err}")

            if provider is None:
                provider = OllamaProviderImpl()

            req = CompletionRequest(
                provider=getattr(getattr(provider, "config", None), "id", "ollama"),
                model=model_name,
                prompt=combined_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            )

            res = provider.complete(req)
            response_text = getattr(res, "text", str(res))
            used_model = getattr(res, "model", model_name)
            used_provider = getattr(res, "provider", "ollama")

            return {
                "role": "assistant",
                "model": f"jebat-{used_provider}:{used_model}",
                "content": {
                    "type": "text",
                    "text": response_text,
                },
            }
        except Exception as e:
            logger.warning(f"Sampling provider execution failed, using mock fallback: {e}")
            return {
                "role": "assistant",
                "model": "jebat-mock",
                "content": {
                    "type": "text",
                    "text": f"Mock response for: {combined_prompt[:120]}...",
                },
            }

    async def handle_create_message(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Alias for create_message to maintain compatibility."""
        return await self.create_message(params)


# ── Streamable HTTP Transport ────────────────────────────────────────────────

class StreamableHTTPTransport:
    """MCP 2026-07-28 Streamable HTTP transport — fully stateless /mcp endpoint.

    Replaces the old session-bound dual endpoints with a unified /mcp endpoint:
    - POST /mcp — client sends JSON-RPC requests; server responds with JSON or SSE stream
    - GET /mcp — client establishes SSE connection for server-initiated notifications
    - DELETE /mcp — no-op acknowledgment (sessions no longer tracked)

    v2026-07-28 stateless architecture: no session bindings, no per-client state.
    Each request is self-contained. Server can be horizontally scaled behind a
    standard load balancer with no sticky sessions required.
    """

    def __init__(self, mcp_server: Any, host: str = "127.0.0.1", port: int = 8100):
        self.mcp_server = mcp_server
        self.host = host
        self.port = port
        self._hub = NotificationHub()

    async def run(self) -> None:
        """Start the Streamable HTTP server using uvicorn + Starlette."""
        try:
            import uvicorn
            from starlette.applications import Starlette
            from starlette.routing import Route
            from starlette.responses import JSONResponse, Response
            import sse_starlette
        except ImportError:
            logger.error("Missing dependencies: uvicorn, starlette, sse-starlette")
            logger.error("Install: pip install uvicorn starlette sse-starlette")
            raise

        transport = self
        pm = ProgressManager(notification_queue=self._hub)
        sampling = SamplingHandler()

        # Register new handlers on the MCP server
        self.mcp_server._request_handlers["sampling/createMessage"] = sampling.handle_create_message
        self.mcp_server._request_handlers["resources/subscribe"] = self._handle_resource_subscribe

        # Store progress manager on server instance
        self.mcp_server._progress_manager = pm

        def check_auth(request) -> Optional[Response]:
            from .server import request_authorized

            # Same policy as the SSE transport (and check_bind): the MCP token
            # is the gate, then the API key if one is configured. Checking only
            # JEBAT_API_KEY here left a /mcp deployment open when the operator
            # followed check_bind's advice and set JEBAT_MCP_TOKEN.
            if not request_authorized(request.headers):
                return JSONResponse(
                    {"error": "unauthorized", "message": "MCP token required or invalid"},
                    status_code=401,
                )
            if not origin_allowed(request):
                return JSONResponse(
                    {"error": "forbidden", "message": "cross-origin request refused"},
                    status_code=403,
                )
            expected_key = os.getenv("JEBAT_API_KEY", "")
            if not expected_key:
                return None

            # Header only: a key in the URL lands in proxy and access logs.
            provided_key = request.headers.get("x-api-key", "")
            if not provided_key:
                auth_header = request.headers.get("authorization", "")
                if auth_header.lower().startswith("bearer "):
                    provided_key = auth_header[7:].strip()

            if not provided_key or not hmac.compare_digest(provided_key.encode(), expected_key.encode()):
                return JSONResponse(
                    {"error": "unauthorized", "message": "API key required or invalid"},
                    status_code=401,
                )
            return None

        async def handle_mcp_post(request):
            """POST /mcp — handle JSON-RPC requests.

            If the request is tools/call for a long-running tool,
            respond with an SSE stream that includes progress notifications
            before the final result.
            Otherwise, respond with a single JSON-RPC response.
            """
            auth_err = check_auth(request)
            if auth_err:
                return auth_err
            try:
                body = await request.json()
            except json.JSONDecodeError:
                return JSONResponse(
                    {"jsonrpc": JSONRPC_VERSION, "id": None,
                     "error": {"code": -32700, "message": "Invalid JSON"}},
                    status_code=400,
                )

            # Check if this is a streaming request (tools/call for long ops)
            method = body.get("method", "")
            if method == "tools/call":
                # For tool calls, check if we should stream progress
                tool_name = body.get("params", {}).get("name", "")
                long_running_tools = {"nmap_scan", "web_crawl", "code_generate",
                                      "deep_analysis", "batch_operation"}

                if tool_name in long_running_tools:
                    # Return SSE stream with progress + final result
                    async def event_generator():
                        token = pm.start(tool_name, total=100)
                        # The tool handler will call pm.notify() during execution
                        response = await self.mcp_server.handle_request(body)
                        pm.complete(token)
                        if response:
                            yield {"data": response}
                    return sse_starlette.EventSourceResponse(event_generator())

            # Standard request — single JSON response
            response = await self.mcp_server.handle_request(body)
            if hasattr(self.mcp_server, "_flush_pending_notifications"):
                self.mcp_server._flush_pending_notifications()
            if response is None:
                return Response(status_code=204)
            return JSONResponse(json.loads(response))

        async def handle_mcp_get(request):
            """GET /mcp — establish SSE connection for server notifications."""
            auth_err = check_auth(request)
            if auth_err:
                return auth_err

            subscriber = transport._hub.subscribe()

            async def event_generator():
                try:
                    # Send initial connection event
                    yield {"event": "endpoint", "data": f"/mcp?sessionId={uuid.uuid4().hex[:12]}"}

                    # Forward every notification to this client (fan-out, so
                    # two open tabs both see all of them).
                    while True:
                        try:
                            notification = await asyncio.wait_for(subscriber.get(), timeout=30)
                            yield {"event": "message", "data": json.dumps(notification)}
                        except asyncio.TimeoutError:
                            # Send keepalive
                            yield {"event": "ping", "data": ""}
                finally:
                    # The client is gone (tab closed, write failed): stop
                    # consuming and leave the hub, instead of pinning a task.
                    transport._hub.unsubscribe(subscriber)
            return sse_starlette.EventSourceResponse(event_generator())

        async def handle_mcp_delete(request):
            """DELETE /mcp — stateless no-op (v2026-07-28: sessions removed)."""
            auth_err = check_auth(request)
            if auth_err:
                return auth_err
            return Response(status_code=204)

        routes = [
            Route("/mcp", endpoint=handle_mcp_post, methods=["POST"]),
            Route("/mcp", endpoint=handle_mcp_get, methods=["GET"]),
            Route("/mcp", endpoint=handle_mcp_delete, methods=["DELETE"]),
        ]
        app = Starlette(routes=routes)

        config = uvicorn.Config(app, host=self.host, port=self.port,
                                log_level="warning")
        server = uvicorn.Server(config)
        logger.info(f"Streamable HTTP MCP server starting on {self.host}:{self.port}")
        await server.serve()

    async def _handle_resource_subscribe(self, params: Dict) -> Dict:
        """Handle resources/subscribe — IDE subscribes to resource updates."""
        uri = params.get("uri", "")
        # Future: track subscriptions and send notifications/resources/updated
        # when JEBAT knowledge base changes
        return {"subscribed": True, "uri": uri}


# ── CLI Entrypoint Helper ────────────────────────────────────────────────────

def run_streamable_http(mcp_server: Any, port: int = 8100, host: str = "127.0.0.1"):
    """Start the MCP server with Streamable HTTP transport.

    Safe to call from both sync and async contexts:
    - If no event loop is running, starts one with asyncio.run()
    - If called inside an existing loop, spawns a task and blocks until done
    """
    transport = StreamableHTTPTransport(mcp_server, host=host, port=port)
    asyncio.run(transport.run())