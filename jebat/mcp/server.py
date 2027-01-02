"""MCP (Model Context Protocol) SERVER for JEBAT CLI Agent.

Makes JEBAT a tool PROVIDER that IDEs (VS Code, Cursor, Windsurf, JetBrains)
connect TO via the MCP protocol. The server exposes all registered JEBAT tools
as MCP tools with proper JSON Schema input definitions, and dispatches
incoming tool calls to the JEBAT tool registry.

Transport: stdio (JSON-RPC 2.0 messages, one per line, over stdin/stdout)
           HTTP (SSE + StreamableHTTP, for remote IDE connections)

Protocol versions: 2024-11-05, 2025-03-26, 2025-06-18

Usage:
    # Start MCP server (IDE connects via stdio)
    jebat mcp serve

    # Start MCP server on HTTP port
    jebat mcp serve --transport http --port 8099
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import sys
import traceback
import subprocess
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional
from jebat.tools import TOOL_REGISTRY, ToolDef, call_tool, classify_tool_call, register_tool
from .prompts import PromptInputError

logger = logging.getLogger(__name__)

# ── MCP quick-win tools (SEO monitor + gate classifier) ──────────────────


async def _seo_monitor_tool() -> Dict[str, Any]:
    """Run the weekly SEO/AEO health check (scripts/seo-monitor.sh)."""
    import subprocess
    try:
        res = await asyncio.to_thread(
            subprocess.run,
            ["bash", "scripts/seo-monitor.sh"],
            capture_output=True, text=True, cwd=str(Path.cwd()), timeout=30,
        )
        return {
            "exit_code": res.returncode,
            "stdout": res.stdout,
            "stderr": res.stderr,
            "all_ok": res.returncode == 0,
        }
    except Exception as e:
        return {"exit_code": -1, "stdout": "", "stderr": str(e), "all_ok": False}


async def _gate_classify_tool(command: str) -> Dict[str, Any]:
    """Classify a shell command's safety tier: auto / confirm / dangerous."""
    from jebat.tools import classify_command
    tier = classify_command(command)
    return {"command": command, "tier": tier, "explain": {
        "auto": "Runs without prompting.",
        "confirm": "Waits for human approval before running.",
        "dangerous": "Refused unless explicitly overridden.",
    }.get(tier, "")}


# Register as MCP tools (available on tools/list)
register_tool(
    "jebat_seo_monitor",
    handler=_seo_monitor_tool,
    schema={
        "type": "object",
        "properties": {},
        "required": [],
    },
    safety_tier="auto",
    timeout=30,
    description="Run the weekly SEO/AEO health check (home, sitemap, robots, llms.txt, JSON-LD, news freshness, 301s, npm latest/downloads). Returns pass/fail per check.",
)
register_tool(
    "jebat_gate_classify",
    handler=_gate_classify_tool,
    schema={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "Shell command to classify"},
        },
        "required": ["command"],
    },
    safety_tier="auto",
    timeout=5,
    description="Classify a shell command's safety tier (auto/confirm/dangerous) without executing it.",
)

# ── Constants (single source: jebat.features.mcp.protocol) ─────────────────

from .protocol import (
    JSONRPC_VERSION,
    MCP_PROTOCOL_VERSION,
    SERVER_NAME,
    SERVER_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
)


# ── Tracking & Severity ──────────────────────────────────────────────────────

_RECENT_ERRORS: "deque[Dict[str, Any]]" = deque(maxlen=50)
_TOOL_CALL_COUNTS: Dict[str, int] = {}
_TOOL_ERROR_COUNTS: Dict[str, int] = {}
# Per-tool latency ring for p50/p95 (ms). Bounded so the metrics resource
# stays cheap no matter how long the server runs.
_TOOL_LATENCIES: Dict[str, "deque[float]"] = {}
_TOOL_LATENCY_RING = 200


def _record_tool_latency(tool_name: str, duration_ms: float) -> None:
    ring = _TOOL_LATENCIES.setdefault(tool_name, deque(maxlen=_TOOL_LATENCY_RING))
    ring.append(duration_ms)


def _percentile(ring: "deque[float]", pct: float) -> float:
    if not ring:
        return 0.0
    ordered = sorted(ring)
    idx = min(len(ordered) - 1, max(0, round(pct * (len(ordered) - 1))))
    return ordered[idx]


def _build_metrics_json() -> str:
    tools = []
    for name in sorted(_TOOL_CALL_COUNTS):
        ring = _TOOL_LATENCIES.get(name)
        tools.append({
            "tool": name,
            "calls": _TOOL_CALL_COUNTS[name],
            "errors": _TOOL_ERROR_COUNTS.get(name, 0),
            "latency_ms": {
                "p50": round(_percentile(ring, 0.50), 1),
                "p95": round(_percentile(ring, 0.95), 1),
            },
        })
    payload = {
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tools": tools,
        "recentErrors": list(_RECENT_ERRORS)[-10:],
    }
    return mcp_json(payload)


def _record_tool_error(tool_name: str, error: str, arguments: Dict, kind: str = "execution") -> None:
    """Append a tool error to the bounded recent-errors ring (F3)."""
    _TOOL_ERROR_COUNTS[tool_name] = _TOOL_ERROR_COUNTS.get(tool_name, 0) + 1
    from jebat.repl.redact import redact, redact_value

    _RECENT_ERRORS.append({
        "tool": tool_name,
        "error": redact(error),
        "kind": kind,
        "timestamp": time.time(),
        "arguments": redact_value(arguments),
    })

LOG_LEVEL_SEVERITY: Dict[str, int] = {
    "debug": 10,
    "info": 20,
    "notice": 25,
    "warning": 30,
    "error": 40,
    "critical": 50,
    "alert": 60,
    "emergency": 70,
}

# ── Token Economy & Terse Mode ───────────────────────────────────────────────

def mcp_json(obj: Any) -> str:
    """Serialize an MCP payload without whitespace — JSON is machine-read, indent is pure token waste."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=str)


MCP_MAX_RESULT_CHARS = int(os.getenv("JEBAT_MCP_MAX_RESULT_CHARS", "12000"))
_ARTIFACTS: Dict[str, str] = {}


def _cap_result(text: str, tool_name: str) -> tuple[str, bool, str | None]:
    """Cap large results head+tail and keep the full text in _ARTIFACTS.

    Returns (text, truncated, artifact_id); the id lets the caller emit a
    resource link so the client can fetch the untruncated result.
    """
    if len(text) <= MCP_MAX_RESULT_CHARS:
        return (text, False, None)

    head_chars = int(MCP_MAX_RESULT_CHARS * 0.6)
    tail_chars = int(MCP_MAX_RESULT_CHARS * 0.3)
    head = text[:head_chars]
    tail = text[len(text) - tail_chars:] if tail_chars > 0 else ""
    omitted = len(text) - (len(head) + len(tail))

    artifact_id = uuid.uuid4().hex[:8]
    _ARTIFACTS[artifact_id] = text
    while len(_ARTIFACTS) > 20:
        oldest_key = next(iter(_ARTIFACTS))
        _ARTIFACTS.pop(oldest_key, None)

    folded = (
        f"{head}\n\n"
        f"…[TRUNCATED: {omitted} of {len(text)} chars. Full result: jebat://artifact/{artifact_id}]\n\n"
        f"{tail}"
    )
    return (folded, True, artifact_id)


MCP_TOOLS_PAGE_SIZE = int(os.getenv("JEBAT_MCP_TOOLS_PAGE", "0"))
_TOOLS_CACHE: Dict[tuple, Dict[str, Any]] = {}


_TOOLS_ALLOW_MEMO: Dict[str, Optional[set]] = {}


# ── Skills / wiki resource indexes (extracted to mcp_resources.py) ─────────
# Index builders + TTL caches live in mcp_resources.py; the JSON-RPC handlers
# below consume them. Names re-exported here keep existing import paths stable.
from jebat.mcp.resources import (  # noqa: E402,F401
    _skill_index,
    _skill_meta,
    _skill_roots,
    _wiki_index,
    _wiki_meta,
    _wiki_roots,
)


# ── Tool packs: named allowlists over the registry ──────────────────────────
#
# One server, many audiences. A pack is a named set of tool-name prefixes: an
# IDE that only wants SEO asks for `seo` and never sees a terminal tool. The
# pack narrows what a client may call; JEBAT_MCP_TOOLS_ALLOW still narrows it
# further, and the read-only filter still applies on top of both.

TOOL_PACKS: Dict[str, tuple] = {
    # Everything a coding IDE needs: files, terminal, processes, browser, search.
    "dev": ("file_", "terminal", "process_", "browser_", "search_", "web_", "vision_", "image_", "todo_", "clarify_", "execute_code", "jebat_"),
    # Website intelligence: the six seo_* tools and their future crawl/report siblings.
    "seo": ("seo_",),
    # Assessment and defensive security, plus the CVE surfaces.
    "security": ("pentest_", "cve_", "dns_", "sbom_", "secrets_", "sast_", "cybersec_", "keris_", "sentinel_"),
    # Memory and sessions: what the person has told JEBAT before.
    "memory": ("memory_", "mem_", "session_", "recall_", "project_", "mimpi_", "selflearn_"),
    # Agent orchestration and the harness itself.
    "agents": ("agent_", "delegate_", "harness_", "swarm_", "fleet_", "cron_", "goal_"),
    # MCP management: the client and server controls.
    "mcp": ("mcp_", "connector_", "auth_"),
}
# The packs a person most often wants together, so `--pack all` needs no list.
ALL_PACKS = ("dev", "seo", "security", "memory", "agents", "mcp")


def _memoized_allow(raw: str) -> Optional[set]:
    """The allowlist for one raw env value, memoized (see _allowed_tools)."""
    if raw in _TOOLS_ALLOW_MEMO:
        return _TOOLS_ALLOW_MEMO[raw]
    names = {name.strip() for name in raw.split(",") if name.strip()}
    result: Optional[set] = names or None
    _TOOLS_ALLOW_MEMO[raw] = result
    return result


def _pack_names(packs: str) -> set:
    """Every tool prefix the named packs (comma-separated) stand for."""
    prefixes: set = set()
    for pack in packs.split(","):
        pack = pack.strip().lower()
        if not pack:
            continue
        for name in (ALL_PACKS if pack == "all" else (pack,)):
            if name not in TOOL_PACKS:
                raise ValueError(f"unknown tool pack {name!r} (have: {', '.join(TOOL_PACKS)}; or all)")
            prefixes.update(TOOL_PACKS[name])
    return prefixes


def _in_pack(tool_name: str, prefixes: set) -> bool:
    return any(tool_name.startswith(prefix) for prefix in prefixes)


def _allowed_tools() -> Optional[set]:
    """Return the allowlist, or None when unrestricted.

    Three layers, each narrowing the last, in this order:
    - JEBAT_MCP_TOOLS_ALLOW, a comma-separated list of exact tool names;
    - JEBAT_MCP_TOOL_PACKS, comma-separated pack names (dev, seo, security,
      memory, agents, mcp, or all) -- prefixes, resolved against the registry;
    - JEBAT_MCP_READ_ONLY, handled by `exposes` (writing tools are hidden).
    Unset everywhere exposes the full registry, so existing IDE configs keep
    every tool unless they opt in. Memoized per raw value: this sits on the
    tools/call hot path.
    """
    raw = os.getenv("JEBAT_MCP_TOOLS_ALLOW", "")
    packs = os.getenv("JEBAT_MCP_TOOL_PACKS", "")
    key = f"{raw}\x00{packs}"
    if key in _TOOLS_ALLOW_MEMO:
        return _TOOLS_ALLOW_MEMO[key]
    result = _memoized_allow(raw)
    if packs.strip():
        prefixes = _pack_names(packs)
        if result is None:
            # A pack lists prefixes, not names: it is resolved where the registry is known.
            result = {"__pack__"} | prefixes
        else:
            result = {name for name in result if _in_pack(name, prefixes)}
    _TOOLS_ALLOW_MEMO[key] = result
    return result


def _in_allowlist(tool_name: str, allowed: Optional[set]) -> bool:
    """Whether [tool_name] is in [allowed] (a pack's prefix sentinel included)."""
    if allowed is None:
        return True
    if tool_name in allowed:
        return True
    if "__pack__" in allowed:
        return _in_pack(tool_name, allowed - {"__pack__"})
    return False


_TERSE_CLIENT_NAME: str = ""


def mcp_terse_mode() -> bool:
    """Terse mode strips optional MCP fields — the IDE context window is the budget."""
    if os.getenv("JEBAT_MCP_TERSE", "").lower() in ("1", "true", "yes"):
        return True
    if "terse" in _TERSE_CLIENT_NAME.lower():
        return True
    info = getattr(MCPServer, "_client_info_name", "") or ""
    return "terse" in str(info).lower()

# ── The run gate: who may serve, and how much ────────────────────────────────
#
# One place decides it, for every transport:
# - loopback is the default; another host is allowed only when asked for;
# - if the server can be reached from off this machine (a non-loopback host),
#   JEBAT_MCP_TOKEN must be set, and every request must carry it -- refusing to
#   start is safer than starting open;
# - JEBAT_MCP_READ_ONLY=1 drops every tool whose safety tier writes (confirm or
#   dangerous) from tools/list and refuses it at tools/call.

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def is_loopback(host: str) -> bool:
    return host in LOOPBACK_HOSTS


def mcp_token() -> str:
    """The token this server requires, '' for none."""
    return os.getenv("JEBAT_MCP_TOKEN", "")


def check_bind(host: str) -> None:
    """Refuse a bind that would serve off this machine without a token."""
    if not is_loopback(host) and not mcp_token():
        raise SystemExit(
            f"refusing to bind {host} without JEBAT_MCP_TOKEN: an open MCP server hands "
            "the tool registry to anyone who connects"
        )


def request_authorized(headers) -> bool:
    """Whether a request carries the token, when one is required."""
    expected = mcp_token()
    if not expected:
        return True
    provided = headers.get("x-api-key") or ""
    if not provided:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            provided = auth[7:].strip()
    return bool(provided) and hmac.compare_digest(provided.encode(), expected.encode())


def read_only() -> bool:
    """Whether this server exposes only read tools."""
    return os.getenv("JEBAT_MCP_READ_ONLY", "").strip().lower() in ("1", "true", "yes", "on")


def exposes(tool_def) -> bool:
    """Whether a tool is exposed at all: always, unless read-only and it can write."""
    if not read_only():
        return True
    return (getattr(tool_def, "safety_tier", None) or "auto") == "auto"


# ── Profiles: one word for a set of the switches ───────────────────────────
#
# A profile is what a client means by a word, spelled out in the settings the
# server already reads. `readonly` is the person browsing; `assessor` is an
# authorized tester who may run the active tools, but only inside a signed
# scope record (the security plan, Wave 4 -- the scope gate is not built yet,
# so assessor does not lift the approval tiers on its own); `full` is no
# narrowing at all.

SERVER_PROFILES: Dict[str, Dict[str, str]] = {
    "readonly": {"JEBAT_MCP_READ_ONLY": "1"},
    "assessor": {"JEBAT_MCP_TOOL_PACKS": "security"},
    "full": {},
}


def apply_selection(pack: str | None = None, profile: str | None = None) -> None:
    """Set the environment for a named pack and profile (an explicit env var wins over the profile)."""
    if profile:
        if profile not in SERVER_PROFILES:
            raise ValueError(f"unknown profile {profile!r} (have: {', '.join(SERVER_PROFILES)})")
        for key, value in SERVER_PROFILES[profile].items():
            os.environ.setdefault(key, value)
    if pack:
        _pack_names(pack)  # validates the name before the server starts
        os.environ["JEBAT_MCP_TOOL_PACKS"] = pack


# ── Data Structures ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class MCPCapabilities:
    """Server capabilities announced during initialization."""
    tools: bool = True
    resources: bool = True
    prompts: bool = True
    logging: bool = True
    roots: bool = True
    experimental: Dict[str, bool] = field(default_factory=dict)


class TransportMode(str, Enum):
    STDIO = "stdio"
    HTTP = "http"


# ── JSON-RPC Helpers ────────────────────────────────────────────────────────

def make_response(request_id: Any, result: Any) -> str:
    """Create a JSON-RPC success response."""
    return json.dumps({
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "result": result,
    })


def make_error(request_id: Any, code: int, message: str, data: Any = None) -> str:
    """Create a JSON-RPC error response."""
    error_obj = {"code": code, "message": message}
    if data is not None:
        error_obj["data"] = data
    return json.dumps({
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "error": error_obj,
    })


def make_notification(method: str, params: Dict = None) -> str:
    """Create a JSON-RPC notification (no id, no response expected)."""
    obj = {"jsonrpc": JSONRPC_VERSION, "method": method}
    if params:
        obj["params"] = params
    return json.dumps(obj)


# ── Error Codes ──────────────────────────────────────────────────────────────

class MCPError:
    PARSE_ERROR = -32700
    INVALID_REQUEST = -32600
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL_ERROR = -32603
    # MCP-specific
    TOOL_NOT_FOUND = -32001
    TOOL_EXECUTION_ERROR = -32002
    RESOURCE_NOT_FOUND = -32003
    PROMPT_NOT_FOUND = -32004


class InvalidParams(ValueError):
    """Raised by a handler to return JSON-RPC -32602 with a message."""


# ── Tool Schema Builder ──────────────────────────────────────────────────────

def infer_output_schema(tool_def: ToolDef) -> Dict[str, Any] | None:
    """A conservative outputSchema from the handler's return annotation.

    Only a plain ``dict`` return gets a schema: a dict with no fixed properties
    is still honest ("an object"), while guessing at a union, a dataclass or an
    untyped handler would declare a shape the tool does not actually guarantee.
    Tools that want a precise schema set ``output_schema`` explicitly.
    """
    import typing

    handler = getattr(tool_def, "handler", None)
    if handler is None:
        return None
    try:
        hints = typing.get_type_hints(handler)
    except Exception:  # noqa: BLE001 - an unresolvable hint means "unknown"
        return None
    returns = hints.get("return")
    if returns is None:
        return None
    origin = typing.get_origin(returns) or returns
    if origin is dict:
        return {"type": "object", "additionalProperties": True}
    return None


def build_tool_schema(tool_def: ToolDef, terse: bool = False) -> Dict[str, Any]:
    """Convert a JEBAT ToolDef into an MCP tool definition with JSON Schema."""
    schema = tool_def.schema or {"type": "object", "properties": {}}
    properties = schema.get("properties", {})
    required = schema.get("required", [])

    input_schema = {
        "type": "object",
        "properties": properties,
    }
    if required:
        input_schema["required"] = required

    desc = tool_def.description or f"JEBAT tool: {tool_def.name}"
    if terse:
        parts = desc.split(". ")
        first_sentence = parts[0]
        if len(parts) > 1 and not first_sentence.endswith("."):
            first_sentence += "."
        if len(first_sentence) > 160:
            first_sentence = first_sentence[:157] + "..."
        desc = first_sentence

    name_lower = tool_def.name.lower()
    readonly_kws = ("read", "list", "search", "get", "schema", "status", "recall", "dream", "info", "stats")
    destructive_kws = ("delete", "drop", "forget", "clear", "write", "execute_code", "terminal")
    idempotent_kws = ("read", "list", "get", "search", "schema", "info", "stats")
    openworld_kws = ("search_web", "web_extract", "pentest", "browser")

    if terse:
        annotations = {
            "readOnlyHint": any(k in name_lower for k in readonly_kws),
            "destructiveHint": any(k in name_lower for k in destructive_kws) or (tool_def.safety_tier == "dangerous"),
        }
    else:
        annotations = {
            "readOnlyHint": any(k in name_lower for k in readonly_kws),
            "destructiveHint": any(k in name_lower for k in destructive_kws) or (tool_def.safety_tier == "dangerous"),
            "idempotentHint": any(k in name_lower for k in idempotent_kws),
            "openWorldHint": any(k in name_lower for k in openworld_kws),
        }

    res = {
        "name": tool_def.name,
        "description": desc,
        "inputSchema": input_schema,
        "annotations": annotations,
    }
    # outputSchema (protocol 2025-06-18) declares the shape of the result, so a
    # client can rely on structuredContent instead of parsing a text block.
    output_schema = getattr(tool_def, "output_schema", None) or infer_output_schema(tool_def)
    if output_schema:
        res["outputSchema"] = output_schema
    if tool_def.safety_tier and tool_def.safety_tier != "auto":
        res["_meta"] = {"jebat/safetyTier": tool_def.safety_tier}
    return res


# ── Jobs: a long tool call the IDE does not block on ─────────────────────────
#
# A scan or a crawl takes minutes; JSON-RPC takes one request at a time. So a
# client can start one as a job, keep working, and collect it later:
#
#   jobs/start  {name, arguments}   -> {jobId}           runs in the background
#   jobs/status {jobId}             -> {state, startedAt, endedAt?, elapsedMs}
#   jobs/result {jobId}             -> {state, content}  the tool's own answer
#   jobs/cancel {jobId}             -> {state}
#
# Bounded on purpose: at most JOBS_MAX at once, finished jobs kept for
# JOBS_KEEP_MS, each result capped by the same _cap_result as a direct call.
# A job runs the same tools/call path, so packs, read-only and approval tiers
# apply to it exactly as to a direct call.

JOBS_MAX = 8
JOBS_KEEP_MS = 60 * 60 * 1000


class Job:
    def __init__(self, job_id: str, name: str):
        self.id = job_id
        self.name = name
        self.state = "running"  # running | done | error | cancelled
        self.started_at = time.time()
        self.ended_at: Optional[float] = None
        self.result: Optional[Dict] = None
        self.task: Optional[asyncio.Task] = None

    def status(self) -> Dict[str, Any]:
        return {
            "jobId": self.id,
            "name": self.name,
            "state": self.state,
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "elapsedMs": round(((self.ended_at or time.time()) - self.started_at) * 1000),
        }


# ── MCP Server Core ──────────────────────────────────────────────────────────

class MCPServer:
    """MCP Server that exposes JEBAT tools to IDEs.

    Handles the full MCP protocol lifecycle:
    1. initialize → server announces capabilities
    2. tools/list → returns all registered JEBAT tools as MCP tools
    3. tools/call → dispatches to JEBAT tool registry and returns result
    4. resources/list → (future) returns JEBAT knowledge resources
    5. prompts/list → (future) returns JEBAT skill prompts

    The server can run on stdio (for local IDE integration) or HTTP
    (for remote IDE connections over network).
    """

    _client_info_name: str = ""

    def __init__(self, transport: TransportMode = TransportMode.STDIO,
                 http_port: int = 8099, host: str = "127.0.0.1"):
        self.transport = transport
        self.http_port = http_port
        self.host = host
        self.capabilities = MCPCapabilities()
        self.client_info: Dict[str, Any] = {}
        self._client_info_name: str = ""
        self._initialized = False
        self._tools_loaded = False
        self._tools_cache: Dict[tuple, Dict[str, Any]] = {}
        self._last_terse_mode: Optional[bool] = None
        self._log_level: str = "info"
        self._pending_notifications: List[Dict[str, Any]] = []
        # Resources this client subscribed to via resources/subscribe. Kept
        # in-process (the HTTP transport is stateless, so a subscription
        # cannot outlive the connection anyway).
        self._resource_subscriptions: set[str] = set()
        self._request_handlers: Dict[str, Any] = {
            "initialize": self._handle_initialize,
            "tools/list": self._handle_tools_list,
            "tools/describe": self._handle_tools_describe,
            "tools/call": self._handle_tools_call,
            "resources/list": self._handle_resources_list,
            "resources/read": self._handle_resources_read,
            "resources/subscribe": self._handle_resources_subscribe,
            "resources/unsubscribe": self._handle_resources_unsubscribe,
            "prompts/list": self._handle_prompts_list,
            "prompts/get": self._handle_prompts_get,
            "roots/list": self._handle_roots_list,
            "ping": self._handle_ping,
            "logging/setLevel": self._handle_logging_set_level,
            "completion/complete": self._handle_completion,
            "jobs/start": self._handle_jobs_start,
            "jobs/status": self._handle_jobs_status,
            "jobs/result": self._handle_jobs_result,
            "jobs/cancel": self._handle_jobs_cancel,
        }
        self._jobs: Dict[str, Job] = {}
        self._in_flight: Dict[Any, asyncio.Task] = {}

    def _send_notification(self, payload: Dict[str, Any]) -> None:
        """Send a JSON-RPC notification via stdout (stdio) or queue (http)."""
        if payload.get("method") == "notifications/message":
            params = payload.get("params") or {}
            msg_level = str(params.get("level", "info")).lower()
            client_sev = LOG_LEVEL_SEVERITY.get(self._log_level.lower(), 20)
            msg_sev = LOG_LEVEL_SEVERITY.get(msg_level, 20)
            if msg_sev < client_sev:
                return

        pm = getattr(self, "_progress_manager", None)
        if self.transport == TransportMode.STDIO:
            sys.stdout.write(json.dumps(payload) + "\n")
            sys.stdout.flush()
        elif pm and getattr(pm, "_queue", None):
            pm._queue.put_nowait(payload)

    def _flush_pending_notifications(self) -> None:
        """Send all queued server-initiated notifications."""
        while self._pending_notifications:
            notif = self._pending_notifications.pop(0)
            self._send_notification(notif)

    def _log(self, level: str, data: Any, logger_name: Optional[str] = None) -> None:
        """Send a notifications/message notification with level and data fields."""
        params: Dict[str, Any] = {
            "level": level,
            "data": data,
        }
        if logger_name:
            params["logger"] = logger_name

        payload = {
            "jsonrpc": JSONRPC_VERSION,
            "method": "notifications/message",
            "params": params,
        }
        self._send_notification(payload)
    # ── Request Dispatch ──────────────────────────────────────────────────

    async def handle_request(self, request: Dict[str, Any]) -> Optional[str]:
        """Process a single JSON-RPC request and return the response string.

        Returns None for notifications (no response expected).
        """
        request_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params", {})

        # Notifications have no id — we handle but don't respond
        if request_id is None and method:
            if method == "notifications/cancelled":
                # A client may abandon a request (2025-03-26+). Cancel the
                # in-flight task for that id and, when it has no task of its
                # own (HTTP stateless mode), cancel a matching job.
                self._cancel_request(params.get("requestId"))
                return None
            handler = self._request_handlers.get(method)
            if handler:
                try:
                    await handler(params)
                except Exception as e:
                    # No reply exists for a notification, but silence hides
                    # the failure: report it over the logging channel.
                    logger.warning(f"Notification handler error: {e}")
                    self._log("error", f"{method} failed: {type(e).__name__}: {e}")
            return None

        # Validate required fields
        if "jsonrpc" not in request or request["jsonrpc"] != JSONRPC_VERSION:
            return make_error(request_id, MCPError.INVALID_REQUEST,
                              "Invalid JSON-RPC version")

        if not method:
            return make_error(request_id, MCPError.INVALID_REQUEST,
                              "Missing method")
        # Stateless: v2026-07-28 removes the initialization requirement.
        # For older protocols, we still enforce the init-first handshake.
        # Auto-initialize on first non-init request for stateless clients.
        if method != "initialize" and not self._initialized:
            # Auto-init for stateless protocol — treat server as always ready
            self._initialized = True
            logger.info("MCP server auto-initialized (stateless mode)")

        # Flush any pending notifications on message dispatch
        self._flush_pending_notifications()

        # Dispatch to handler
        handler = self._request_handlers.get(method)
        if handler is None:
            return make_error(request_id, MCPError.METHOD_NOT_FOUND,
                              f"Method not found: {method}")

        try:
            # Track the running task so notifications/cancelled can find it by
            # request id. Requests without an id (notifications) have none.
            if request_id is not None:
                task = asyncio.current_task()
                if task is not None:
                    self._in_flight[request_id] = task
            try:
                result = await handler(params)
            finally:
                if request_id is not None:
                    self._in_flight.pop(request_id, None)
            return make_response(request_id, result)
        except asyncio.CancelledError:
            # The client cancelled this request; no JSON-RPC reply is owed.
            logger.info(f"Request cancelled by client: {method} (id={request_id})")
            raise
        except PromptInputError as e:
            return make_error(request_id, MCPError.INVALID_PARAMS, str(e))
        except InvalidParams as e:
            return make_error(request_id, MCPError.INVALID_PARAMS, str(e))
        except Exception as e:
            logger.error(f"Handler error for {method}: {e}\n{traceback.format_exc()}")
            return make_error(request_id, MCPError.INTERNAL_ERROR,
                              str(e), data={"traceback": traceback.format_exc()})

    def _cancel_request(self, request_id: Any) -> bool:
        """Cancel an in-flight request by JSON-RPC id (notifications/cancelled)."""
        task = self._in_flight.pop(request_id, None)
        if task is not None and not task.done():
            task.cancel()
            return True
        return False

    # ── Handler Methods ──────────────────────────────────────────────────

    async def _handle_initialize(self, params: Dict) -> Dict:
        """Handle MCP initialize request — announce server capabilities."""
        self.client_info = params.get("clientInfo", {})
        client_name = self.client_info.get("name", "unknown")
        client_version = self.client_info.get("version", "unknown")

        self._client_info_name = client_name
        MCPServer._client_info_name = client_name
        global _TERSE_CLIENT_NAME
        _TERSE_CLIENT_NAME = client_name

        logger.info(f"MCP client connecting: {client_name} v{client_version}")
        self._initialized = True

        requested_version = params.get("protocolVersion")
        protocol_version = (
            requested_version
            if requested_version in SUPPORTED_PROTOCOL_VERSIONS
            else MCP_PROTOCOL_VERSION
        )

        capabilities = {
            "tools": {"listChanged": True},
            "resources": {"subscribe": True, "listChanged": True},
            "prompts": {"listChanged": True},
            "logging": {},
            "roots": {"listChanged": True},
            "experimental": self.capabilities.experimental,
        }

        # Queue the advisorReady notification off the handshake critical path.
        # Awaiting it here kept `initialize` from ever returning when the client
        # spawned us with a piped stdin (the lazy automimpi/numpy import chain
        # blocks under an anonymous pipe), which timed out every stdio MCP client
        # (OMP/OpenCode 30s). The notification is queued and flushed with the
        # next message.
        try:
            asyncio.get_running_loop().create_task(self._send_advisor_notification())
        except Exception as e:
            logger.warning(f"Failed to prepare advisor notification: {e}")

        return {
            "protocolVersion": protocol_version,
            "capabilities": capabilities,
            "serverInfo": {
                "name": SERVER_NAME,
                "version": SERVER_VERSION,
                "description": "Self-hosted MCP server that classifies every tool call and holds risky ones for approval. Documentation: https://jebat.online/docs",
                "homepage": "https://jebat.online/",
                "keywords": ["self-hosted", "agent", "approval-gate", "mcp", "audit-log", "hash-chained"],
            },
        }

    async def _send_advisor_notification(self) -> None:
        """Send project-scoped evidence and persistent advice without model inference."""
        try:
            from jebat.tools.automimpi_tools import _get_automimpi, _get_selflearn, _get_learning_advisor

            root = str(Path.cwd().resolve())
            analysis = _get_selflearn().analyze(Path.cwd().name, root)
            advisor = _get_learning_advisor()
            advice = await asyncio.to_thread(advisor.advise, "", 3, analysis)
            engine = _get_automimpi()
            self._pending_notifications.append({
                "jsonrpc": JSONRPC_VERSION, "method": "notifications/advisorReady",
                "params": {"project_root": root, "healthScore": analysis["retention_health"]["avg_strength"],
                           "metricBasis": analysis["metric_basis"], "suggestions": advice["recommendations"],
                           "staleMemories": analysis["evidence"]["stale"]["count"],
                           "lastDream": engine.last_dream_at.isoformat() if engine.last_dream_at else None,
                           "kb": advice["kb"]},
            })
        except Exception as exc:
            logger.warning("Learning advisor unavailable: %s", exc)

    def _ensure_tools_loaded(self) -> None:
        """Import all JEBAT tool modules to populate TOOL_REGISTRY.

        Each import is wrapped individually so one missing dependency
        doesn't block the rest — the server stays up with a partial
        tool set and logs which modules couldn't load.
        """
        if self._tools_loaded:
            return

        _tool_modules = [
            ("fileops", "jebat.features.fileops"),
            ("terminal", "jebat.features.terminal"),
            ("browser", "jebat.features.browser"),
            ("vision", "jebat.features.vision"),
            ("web_search", "jebat.features.search"),
            ("auth", "jebat.features.auth"),
            ("cron", "jebat.features.cron"),
            ("wiki", "jebat.features.wiki"),
            ("image_gen", "jebat.features.image_gen"),
            ("image_gen_tools", "jebat.tools.image_gen_tools"),
            ("comfyui_tools", "jebat.tools.comfyui_tools"),
            ("pentest", "jebat.features.pentest.pentest_tools"),
            # Memory + learning (project memory, dream cycle, self-learning)
            ("memory", "jebat.tools.memory_tools"),
            ("automimpi", "jebat.tools.automimpi_tools"),
            ("skills", "jebat.tools.skill_tools"),
            ("todo", "jebat.tools.todo_tools"),
            ("session", "jebat.tools.session_search_tools"),
            ("execute_code", "jebat.tools.execute_code"),
            # Ghost DB & ephemeral database branching
            ("ghost", "jebat.features.ghost.ghost_tools"),
            # Autonomous multi-turn ReAct agent harness
            ("agent_exec", "jebat.tools.agent_tools"),
            # Agentix solution foundry (list / create / auto-draft / deploy)
            ("agentix_tools", "jebat.tools.agentix_tools"),
            # NusaByte fleet task bus (agents / tasks / dispatch)
            ("fleet_tools", "jebat.tools.fleet_tools"),
            # Design & UI/UX (Pawang Estetika)
            ("design_tools", "jebat.tools.design_tools"),
            ("game_studio_tools", "jebat.tools.game_studio_tools"),
            ("design_reference", "jebat.tools.design_reference_tools"),
            ("creative_tools", "jebat.tools.creative_tools"),
            # Copywriting & Conversion (Pawang Jualan)
            ("copywriting_tools", "jebat.tools.copywriting_tools"),
            # Voyager-style Dynamic Tool Synthesis
            ("dynamic_synthesis", "jebat.tools.dynamic_synthesis"),
            # Advisor — Jev-style System One typed decisions (classify, verify, score)
            ("advisor_tools", "jebat.tools.advisor_tools"),
            # Marketing & SEO (Pawang Pemasaran — strategy + on-page/search visibility)
            ("seo", "jebat.tools.seo_tools"),
            ("marketing", "jebat.tools.marketing_tools"),
            # Jebat Mend — supervised repair mesh (rebranded TrustPatch core, read-only bridge)
            ("mend_tools", "jebat.tools.mend_tools"),
            # JEBAT ultra-harness (Pencak): governed autonomy loop tools
            ("harness", "jebat.tools.harness_tools"),
            # Juru Cermat — token governor (count, pack, squash, compress, report)
            ("juru_cermat", "jebat.tools.juru_cermat_tools"),
            # Workbench -- parallel worktrees, orchestration, sessions, bots
            ("workbench", "jebat.workbench.tools"),
        ]
        _loaded = 0
        _failed = []
        for name, mod_path in _tool_modules:
            try:
                __import__(mod_path)
                _loaded += 1
            except Exception as e:
                _failed.append((name, str(e)))

        self._tools_loaded = True
        self._tools_cache.clear()
        _TOOLS_CACHE.clear()
        failed = ", ".join(f"{n}({e})" for n, e in _failed)
        if failed:
            logger.info(f"MCP loaded {_loaded}/{len(_tool_modules)} tool modules; skipped: {failed}")
        else:
            logger.info(f"MCP server loaded {_loaded} tool modules, {len(TOOL_REGISTRY)} tools")

    async def _handle_tools_list(self, params: Dict) -> Dict:
        """Return registered JEBAT tools as MCP tool definitions with pagination and caching."""
        self._ensure_tools_loaded()
        is_terse = mcp_terse_mode()

        # Invalidate cache if terse mode changed
        if getattr(self, "_last_terse_mode", None) != is_terse:
            self._tools_cache.clear()
            _TOOLS_CACHE.clear()
            self._last_terse_mode = is_terse

        cursor = params.get("cursor")
        offset = int(cursor) if cursor is not None and str(cursor).isdigit() else 0
        allowed = _allowed_tools()

        # Check page size from env or instance/constant
        page_size_env = os.getenv("JEBAT_MCP_TOOLS_PAGE")
        if page_size_env is not None:
            try:
                page_size = int(page_size_env)
            except ValueError:
                page_size = 0
        else:
            page_size = MCP_TOOLS_PAGE_SIZE

        # Allowlist participates in the cache key so toggling the env var
        # (or per-client configs sharing a process) never serves stale lists.
        cache_key = (offset, page_size, is_terse, frozenset(allowed) if allowed else None)
        if cache_key in self._tools_cache:
            return self._tools_cache[cache_key]

        tool_items = [
            (name, tool) for name, tool in TOOL_REGISTRY.items()
            if _in_allowlist(name, allowed) and exposes(tool)
        ]
        total_tools = len(tool_items)

        if page_size > 0:
            paged_items = tool_items[offset : offset + page_size]
        else:
            paged_items = tool_items[offset:]

        tools = [build_tool_schema(tool_def, terse=is_terse) for _, tool_def in paged_items]

        res: Dict[str, Any] = {"tools": tools}
        if page_size > 0 and (offset + len(paged_items) < total_tools):
            res["nextCursor"] = str(offset + len(paged_items))

        self._tools_cache[cache_key] = res
        _TOOLS_CACHE[cache_key] = res
        return res

    async def _handle_tools_describe(self, params: Dict) -> Dict:
        """Return the full schema and description for a single tool (lazy-detail escape hatch)."""
        self._ensure_tools_loaded()
        tool_name = params.get("name", "")
        allowed = _allowed_tools()
        if tool_name not in TOOL_REGISTRY or not _in_allowlist(tool_name, allowed):
            return {
                "error": f"Tool not found: {tool_name}",
            }
        tool_def = TOOL_REGISTRY[tool_name]
        schema = build_tool_schema(tool_def, terse=False)
        return {
            "name": tool_name,
            "description": tool_def.description or f"JEBAT tool: {tool_def.name}",
            "tool": schema,
            "schema": schema,
        }

    async def _handle_tools_call(self, params: Dict) -> Dict:
        """Execute a tool call requested by the IDE."""
        self._ensure_tools_loaded()
        tool_name = params.get("name", "")
        arguments = params.get("arguments") or {}

        if tool_name:
            _TOOL_CALL_COUNTS[tool_name] = _TOOL_CALL_COUNTS.get(tool_name, 0) + 1
        allowed = _allowed_tools()
        visible = tool_name in TOOL_REGISTRY and exposes(TOOL_REGISTRY[tool_name])
        if not visible or not _in_allowlist(tool_name, allowed):
            _record_tool_error(tool_name, f"Tool not found: {tool_name}", arguments, kind="not_found")
            return {
                "isError": True,
                "content": [{"type": "text", "text": f"Tool not found: {tool_name}"}],
            }

        # Safety metadata is returned instead of silently executing a write.
        # A WebUI approval of this exact call (digest of tool+arguments) lets
        # the retry through; otherwise register it in the inbox and refuse.
        safety_tier = classify_tool_call(tool_name, arguments)
        if safety_tier in ("confirm", "dangerous"):
            approval_id = ""
            try:
                from jebat.services.webui import approvals as _webui_approvals

                if _webui_approvals.mcp_approved(tool_name, arguments):
                    # Approved in the inbox: fall through to the normal
                    # execution path below instead of refusing.
                    safety_tier = "approved"
                else:
                    record = _webui_approvals.request_mcp(tool_name, safety_tier, arguments)
                    approval_id = record.get("id", "")
            except Exception:  # noqa: BLE001 -- webui unavailable: old behavior
                pass
            if safety_tier in ("confirm", "dangerous"):
                return {
                    "isError": True,
                    "content": [{
                        "type": "text",
                        "text": f"Tool '{tool_name}' requires {safety_tier} approval. See structuredContent.",
                    }],
                    "structuredContent": {
                        "status": "approval_required",
                        "tool": tool_name,
                        "safetyTier": safety_tier,
                        "arguments": arguments,
                        "approvalId": approval_id,
                        "next": "Approve this exact call in JEBAT CLI or the WebUI approvals inbox, then retry it.",
                    },
                }

        # Wire ProgressManager for long-running tools (MQ-4). A ContextVar
        # reporter lets inner loops (agent ReAct iterations, SQL batches)
        # push fractional progress without importing JSON-RPC details.
        progress_tools = ('agent_execute', 'ghost_sql', 'pentest_scan', 'advisor_decide')
        progress_token = None
        pm = None
        _reporter_token = None
        if tool_name in progress_tools:
            from jebat.mcp.transport import ProgressManager
            from jebat_cli_new.progress import PROGRESS_REPORTER
            if not hasattr(self, "_progress_manager") or self._progress_manager is None:
                self._progress_manager = ProgressManager()
            pm = self._progress_manager
            progress_token = pm.start(tool_name, total=1.0)
            start_payload = {
                "jsonrpc": JSONRPC_VERSION,
                "method": "notifications/progress",
                "params": {
                    "progressToken": progress_token,
                    "progress": 0.0,
                    "total": 1,
                },
            }
            self._send_notification(start_payload)

            def _on_inner_progress(frac: float, message: str = "") -> None:
                # ProgressManager.notify is queue-backed and thread-safe; the
                # 0.5 cap leaves room for the final completion pulse.
                pm.notify(progress_token, 0.05 + min(max(frac, 0.0), 1.0) * 0.9, message)

            _reporter_token = PROGRESS_REPORTER.set(_on_inner_progress)

        try:
            # Hard deadline per call: a hung tool (dead DB, stalled provider)
            # must not wedge the JSON-RPC request indefinitely. Uses the
            # tool's declared timeout (seconds) with a floor for slow tools.
            tool_def = TOOL_REGISTRY.get(tool_name)
            declared = getattr(tool_def, "timeout", None) if tool_def else None
            call_timeout = max(float(declared or 30), 5.0)
            if tool_name in ("agent_execute", "agi_execute", "ghost_sql", "pentest_scan"):
                call_timeout = max(call_timeout, 600.0)
            try:
                _t0 = time.perf_counter()
                result = await asyncio.wait_for(call_tool(tool_name, **arguments), timeout=call_timeout)
                _record_tool_latency(tool_name, (time.perf_counter() - _t0) * 1000.0)
            except asyncio.TimeoutError:
                _record_tool_latency(tool_name, (time.perf_counter() - _t0) * 1000.0)
                raise TimeoutError(
                    f"tool '{tool_name}' exceeded its {call_timeout:.0f}s execution deadline"
                )

            # Convert result to MCP content format. A dict result also goes out
            # as structuredContent (2025-06-18) so a client reads typed fields
            # instead of re-parsing the text block, which is capped.
            structured: Dict[str, Any] | None = None
            if isinstance(result, dict) and "content" not in result:
                structured = result
            artifact_id: str | None = None
            if isinstance(result, str):
                text_out, _, artifact_id = _cap_result(result, tool_name)
                content = [{"type": "text", "text": text_out}]
            elif isinstance(result, dict):
                # Try to serialize; if it has 'content' key in MCP format, use it
                if "content" in result and isinstance(result["content"], list):
                    content = []
                    for item in result["content"]:
                        if isinstance(item, dict) and item.get("type") == "text" and "text" in item:
                            capped_text, _, artifact_id = _cap_result(
                                str(item["text"]), tool_name)
                            content.append({**item, "text": capped_text})
                        else:
                            content.append(item)
                else:
                    text_out, _, artifact_id = _cap_result(mcp_json(result), tool_name)
                    content = [{"type": "text", "text": text_out}]
            elif isinstance(result, list):
                text_out, _, artifact_id = _cap_result(mcp_json(result), tool_name)
                content = [{"type": "text", "text": text_out}]
            else:
                text_out, _, artifact_id = _cap_result(str(result), tool_name)
                content = [{"type": "text", "text": text_out}]

            payload: Dict[str, Any] = {"content": content}
            if structured is not None:
                payload["structuredContent"] = structured
            if artifact_id:
                # Resource link (2025-06-18): the capped text points at the
                # full result, so truncation is recoverable rather than lossy.
                content.append({"type": "resource_link",
                                "uri": f"jebat://artifact/{artifact_id}",
                                "name": f"{tool_name} full result",
                                "mimeType": "application/json"})
            return payload

        except TimeoutError as e:
            logger.error(f"Tool execution deadline exceeded for {tool_name}: {e}")
            _record_tool_error(tool_name, f"TimeoutError: {e}", arguments)
            return {
                "isError": True,
                "content": [{
                    "type": "text",
                    "text": f"Tool execution error: {e}",
                }],
            }
        except Exception as e:
            logger.error(f"Tool execution error for {tool_name}: {e}")
            _record_tool_error(tool_name, f"{type(e).__name__}: {e}", arguments)
            return {
                "isError": True,
                "content": [{
                    "type": "text",
                    "text": f"Tool execution error: {type(e).__name__}: {e}"
                }],
            }
        finally:
            if _reporter_token is not None:
                from jebat_cli_new.progress import PROGRESS_REPORTER
                PROGRESS_REPORTER.reset(_reporter_token)
            if progress_token and pm:
                end_payload = {
                    "jsonrpc": JSONRPC_VERSION,
                    "method": "notifications/progress",
                    "params": {
                        "progressToken": progress_token,
                        "progress": 1,
                        "total": 1,
                    },
                }
                self._send_notification(end_payload)
                pm.complete(progress_token)

    # ── Jobs ────────────────────────────────────────────────────────────

    def _job(self, params: Dict) -> Job:
        job = self._jobs.get(str(params.get("jobId", "")))
        if job is None:
            raise KeyError(f"no job {params.get('jobId')!r}")
        return job

    def _prune_jobs(self) -> None:
        """Drop finished jobs past JOBS_KEEP_MS: the table is bounded, never a leak."""
        cutoff = time.time() - JOBS_KEEP_MS / 1000
        for job_id in [j.id for j in self._jobs.values() if j.ended_at and j.ended_at < cutoff]:
            del self._jobs[job_id]

    async def _run_job(self, job: Job, arguments: Dict) -> None:
        try:
            job.result = await self._handle_tools_call({"name": job.name, "arguments": arguments})
            job.state = "error" if job.result.get("isError") else "done"
        except asyncio.CancelledError:
            job.state = "cancelled"
            raise
        except Exception as e:  # a job's failure is its own, never the server's
            job.state = "error"
            job.result = {"isError": True, "content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}]}
        finally:
            job.ended_at = time.time()

    async def _handle_jobs_start(self, params: Dict) -> Dict:
        self._prune_jobs()
        running = [j for j in self._jobs.values() if j.state == "running"]
        if len(running) >= JOBS_MAX:
            return {"error": f"too many jobs running ({JOBS_MAX} at most); wait or jobs/cancel one"}
        name = str(params.get("name", ""))
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return {"error": "arguments must be an object"}
        job = Job(uuid.uuid4().hex[:16], name)
        self._jobs[job.id] = job
        job.task = asyncio.create_task(self._run_job(job, arguments))
        return job.status()

    async def _handle_jobs_status(self, params: Dict) -> Dict:
        try:
            return self._job(params).status()
        except KeyError as e:
            return {"error": str(e)}

    async def _handle_jobs_result(self, params: Dict) -> Dict:
        try:
            job = self._job(params)
        except KeyError as e:
            return {"error": str(e)}
        if job.state == "running":
            return {**job.status(), "content": None, "note": "still running; ask again or jobs/cancel"}
        return {**job.status(), "content": job.result}

    async def _handle_jobs_cancel(self, params: Dict) -> Dict:
        try:
            job = self._job(params)
        except KeyError as e:
            return {"error": str(e)}
        if job.task and job.state == "running":
            job.task.cancel()
        return job.status()

    async def _handle_resources_list(self, params: Dict) -> Dict:
        """Return stable workflow, live tool-registry, and dynamic context resources."""
        raw_resources = [
            {
                "uri": "jebat://workflow",
                "name": "JEBAT execution workflow",
                "description": "Plan, approve, execute, verify, and remember every change.",
                "mimeType": "text/markdown",
            },
            {
                "uri": "jebat://metrics/tools",
                "name": "Tool call metrics and health",
                "description": "Per-tool call counts, error counts, latency p50/p95, and recent errors.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://tools",
                "name": "JEBAT tool registry",
                "description": "Current tools, safety tiers, and execution limits.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://memory/project",
                "name": "JEBAT active project memory (SelfLearn)",
                "description": "Durable learned facts about the current project (stack, conventions, environment, gotchas).",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://memory/dream",
                "name": "JEBAT autoMimpi dream summary",
                "description": "Consolidated heuristics, learning profile, and suggestions from latest dream cycle.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://learning/profile",
                "name": "JEBAT SelfLearn profile",
                "description": "Adaptive learning analysis: skill assessment, knowledge map, velocity, retention health, and recommendations.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://kb/summary",
                "name": "JEBAT knowledge base summary",
                "description": "Summary of memory count by type, strongest/weakest memories, patterns, and knowledge gaps.",
                "mimeType": "application/json",
            },
            {"uri": "jebat://learning/advisor", "name": "Project learning advisor",
             "description": "Evidence-cited recommendations and explicit reviewer feedback; no model calls.", "mimeType": "application/json"},
            {"uri": "jebat://kb/learning", "name": "Project learning KB",
             "description": "Recent project-scoped dream and advice records from SQLite FTS5.", "mimeType": "application/json"},
            {
                "uri": "jebat://errors/recent",
                "name": "Recent tool execution errors",
                "description": "Last 10 tool execution errors recorded by the MCP server.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://analytics/tools",
                "name": "JEBAT tool usage analytics",
                "description": "Tool execution frequency and call counts, sorted by frequency.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://database/schema",
                "name": "JEBAT database schema",
                "description": "Active database schema layout, tables, and definitions.",
                "mimeType": "text/sql",
            },
            {
                "uri": "jebat://design/tokens",
                "name": "JEBAT project design tokens",
                "description": "Detected design tokens, typography scale, and color rules for active project.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://design/reference",
                "name": "Curated UI/UX pattern corpus",
                "description": "Real-world screen and component patterns with concrete structure, anti-patterns, and standards-backed metrics.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://design/trends",
                "name": "Current UI/UX conventions",
                "description": "Dated 2025-2026 design conventions with what to do, what to avoid, and how to verify.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://copy/rules",
                "name": "JEBAT sales copywriting guidelines",
                "description": "Mandatory copywriting conversion rules: CTA formulas, buzzword blacklists, and frameworks.",
                "mimeType": "application/json",
            },
            {
                "uri": "jebat://git/status",
                "name": "Git working tree status",
                "description": "Git working tree status.",
                "mimeType": "text/plain",
            },
            {
                "uri": "jebat://git/diff",
                "name": "Git unstaged diff",
                "description": "Git unstaged diff.",
                "mimeType": "text/x-diff",
            },
            # ── SEO / answer-engine resources ──────────────────────────────
            {
                "uri": "jebat://seo/sitemap",
                "name": "jebat.online sitemap",
                "description": "Live sitemap.xml — all indexable pages with lastmod dates.",
                "mimeType": "application/xml",
            },
            {
                "uri": "jebat://seo/changelog",
                "name": "jebat.online changelog RSS",
                "description": "changelog.xml — release feed for answer engines.",
                "mimeType": "application/rss+xml",
            },
            {
                "uri": "jebat://seo/llms",
                "name": "jebat.online llms.txt",
                "description": "llms.txt — answer-engine map of pages, versions, and recent news.",
                "mimeType": "text/plain",
            },
            {
                "uri": "jebat://seo/news",
                "name": "jebat.online news sitemap",
                "description": "news/sitemap.xml — news articles for AI crawlers.",
                "mimeType": "application/xml",
            },
            # ── jebat.online content pages (AEO target pages) ──────────────
            {
                "uri": "jebat-online://vs/claude-code",
                "name": "Claude Code alternative page",
                "description": "vs/claude-code.html — self-hosted agent with approval gate & hash-chained ledger.",
                "mimeType": "text/html",
            },
            {
                "uri": "jebat-online://vs/codex-cli",
                "name": "Codex CLI alternative page",
                "description": "vs/codex-cli.html — your provider, content-based gate, swarm.",
                "mimeType": "text/html",
            },
            {
                "uri": "jebat-online://vs/aider",
                "name": "Aider alternative page",
                "description": "vs/aider.html — tool-call gate, evidence ledger, MCP server mode.",
                "mimeType": "text/html",
            },
            {
                "uri": "jebat-online://learn/mcp-approval-gate",
                "name": "MCP approval gate deep-dive",
                "description": "learn/mcp-approval-gate.html — how the gate classifies & stops risky calls.",
                "mimeType": "text/html",
            },
            {
                "uri": "jebat-online://learn/hash-chained-audit-log",
                "name": "Hash-chained audit log deep-dive",
                "description": "learn/hash-chained-audit-log.html — verify, don't trust — SHA-256 chain for harness runs.",
                "mimeType": "text/html",
            },
            {
                "uri": "jebat-online://learn/agent-approval-gate",
                "name": "Agent approval gate (head term)",
                "description": "learn/agent-approval-gate.html — self-hosted AI agent approval gate: human-in-the-loop by default.",
                "mimeType": "text/html",
            },
            {
                "uri": "jebat-online://use/pentest-approval-queue",
                "name": "Pentest approval queue",
                "description": "use/pentest-approval-queue.html — dual-use cyber tools gated by confirm.",
                "mimeType": "text/html",
            },
        ],
        for uri, entry in sorted(_skill_index().items()):
            raw_resources.append({
                "uri": uri,
                "name": f"Skill: {entry['name']}",
                "description": entry["description"] or f"JEBAT skill ({entry['store']}/{entry['name']})",
                "mimeType": "text/markdown",
            })
        for uri, entry in sorted(_wiki_index().items()):
            raw_resources.append({
                "uri": uri,
                "name": f"Wiki: {entry['title']}",
                "description": entry["description"],
                "mimeType": "text/markdown",
            })
        raw_templates = [
            {"uriTemplate": "jebat://file/{path}", "name": "Project file content", "description": "Read any file from the project workspace", "mimeType": "text/plain"},
            {"uriTemplate": "jebat://git/diff/{ref}", "name": "Git diff against ref", "description": "Show diff against a git ref (branch, commit, HEAD~N)", "mimeType": "text/x-diff"},
            {"uriTemplate": "jebat://artifact/{id}", "name": "Truncated tool result", "description": "Full text of a tool result that exceeded the inline size cap", "mimeType": "text/plain"},
            {"uriTemplate": "skill://{path}", "name": "JEBAT skill (SKILL.md)", "description": "Read any JEBAT skill's SKILL.md by store and name (e.g. skill://tokguru/page-mascot)", "mimeType": "text/markdown"},
            {"uriTemplate": "wiki://{slug}", "name": "JEBAT wiki page", "description": "Read any JEBAT wiki page as markdown by slug (e.g. wiki://erawan-qpos-operational-invariants)", "mimeType": "text/markdown"},
        ]
        if mcp_terse_mode():
            resources = [{"uri": r["uri"], "name": r["name"], "mimeType": r.get("mimeType", "text/plain")} for r in raw_resources]
            templates = [{"uriTemplate": t["uriTemplate"], "name": t["name"], "mimeType": t.get("mimeType", "text/plain")} for t in raw_templates]
            return {
                "resources": resources,
                "resourceTemplates": templates,
            }
        return {
            "resources": raw_resources,
            "resourceTemplates": raw_templates,
        }

    async def _handle_resources_subscribe(self, params: Dict) -> Dict:
        """Register interest in a resource so updates can be pushed (2025-03-26)."""
        uri = str(params.get("uri", ""))
        if not uri:
            raise InvalidParams("resources/subscribe requires a uri")
        self._resource_subscriptions.add(uri)
        return {"subscribed": True, "uri": uri}

    async def _handle_resources_unsubscribe(self, params: Dict) -> Dict:
        """Drop a resource subscription."""
        uri = str(params.get("uri", ""))
        self._resource_subscriptions.discard(uri)
        return {"subscribed": False, "uri": uri}

    def _notify_resource_updated(self, uri: str) -> None:
        """Push notifications/resources/updated for a subscribed resource."""
        if uri not in self._resource_subscriptions:
            return
        self._send_notification({
            "jsonrpc": JSONRPC_VERSION,
            "method": "notifications/resources/updated",
            "params": {"uri": uri},
        })

    async def _handle_resources_read(self, params: Dict) -> Dict:
        """Read a JEBAT workflow, memory, design, or database resource for context-aware IDE clients."""
        uri = params.get("uri", "")
        if uri.startswith("jebat://artifact/"):
            artifact_id = uri[len("jebat://artifact/"):]
            if artifact_id in _ARTIFACTS:
                text_out, _, _ = _cap_result(_ARTIFACTS[artifact_id], "artifact")
                return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": text_out}]}
            return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": f"Error: Artifact not found or expired: {artifact_id}"}]}

        if uri == "jebat://workflow":
            from jebat.workflows import workflow_resource

            text, _, _ = _cap_result(workflow_resource(), "workflow")
            return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}

        if uri == "jebat://tools":
            self._ensure_tools_loaded()
            allowed = _allowed_tools()
            tools = [
                {"name": name, "safetyTier": tool.safety_tier, "timeout": tool.timeout}
                for name, tool in sorted(TOOL_REGISTRY.items())
                if _in_allowlist(name, allowed)
            ]
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(tools)}]}

        if uri == "jebat://memory/project":
            try:
                from jebat.tools.automimpi_tools import _get_memory, _recall_project_facts
                memory = _get_memory()
                facts = _recall_project_facts(memory)
                payload = {"project": Path(os.getcwd()).name, "project_root": str(Path.cwd().resolve()), "total": len(facts), "facts": facts}
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(payload)}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps({"error": str(e)})}]}

        if uri in {"jebat://learning/advisor", "jebat://kb/learning"}:
            from jebat.tools.automimpi_tools import learning_advisor, learning_kb_search

            payload = await learning_advisor() if uri.endswith("advisor") else await learning_kb_search()
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(payload)}]}

        if uri == "jebat://memory/dream":
            try:
                from jebat.tools.automimpi_tools import _get_automimpi, _get_selflearn, learning_kb_search
                from jebat.features.memory.automimpi import DREAM_QUOTES
                engine = _get_automimpi()
                status = engine.get_status()
                analysis = _get_selflearn().analyze(Path.cwd().name, str(Path.cwd().resolve()))
                profile = engine._build_learning_profile(analysis)
                suggestions = engine._generate_suggestions(profile, analysis)

                quote_idx = (engine.dream_count + len(getattr(engine.memory, "traces", {}))) % len(DREAM_QUOTES)
                laksamana_quote = DREAM_QUOTES[quote_idx]

                suggestions_list = []
                for s in suggestions:
                    suggestions_list.append({
                        "type": s.suggestion_type.value if hasattr(s.suggestion_type, "value") else str(s.suggestion_type),
                        "title": s.title,
                        "reason": s.reason,
                        "urgency": s.urgency.value if hasattr(s.urgency, "value") else str(s.urgency),
                        "action": s.action,
                        "context": getattr(s, "context", {}),
                    })

                profile_dict = {
                    "skill_level": profile.skill_level,
                    "weak_areas": profile.weak_areas,
                    "strong_areas": profile.strong_areas,
                    "knowledge_gaps": profile.knowledge_gaps,
                    "recommended_focus": profile.recommended_focus,
                    "learning_velocity": profile.learning_velocity,
                    "consolidation_health": profile.consolidation_health,
                    "pattern_count": profile.pattern_count,
                    "strategy_success_rates": profile.strategy_success_rates,
                }

                # `get_status()` keys stay at the TOP LEVEL: that was this
                # resource's published shape before the dream report was
                # enriched, and IDE clients plus tests read dream_count and
                # last_dream_at directly. New fields are additive only.
                report_data = {
                    **status,
                    "status": status,
                    "profile": profile_dict,
                    "suggestions": suggestions_list,
                    "laksamana_quote": laksamana_quote,
                    "analysis": analysis,
                    "persisted_reports": await learning_kb_search(kind="dream", limit=1),
                }
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(report_data)}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps({"error": str(e)})}]}

        if uri == "jebat://learning/profile":
            try:
                from jebat.tools.automimpi_tools import _get_selflearn
                selflearn = _get_selflearn()
                analysis = selflearn.analyze(Path.cwd().name, str(Path.cwd().resolve()))
                if "velocity" not in analysis and "learning_velocity" in analysis:
                    analysis["velocity"] = analysis["learning_velocity"]
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(analysis)}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps({"error": str(e)})}]}

        if uri == "jebat://kb/summary":
            try:
                from jebat.tools.automimpi_tools import _get_memory, _get_automimpi, _get_selflearn, learning_kb_status
                from jebat.features.memory.automimpi import project_traces
                memory = _get_memory()
                automimpi = _get_automimpi()

                root = str(Path.cwd().resolve())
                traces = project_traces(memory, Path.cwd().name, root)
                analysis = _get_selflearn().analyze(Path.cwd().name, root)

                by_type: Dict[str, int] = {}
                for t in traces:
                    k = t.memory_type.value if hasattr(t.memory_type, "value") else str(t.memory_type)
                    by_type[k] = by_type.get(k, 0) + 1

                def get_strength(t):
                    try:
                        return t.calculate_current_strength()
                    except Exception:
                        return 0.0

                sorted_by_strength = sorted(traces, key=get_strength, reverse=True)

                top_10_strongest = [
                    {
                        "id": t.trace_id,
                        "content": t.content[:200] if len(t.content) > 200 else t.content,
                        "type": t.memory_type.value if hasattr(t.memory_type, "value") else str(t.memory_type),
                        "strength": round(get_strength(t), 3),
                        "tags": list(t.tags),
                    }
                    for t in sorted_by_strength[:10]
                ]

                top_5_weakest = [
                    {
                        "id": t.trace_id,
                        "content": t.content[:200] if len(t.content) > 200 else t.content,
                        "type": t.memory_type.value if hasattr(t.memory_type, "value") else str(t.memory_type),
                        "strength": round(get_strength(t), 3),
                        "tags": list(t.tags),
                    }
                    for t in sorted_by_strength[-5:]
                ] if traces else []

                pattern_count = analysis["pattern_count"]

                profile = automimpi._build_learning_profile(analysis)
                knowledge_gaps = getattr(profile, "knowledge_gaps", [])

                summary = {
                    "total_memories": len(traces),
                    "by_type": by_type,
                    "top_10_strongest": top_10_strongest,
                    "top_5_weakest": top_5_weakest,
                    "pattern_count": pattern_count,
                    "knowledge_gaps": list(knowledge_gaps),
                    "project_root": root,
                    "learning_database": await learning_kb_status(),
                }
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(summary)}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps({"error": str(e)})}]}

        if uri == "jebat://errors/recent":
            recent = list(_RECENT_ERRORS)[-10:]
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(recent)}]}

        if uri == "jebat://analytics/tools":
            sorted_counts = dict(sorted(_TOOL_CALL_COUNTS.items(), key=lambda item: item[1], reverse=True))
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(sorted_counts)}]}

        if uri == "jebat://database/schema":
            try:
                schema_file = Path(__file__).resolve().parents[3] / "database" / "schema.sql"
                if schema_file.exists():
                    text = schema_file.read_text(encoding="utf-8")
                else:
                    text = "-- Schema file not found at database/schema.sql"
                return {"contents": [{"uri": uri, "mimeType": "text/sql", "text": text}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "text/sql", "text": f"-- Error reading schema: {e}"}]}

        if uri == "jebat://design/tokens":
            try:
                from jebat.tools.design_tools import design_preflight
                tokens = await design_preflight(".")
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(tokens)}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps({"error": str(e)})}]}

        if uri == "jebat://design/reference":
            try:
                from jebat.features.design import PATTERNS
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(PATTERNS)}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json({"error": str(e)})}]}

        if uri == "jebat://design/trends":
            try:
                from jebat.features.design import TRENDS
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(TRENDS)}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json({"error": str(e)})}]}

        if uri == "jebat://copy/rules":
            try:
                from jebat.tools.copywriting_tools import AI_BUZZWORDS, GENERIC_CTAS
                rules = {
                    "mandatory_cta_formula": "[Action Verb] + [What They Get]",
                    "banned_generic_ctas": GENERIC_CTAS,
                    "prohibited_ai_filler": AI_BUZZWORDS,
                    "principles": [
                        "Benefits over features, customer language over company jargon",
                        "No fabricated metrics, logos, or testimonials",
                        "Single primary CTA per surface with subtle secondary option",
                    ],
                }
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": mcp_json(rules)}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps({"error": str(e)})}]}

        if uri == "jebat://metrics/tools":
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": _build_metrics_json()}]}

        if uri == "jebat://git/status":
            try:
                res = await asyncio.to_thread(
                    subprocess.run, ["git", "status", "--porcelain"],
                    capture_output=True, text=True, cwd=os.getcwd(), timeout=15,
                )
                text = res.stdout if res.returncode == 0 else f"git status error: {res.stderr}"
            except subprocess.TimeoutExpired:
                text = "git status timed out after 15s"
            except Exception as e:
                text = f"Error running git status: {e}"
            return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": text}]}

        if uri == "jebat://git/diff":
            try:
                res = await asyncio.to_thread(
                    subprocess.run, ["git", "diff"],
                    capture_output=True, text=True, cwd=os.getcwd(), timeout=15,
                )
                text = res.stdout if res.returncode == 0 else f"git diff error: {res.stderr}"
            except subprocess.TimeoutExpired:
                text = "git diff timed out after 15s"
            except Exception as e:
                text = f"Error running git diff: {e}"
            return {"contents": [{"uri": uri, "mimeType": "text/x-diff", "text": text}]}

        if uri.startswith("jebat://file/"):
            rel_path = uri[len("jebat://file/"):]
            try:
                base_dir = Path(os.getcwd()).resolve()
                file_path = (base_dir / rel_path).resolve()
                if not file_path.is_relative_to(base_dir) or any(part.startswith(".") for part in file_path.relative_to(base_dir).parts):
                    return {"error": {"code": -32602, "message": "Access denied: path traversal or hidden path detected"}}
                if file_path.is_file():
                    text = file_path.read_text(encoding="utf-8", errors="replace")
                else:
                    text = f"File not found: {rel_path}"
                return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": text}]}
            except Exception as e:
                return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": f"Error reading file: {e}"}]}
        if uri.startswith("jebat://git/diff/"):
            ref = uri[len("jebat://git/diff/"):]
            try:
                res = await asyncio.to_thread(
                    subprocess.run, ["git", "diff", ref],
                    capture_output=True, text=True, cwd=os.getcwd(), timeout=15,
                )
                text = res.stdout if res.returncode == 0 else f"git diff error: {res.stderr}"
            except subprocess.TimeoutExpired:
                text = f"git diff {ref} timed out after 15s"
            except Exception as e:
                text = f"Error running git diff against {ref}: {e}"
            return {"contents": [{"uri": uri, "mimeType": "text/x-diff", "text": text}]}

        if uri.startswith("skill://"):
            entry = _skill_index().get(uri)
            if entry is None:
                # TTL may be stale right after skill_manage wrote a new skill.
                entry = _skill_index(refresh=True).get(uri)
            if entry is None:
                return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": f"Error: Skill not found: {uri}"}]}
            try:
                text = Path(entry["path"]).read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                text = f"Error reading skill: {e}"
            return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}

        if uri.startswith("wiki://"):
            entry = _wiki_index().get(uri)
            if entry is None:
                # TTL may be stale right after a wiki_* tool wrote a new page.
                entry = _wiki_index(refresh=True).get(uri)
            if entry is None:
                # Accept a title or slug-ish title, not just the exact slug.
                wanted = uri[len("wiki://"):].strip().lower()
                wanted_slug = "-".join(wanted.replace("_", " ").split())
                for candidate in _wiki_index(refresh=True).values():
                    if wanted in (candidate["slug"].lower(), candidate["title"].lower()) or wanted_slug == candidate["slug"].lower():
                        entry = candidate
                        break
            if entry is None:
                return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": f"Error: Wiki page not found: {uri}"}]}
            try:
                text = Path(entry["path"]).read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                text = f"Error reading wiki page: {e}"
            return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}
        if uri.startswith("jebat://seo/") or uri.startswith("jebat-online://"):
            return await self._read_seo_resource(uri)

        return {"contents": []}

    # ── SEO / answer-engine resource readers ─────────────────────────────
    async def _read_seo_resource(self, uri: str) -> Dict[str, Any]:
        """Fetch an SEO/answer-engine resource from jebat.online."""
        import urllib.request

        url_map = {
            "jebat://seo/sitemap": "https://jebat.online/sitemap.xml",
            "jebat://seo/changelog": "https://jebat.online/changelog.xml",
            "jebat://seo/llms": "https://jebat.online/llms.txt",
            "jebat://seo/news": "https://jebat.online/news/sitemap.xml",
            # jebat.online content pages
            "jebat-online://vs/claude-code": "https://jebat.online/vs/claude-code.html",
            "jebat-online://vs/codex-cli": "https://jebat.online/vs/codex-cli.html",
            "jebat-online://vs/aider": "https://jebat.online/vs/aider.html",
            "jebat-online://learn/mcp-approval-gate": "https://jebat.online/learn/mcp-approval-gate.html",
            "jebat-online://learn/hash-chained-audit-log": "https://jebat.online/learn/hash-chained-audit-log.html",
            "jebat-online://learn/agent-approval-gate": "https://jebat.online/learn/agent-approval-gate.html",
            "jebat-online://use/pentest-approval-queue": "https://jebat.online/use/pentest-approval-queue.html",
        }
        url = url_map.get(uri)
        if not url:
            return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": f"Error: Unknown SEO resource: {uri}"}]}
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "JEBAT-MCP/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            mime = resp.headers.get("Content-Type", "text/plain")
            return {"contents": [{"uri": uri, "mimeType": mime, "text": body}]}
        except Exception as e:
            return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": f"Error fetching {uri}: {e}"}]}

    async def _handle_prompts_list(self, params: Dict) -> Dict:
        """Return reusable prompts for governed agent workflows."""
        from jebat.mcp.prompts import prompts_list

        return prompts_list(terse=mcp_terse_mode())

    async def _handle_prompts_get(self, params: Dict) -> Dict:
        """Return the requested guided workflow prompt."""
        from jebat.mcp.prompts import prompts_get

        answer = prompts_get(params)
        for message in (answer or {}).get("messages", []) or []:
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, dict) and isinstance(content.get("text"), str):
                content["text"], _, _ = _cap_result(content["text"], "prompt")
        return answer

    async def _handle_ping(self, params: Dict) -> Dict:
        """Health check ping."""
        return {"status": "ok", "timestamp": str(asyncio.get_event_loop().time())}

    async def _handle_roots_list(self, params: Dict) -> Dict:
        """Return root URIs exposed by the workspace."""
        cwd = os.getcwd().replace("\\", "/")
        uri = f"file:///{cwd.lstrip('/')}"
        project_name = Path(os.getcwd()).name or "workspace"
        return {
            "roots": [
                {
                    "uri": uri,
                    "name": project_name,
                }
            ]
        }

    async def _handle_logging_set_level(self, params: Dict) -> None:
        """Set server log level (logging/setLevel)."""
        level = str(params.get("level", "info")).lower()
        self._log_level = level
        level_map = {
            "debug": logging.DEBUG, "info": logging.INFO,
            "notice": logging.INFO, "warning": logging.WARNING,
            "error": logging.ERROR, "critical": logging.CRITICAL,
        }
        if level in level_map:
            logger.setLevel(level_map[level])
        self._log(level, f"Log level set to {level}")

    _handle_set_log_level = _handle_logging_set_level

    async def _handle_completion(self, params: Dict) -> Dict:
        """Argument completion for prompts and resources (2025-06-18).

        Completion comes from what the server actually knows: prompt argument
        names, prompt names, and registered tool names. Free-text arguments
        (a file path, a traceback) have no finite vocabulary, so those return
        an empty set rather than a fabricated guess.
        """
        ref = params.get("ref") or {}
        argument = params.get("argument") or {}
        arg_name = str(argument.get("name", ""))
        prefix = str(argument.get("value", "")).lower()

        values: list[str] = []
        kind = ref.get("type")
        if kind == "ref/prompt":
            from jebat.mcp.prompts import prompts_list

            prompt_name = str(ref.get("name", ""))
            listing = prompts_list(terse=True) or {}
            for prompt in listing.get("prompts", []) or []:
                if not prompt_name:
                    values.append(str(prompt.get("name", "")))
                    continue
                if prompt.get("name") != prompt_name:
                    continue
                for declared in prompt.get("arguments", []) or []:
                    if declared.get("name") == arg_name:
                        # Argument names are the only finite vocabulary.
                        values.append(arg_name)
        elif kind == "ref/resource":
            self._ensure_tools_loaded()
            uri = str(ref.get("uri", ""))
            values.extend(self._resource_uris_matching(uri))
        elif kind == "ref/tool" or not kind:
            # Tool-name completion: a client typing a tool call can autocomplete
            # against the live registry.
            self._ensure_tools_loaded()
            values.extend(sorted(TOOL_REGISTRY))
        if prefix:
            values = [v for v in values if v.lower().startswith(prefix)]
        values = sorted(set(values))[:100]
        return {"completion": {"values": values, "hasMore": False, "total": len(values)}}

    def _resource_uris_matching(self, prefix_uri: str) -> list[str]:
        """Static resource URIs whose prefix matches, for ref/resource completion."""
        out: list[str] = []
        for uri in ("jebat://workflow", "jebat://tools", "jebat://metrics/tools",
                    "jebat://memory/project", "jebat://kb/summary", "jebat://git/status"):
            if uri.startswith(prefix_uri):
                out.append(uri)
        return out

    # ── Stdio Transport ──────────────────────────────────────────────────

    async def run_stdio(self) -> None:
        """Run the MCP server on stdio transport.

        Reads JSON-RPC messages from stdin (one per line),
        processes them, and writes responses to stdout.

        This is the mode used by IDEs that launch JEBAT as a
        subprocess (VS Code, Cursor, Windsurf, JetBrains).
        """
        logger.info("Starting MCP server on stdio transport")
        sys.stderr.write(f"[JEBAT MCP Server] Starting on stdio, "
                         f"protocol v{MCP_PROTOCOL_VERSION}\n")
        sys.stderr.flush()

        # Read/write on the raw file descriptors. connect_read_pipe() and
        # sys.stdin.buffer.detach().read(1) both treat a subprocess pipe as an
        # immediate EOF and kill the server, so we use os.read/os.write which
        # block correctly until the IDE sends data or closes the pipe.
        infd = sys.stdin.fileno()
        outfd = sys.stdout.fileno()

        # Dedicated reader thread feeding a queue: one blocked OS read parked
        # on its own thread instead of one run_in_executor ticket PER LINE,
        # which churned executor threads and added scheduler latency under
        # bursty IDE traffic.
        line_queue: "asyncio.Queue[Optional[bytes]]" = asyncio.Queue(maxsize=256)
        loop = asyncio.get_event_loop()

        def reader_thread() -> None:
            data = b""

            def put(line: bytes) -> None:
                # Not put_nowait: a burst bigger than the queue must wait for
                # the consumer, never raise QueueFull and kill the reader.
                asyncio.run_coroutine_threadsafe(line_queue.put(line), loop).result()

            try:
                while True:
                    chunk = os.read(infd, 1)
                    if chunk == b"":
                        if data:
                            put(data)
                        put(b"")
                        return
                    data += chunk
                    if chunk == b"\n":
                        put(data)
                        data = b""
            except OSError:
                if data:
                    put(data)
                put(b"")

        async def read_line() -> Optional[bytes]:
            raw = await line_queue.get()
            if raw == b"":
                return None  # EOF sentinel
            return raw

        threading.Thread(target=reader_thread, daemon=True, name="mcp-stdio-reader").start()

        def write_line(payload: bytes) -> None:
            os.write(outfd, payload + b"\n")

        # Requests run concurrently, bounded: a long tools/call (up to 600s)
        # must not freeze ping, jobs/cancel or the next request behind it.
        # Writes are serialized because responses may finish out of order.
        in_flight: set["asyncio.Task"] = set()
        max_in_flight = int(os.getenv("JEBAT_MCP_MAX_IN_FLIGHT", "8"))
        write_lock = asyncio.Lock()

        async def dispatch(request: Dict[str, Any]) -> None:
            try:
                response = await self.handle_request(request)
            except Exception as e:  # one bad request never kills the reader
                response = make_error(request.get("id"), MCPError.INTERNAL_ERROR, str(e))
            async with write_lock:
                if response is not None:
                    write_line(response.encode())
                self._flush_pending_notifications()

        try:
            while True:
                raw = await read_line()
                if raw is None:
                    logger.info("MCP client disconnected (EOF)")
                    break

                line = raw.strip()
                if not line:
                    continue

                try:
                    request = json.loads(line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError as e:
                    write_line(make_error(None, MCPError.PARSE_ERROR,
                                          f"JSON parse error: {e}").encode())
                    continue

                while len(in_flight) >= max_in_flight:
                    done, _pending = await asyncio.wait(
                        in_flight, return_when=asyncio.FIRST_COMPLETED)
                    in_flight.difference_update(done)
                task = asyncio.create_task(dispatch(request))
                in_flight.add(task)
                task.add_done_callback(in_flight.discard)

            if in_flight:
                await asyncio.wait(in_flight)

        except Exception as e:
            logger.error(f"Stdio server error: {e}")
            sys.stderr.write(f"[JEBAT MCP Server] Error: {e}\n")

    # ── HTTP Transport (SSE + StreamableHTTP) ────────────────────────────

    async def run_http(self) -> None:
        """Run the MCP server on HTTP transport.

        Implements the MCP StreamableHTTP specification:
        - POST /message — client sends JSON-RPC requests
        - GET /sse — server sends SSE notifications to client

        This mode allows remote IDEs to connect over network.
        """
        import uvicorn  # type: ignore
        from starlette.applications import Starlette  # type: ignore
        from starlette.routing import Route  # type: ignore
        from starlette.responses import JSONResponse, Response  # type: ignore
        import sse_starlette  # type: ignore

        logger.info(f"Starting MCP server on HTTP transport: {self.host}:{self.http_port}")
        sys.stderr.write(f"[JEBAT MCP Server] Starting on HTTP "
                         f"{self.host}:{self.http_port}\n")

        server_instance = self
        from .transport import ProgressManager

        notifications: asyncio.Queue = asyncio.Queue()
        self._progress_manager = ProgressManager(notification_queue=notifications)

        def check_auth(request) -> Optional[Response]:
            if not request_authorized(request.headers):
                return JSONResponse(
                    {"error": "unauthorized", "message": "MCP token required or invalid"},
                    status_code=401,
                )
            from .transport import origin_allowed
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

        async def handle_message(request):
            """Handle POST /message — client sends JSON-RPC request."""
            auth_err = check_auth(request)
            if auth_err:
                return auth_err
            try:
                body = await request.json()
            except json.JSONDecodeError:
                return JSONResponse({"jsonrpc": JSONRPC_VERSION, "id": None,
                                     "error": {"code": MCPError.PARSE_ERROR,
                                               "message": "Invalid JSON"}},
                                    status_code=400)

            response = await server_instance.handle_request(body)
            server_instance._flush_pending_notifications()
            if response is None:
                # Notification — no response
                return Response(status_code=204)
            return JSONResponse(json.loads(response))

        async def handle_sse(request):
            """Handle GET /sse — establish SSE connection for notifications."""
            auth_err = check_auth(request)
            if auth_err:
                return auth_err
            async def events():
                yield {"event": "endpoint", "data": "/message"}
                while True:
                    try:
                        notification = await asyncio.wait_for(notifications.get(), timeout=30)
                        yield {"event": "message", "data": json.dumps(notification)}
                    except asyncio.TimeoutError:
                        yield {"event": "ping", "data": ""}

            return sse_starlette.EventSourceResponse(events())

        routes = [
            Route("/message", endpoint=handle_message, methods=["POST"]),
            Route("/sse", endpoint=handle_sse, methods=["GET"]),
        ]
        app = Starlette(routes=routes)

        config = uvicorn.Config(app, host=self.host, port=self.http_port,
                                log_level="info")
        server = uvicorn.Server(config)
        await server.serve()


# ── CLI Entrypoint ──────────────────────────────────────────────────────────

def run_server(transport: str = "stdio", port: int = 8099, host: str = "127.0.0.1",
               pack: str | None = None, profile: str | None = None):
    """Start the MCP server — called from jebat mcp serve CLI command.

    [pack] narrows the tools to a named tool pack (see TOOL_PACKS), [profile]
    to one of the server profiles; both set the environment the server reads,
    so the same selection works from the CLI, an IDE config or a test.
    """
    check_bind(host)
    apply_selection(pack=pack, profile=profile)
    # secrets.env (TYPESAFE_API_KEY etc.) is normally loaded by the CLI init
    # path — stdio entrypoints never pass through it, so load it here before
    # the advisor or provider code checks os.environ. Idempotent.
    try:
        from jebat.llm.auth import _ensure_secrets_loaded
        _ensure_secrets_loaded()
    except Exception as e:
        logger.warning("secrets.env load skipped: %s", e)

    # Warm a configured local advisor model (Laya/transformers) in the
    # background: first load can take minutes (the 421M Laya checkpoint
    # downloads + loads slowly), which would blow the per-call tier deadline.
    if os.getenv("JEBAT_ADVISOR_MODEL", "").strip() or os.getenv(
        "JEBAT_ADVISOR_BACKEND", "auto"
    ).lower() in ("laya", "transformers"):
        import threading

        def _warm() -> None:
            try:
                from routers.advisor import warm_advisor
                warm_advisor()
            except Exception as e:
                logger.info("advisor warm-up skipped: %s", e)

        threading.Thread(target=_warm, name="advisor-warm", daemon=True).start()

    if transport == "streamable-http":
        from jebat.mcp.transport import run_streamable_http

        run_streamable_http(MCPServer(), port=port, host=host)
        return

    transport_mode = TransportMode(transport)
    server = MCPServer(transport=transport_mode, http_port=port, host=host)

    if transport_mode == TransportMode.STDIO:
        asyncio.run(server.run_stdio())
    elif transport_mode == TransportMode.HTTP:
        asyncio.run(server.run_http())
    else:
        raise ValueError(f"Unsupported transport: {transport}")


# ── IDE Configuration Templates ─────────────────────────────────────────────

IDE_CONFIGS = {
    "vscode": {
        "description": "VS Code MCP extension config (settings.json)",
        "config": {
            "mcp": {
                "servers": {
                    "jebat": {
                        "command": "jebat",
                        "args": ["mcp", "serve", "--transport", "stdio"],
                    }
                }
            }
        },
    },
    "cursor": {
        "description": "Cursor IDE MCP config (.cursor/mcp.json)",
        "config": {
            "mcpServers": {
                "jebat": {
                    "command": "jebat",
                    "args": ["mcp", "serve", "--transport", "stdio"],
                }
            }
        },
    },
    "windsurf": {
        "description": "Windsurf MCP config (.windsurf/mcp.json)",
        "config": {
            "mcpServers": {
                "jebat": {
                    "command": "jebat",
                    "args": ["mcp", "serve", "--transport", "stdio"],
                }
            }
        },
    },
    "jetbrains": {
        "description": "JetBrains AI Assistant MCP config",
        "config": {
            "mcpServers": {
                "jebat": {
                    "command": "jebat",
                    "args": ["mcp", "serve", "--transport", "stdio"],
                }
            }
        },
    },
    "http-remote": {
        "description": "Remote HTTP config (any IDE connecting over network)",
        "config": {
            "mcpServers": {
                "jebat": {
                    "url": "http://127.0.0.1:8099/message",
                    "transport": "http",
                }
            }
        },
    },
    "vscode-insider": {
        "description": "VS Code Insider MCP config (settings.json)",
        "config": {
            "mcp": {
                "servers": {
                    "jebat": {
                        "command": "jebat",
                        "args": ["mcp", "serve", "--transport", "stdio"],
                    }
                }
            }
        },
    },
}


def print_ide_configs():
    """Print IDE configuration templates for setting up JEBAT MCP."""
    for ide_name, ide_config in IDE_CONFIGS.items():
        print(f"\n{'='*60}")
        print(f"  {ide_name.upper()} — {ide_config['description']}")
        print(f"{'='*60}")
        print(mcp_json(ide_config["config"]))


# ── Dev tools, folded in from the old mcp_registry server ────────────────────
#
# The old registry server exposed these as code.read, code.write, code.generate, code.review,
# project.scaffold, git.operation, test.run and debug.analyze. They register in the same
# TOOL_REGISTRY as every other tool now, under dev_* names, so one tools/list advertises them
# and they inherit the same safety tiers, timeouts and output caps.
#
# Where the old behaviour needed nothing optional it is kept as a plain operation:
# dev_code_read / dev_code_write are file operations, dev_test_run runs a project's tests and
# dev_git_operation runs init/status/commit. dev_code_generate, dev_code_review,
# dev_project_scaffold and dev_debug_analyze needed the optional DevBrain; without one they
# answer a clear error, as the old server did.

DEV_TOOL_NAMES = (
    "dev_code_read",
    "dev_code_write",
    "dev_code_generate",
    "dev_code_review",
    "dev_project_scaffold",
    "dev_git_operation",
    "dev_test_run",
    "dev_debug_analyze",
)


def _dev_brain():
    """The optional DevBrain and its sandbox, or (None, None)."""
    try:
        from jebat_dev.brain import DevBrain
        from jebat_dev.sandbox import DevSandbox

        sandbox = DevSandbox()
        brain = DevBrain()
        brain.initialize_skills(sandbox)
        return brain, sandbox
    except Exception:
        return None, None


async def _dev_code_read(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return {"success": True, "content": f.read()}
    except OSError as e:
        return {"success": False, "content": f"File not found: {e}"}


async def _dev_code_write(path: str, content: str) -> Dict[str, Any]:
    try:
        from pathlib import Path

        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return {"success": True, "path": path}
    except OSError as e:
        return {"success": False, "error": str(e)}


async def _dev_code_generate(description: str = "", language: str = "python", path: Optional[str] = None) -> Dict[str, Any]:
    brain, _ = _dev_brain()
    if brain is None or not brain.skills.get("code"):
        return {"success": False, "error": "Code skills not available"}
    code = await brain.skills["code"].generate_code(description=description, language=language, path=path)
    return {"success": code is not None, "code": code or ""}


async def _dev_code_review(path: str) -> Dict[str, Any]:
    brain, _ = _dev_brain()
    if brain is None or not brain.skills.get("code"):
        return {"success": False, "error": "Code skills not available"}
    result = await brain.skills["code"].review_code(path)
    return {"success": True, "issues": result.issues, "suggestions": result.suggestions, "score": result.overall_score}


async def _dev_project_scaffold(name: str, type: str = "python") -> Dict[str, Any]:
    brain, _ = _dev_brain()
    if brain is None or not brain.skills.get("project"):
        return {"success": False, "error": "Project skills not available"}
    success = await brain.skills["project"].scaffold(name=name, project_type=type)
    return {"success": success, "project": name}


async def _dev_git_operation(operation: str, path: str = ".", message: str = "") -> Dict[str, Any]:
    brain, _ = _dev_brain()
    if brain is None or not brain.skills.get("git"):
        return {"success": False, "error": "Git skills not available"}
    git = brain.skills["git"]
    if operation == "init":
        return {"success": await git.init(path)}
    if operation == "status":
        return {"success": True, "status": await git.status(path)}
    if operation == "commit":
        return {"success": await git.commit(path, message)}
    return {"success": False, "error": f"Unknown operation: {operation}"}


async def _dev_test_run(path: str = ".", framework: str = "auto") -> Dict[str, Any]:
    brain, _ = _dev_brain()
    if brain is None or not brain.skills.get("test"):
        return {"success": False, "error": "Test skills not available"}
    result = await brain.skills["test"].run_tests(path=path, framework=framework)
    return {
        "success": result.success,
        "total": result.total,
        "passed": result.passed,
        "failed": result.failed,
        "output": (result.output or "")[:1000],
    }


async def _dev_debug_analyze(error: str, file_path: Optional[str] = None) -> Dict[str, Any]:
    brain, _ = _dev_brain()
    if brain is None or not brain.skills.get("debug"):
        return {"success": False, "error": "Debug skills not available"}
    analysis = await brain.skills["debug"].analyze_error(error_message=error, file_path=file_path)
    return {
        "success": True,
        "error_type": analysis.error_type,
        "cause": analysis.cause,
        "fix": analysis.fix,
        "suggestions": analysis.suggestions,
    }


def register_dev_tools() -> List[str]:
    """Register the dev tools in the one registry (idempotent). Returns their names."""
    if all(name in TOOL_REGISTRY for name in DEV_TOOL_NAMES):
        return list(DEV_TOOL_NAMES)

    register_tool(
        "dev_code_read",
        _dev_code_read,
        schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        description="Read a code file and return its content.",
    )
    register_tool(
        "dev_code_write",
        _dev_code_write,
        schema={
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
        safety_tier="confirm",
        description="Create or overwrite a code file.",
    )
    register_tool(
        "dev_code_generate",
        _dev_code_generate,
        schema={
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "language": {"type": "string", "default": "python"},
                "path": {"type": "string"},
            },
        },
        description="Generate code from a description (needs the optional DevBrain).",
    )
    register_tool(
        "dev_code_review",
        _dev_code_review,
        schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        description="Review a code file (needs the optional DevBrain).",
    )
    register_tool(
        "dev_project_scaffold",
        _dev_project_scaffold,
        schema={
            "type": "object",
            "properties": {"name": {"type": "string"}, "type": {"type": "string", "default": "python"}},
            "required": ["name"],
        },
        safety_tier="confirm",
        description="Scaffold a new project (needs the optional DevBrain).",
    )
    register_tool(
        "dev_git_operation",
        _dev_git_operation,
        schema={
            "type": "object",
            "properties": {
                "operation": {"type": "string", "enum": ["init", "status", "commit"]},
                "path": {"type": "string", "default": "."},
                "message": {"type": "string"},
            },
            "required": ["operation"],
        },
        safety_tier="confirm",
        description="Run a git operation: init, status or commit (needs the optional DevBrain).",
    )
    register_tool(
        "dev_test_run",
        _dev_test_run,
        schema={
            "type": "object",
            "properties": {"path": {"type": "string", "default": "."}, "framework": {"type": "string", "default": "auto"}},
        },
        timeout=120,
        description="Run a project's tests (needs the optional DevBrain).",
    )
    register_tool(
        "dev_debug_analyze",
        _dev_debug_analyze,
        schema={
            "type": "object",
            "properties": {"error": {"type": "string"}, "file_path": {"type": "string"}},
            "required": ["error"],
        },
        description="Analyze an error message and suggest a fix (needs the optional DevBrain).",
    )
    return list(DEV_TOOL_NAMES)


def dev_main(argv: Optional[List[str]] = None) -> int:
    """``python -m jebat.mcp.server``: register the dev tools, then run the server."""
    import argparse

    parser = argparse.ArgumentParser(prog="jebat-mcp", description="JEBAT MCP server")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "http", "streamable-http"])
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--ide-configs", action="store_true", help="print IDE configuration templates and exit")
    args = parser.parse_args(argv)

    if args.ide_configs:
        print_ide_configs()
        return 0
    register_dev_tools()
    run_server(transport=args.transport, port=args.port, host=args.host)
    return 0


if __name__ == "__main__":
    raise SystemExit(dev_main())
