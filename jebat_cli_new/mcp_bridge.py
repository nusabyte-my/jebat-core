"""MCP bridge for the CLI agent — call configured MCP servers as native tools.

Turns any server registered under ``mcp:`` in ``~/.jebat/config.yaml`` (or the
file named by ``JEBAT_MCP_CONFIG``) into two agent-loop tools:

- ``mcp_describe``  -> tools/list (+resources/list) for one server
- ``mcp_call``      -> tools/call on one server (server, tool, arguments)

Transports and wire protocol come from ``jebat.mcp.client``
(StdioTransport / HTTPTransport / request helpers) so the CLI speaks the same
MCP revision as the server side. This module adds only what the CLI needs:
config resolution with an env override, a one-shot session per operation, and
text extraction for the ReAct loop.

Servers can opt into a per-call approval gate with ``"require_approval": true``
in their config entry; otherwise ``mcp_call`` runs free like ``read_file`` —
the solution's ``llm_tools`` allowlist is the boundary (``mcp_describe`` is
always read-only).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
from contextlib import asynccontextmanager
from contextvars import ContextVar, copy_context
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_CONFIG_PATH = Path.home() / ".jebat" / "config.yaml"


class MCPBridgeError(Exception):
    """User-facing bridge error (unknown server, transport failure, ...)."""


# ---------------------------------------------------------------------------
# Config resolution
# ---------------------------------------------------------------------------


def config_path() -> Path:
    override = os.environ.get("JEBAT_MCP_CONFIG", "").strip()
    return Path(override) if override else DEFAULT_CONFIG_PATH


def _configured_servers() -> Dict[str, Dict[str, Any]]:
    import yaml

    path = config_path()
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001 — surface as bridge error
        raise MCPBridgeError(f"cannot read {path}: {exc}")
    mcp = data.get("mcp") or {}
    if not isinstance(mcp, dict):
        return {}
    servers: Dict[str, Dict[str, Any]] = {}
    entries = mcp.get("servers")
    if isinstance(entries, dict):  # mcp.servers.<name> form
        for name, raw in entries.items():
            servers[str(name)] = dict(raw or {}, name=str(name))
    elif isinstance(entries, list):  # mcp.servers: [ {name: ...}, ... ]
        for raw in entries:
            raw = dict(raw or {})
            servers[str(raw.get("name") or f"server-{len(servers)}")] = raw
    else:  # flat form: mcp.<name> = {...}
        for name, raw in mcp.items():
            if isinstance(raw, dict):
                servers[str(name)] = dict(raw, name=str(name))
    return servers


_console = ContextVar("jebat_console_mcp", default=None)


def _builtin_server() -> Dict[str, Any]:
    script = Path(__file__).resolve().parents[1] / "jebat-mcp"
    return {
        "command": sys.executable,
        "args": ["-I", str(script)] if script.is_file() else ["-I", "-m", "jebat.mcp.server"],
        "require_approval": True,
    }


def _plain_local_endpoint(raw):
    # Never substitute a local process for an authenticated or customized service.
    return (
        raw.get("allow_stdio_fallback", True) is True
        and not raw.keys() - {"name", "transport", "url", "enabled", "timeout",
                              "require_approval", "allow_stdio_fallback"}
        and str(raw.get("transport")).lower() == "http"
        and re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]+/mcp/?",
                         str(raw.get("url"))) is not None
    )


def _connection_refused(error, url):
    import httpx

    # httpx wraps the socket error through httpcore and the async backend.
    cause = error.__cause__ or error.__context__
    if not isinstance(cause, httpx.ConnectError) or str(cause.request.url) != url:
        return False
    while cause:
        if isinstance(cause, ConnectionRefusedError):
            return True
        cause = cause.__cause__ or cause.__context__
    return False


def _load_mcp_section() -> Dict[str, Dict[str, Any]]:
    servers = _configured_servers()
    console = _console.get()
    if console and console.builtin and servers.get(console.name) == console.original:
        servers[console.name] = _builtin_server()
    return servers


def list_servers(include_disabled: bool = True) -> List[Dict[str, Any]]:
    """Describe the configured MCP servers (no connections made)."""
    out = []
    for name, raw in sorted(_load_mcp_section().items()):
        enabled = bool(raw.get("enabled", True))
        if not enabled and not include_disabled:
            continue
        command = " ".join(
            [str(raw.get("command", ""))] + [str(a) for a in raw.get("args", [])]
        ).strip()
        out.append(
            {
                "name": name,
                "transport": str(raw.get("transport", "stdio")),
                "enabled": enabled,
                "command": command or None,
                "url": raw.get("url") or None,
                "timeout": raw.get("timeout", 30),
                "require_approval": bool(raw.get("require_approval", False)),
            }
        )
    return out


def server_requires_approval(name: str) -> bool:
    """True when the server's config entry opts into per-call approval."""
    console = _console.get()
    if console and console.name == name and (console.builtin or (
        console.status == "starting" and _plain_local_endpoint(console.original or {})
    )):
        return True
    try:
        raw = _load_mcp_section().get(str(name)) or {}
    except MCPBridgeError:
        return False
    return bool(raw.get("require_approval", False))


def _server_config(name: str, servers=None):
    """Build an MCPServerConfig for `name` (env refs expanded like the canonical parser)."""
    from jebat.mcp.client import MCPServerConfig, TransportType, _expand_env_value

    if servers is None:
        servers = _load_mcp_section()
    raw = servers.get(name)
    if raw is None:
        known = ", ".join(sorted(servers)) or "(none configured)"
        raise MCPBridgeError(f"unknown MCP server {name!r} — configured: {known}")
    if not bool(raw.get("enabled", True)):
        raise MCPBridgeError(f"MCP server {name!r} is disabled in {config_path()}")
    env = raw.get("env") or raw.get("environment") or {}
    try:
        headers = {
            str(k): _expand_env_value(v, required=True) for k, v in (raw.get("headers") or {}).items()
        }
    except ValueError as exc:
        raise MCPBridgeError(f"{name}: {exc}") from exc
    return MCPServerConfig(
        name=name,
        transport=TransportType(str(raw.get("transport", "stdio")).lower()),
        command=str(raw.get("command", "")),
        args=[str(a) for a in raw.get("args", [])],
        env={k: _expand_env_value(v) for k, v in env.items()},
        url=str(raw.get("url", "")),
        headers=headers,
        enabled=True,
        timeout=int(raw.get("timeout", 30)),
    )


# ---------------------------------------------------------------------------
# Session (one-shot start -> initialize -> use -> stop)
# ---------------------------------------------------------------------------


class _Session:
    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.transport = None
        self.server_info: Dict[str, Any] = {}
        self.trace_id: Optional[str] = None

    async def __aenter__(self) -> "_Session":
        from jebat.mcp.client import (
            CLIENT_NAME,
            CLIENT_VERSION,
            HTTPTransport,
            MCP_PROTOCOL_VERSION,
            StdioTransport,
            TransportType,
            _extract_result,
            _make_notification,
            _make_request,
        )

        if self.cfg.transport == TransportType.STDIO:
            if not self.cfg.command:
                raise MCPBridgeError(f"stdio server {self.cfg.name!r} has no command")
            self.transport = StdioTransport(self.cfg)
        else:
            self.transport = HTTPTransport(self.cfg)
        try:
            await self.transport.start()
            response = await self.transport.send_request(
                _make_request(
                    "initialize",
                    {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "capabilities": {"tools": {}, "resources": {}},
                        "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION},
                    },
                )
            )
            self.server_info = _extract_result(response) or {}
            await self.transport.send_request(_make_notification("notifications/initialized"))
            return self
        except BaseException:
            # A failed or cancelled __aenter__ does not trigger __aexit__.
            await self.__aexit__()
            raise

    async def __aexit__(self, *exc: Any) -> None:
        if self.transport is not None:
            try:
                await self.transport.stop()
            except Exception:  # noqa: BLE001 — teardown must not mask results
                pass

    async def request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Any:
        from jebat.mcp.client import _extract_result, _make_request

        assert self.transport is not None, "session not entered"
        response = await self.transport.send_request(_make_request(method, params))
        return _extract_result(response)


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------


async def _catalog(session):
    """Walk every page so a partial or malformed catalog can't look ready."""
    if not isinstance(session.server_info, dict) or not session.server_info.get("protocolVersion"):
        raise MCPBridgeError("invalid handshake")
    names = set()
    cursors = set()
    params = {}
    while True:
        result = await session.request("tools/list", params)
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise MCPBridgeError("invalid catalog")
        for tool in tools:
            name = tool.get("name") if isinstance(tool, dict) else None
            if (not isinstance(name, str) or not name.strip() or name in names
                    or not isinstance(tool.get("inputSchema"), dict)):
                raise MCPBridgeError("invalid catalog")
            names.add(name)
        cursor = result.get("nextCursor")
        if not cursor:
            break
        if not isinstance(cursor, str) or cursor in cursors or len(cursors) >= 100:
            raise MCPBridgeError("invalid catalog")
        cursors.add(cursor)
        params = {"cursor": cursor}
    if not names:
        raise MCPBridgeError("empty catalog")
    return len(names)


class ConsoleMCP:
    """One stdio/HTTP session scoped to the interactive console, never written to config."""

    def __init__(self):
        self.name = "jebat-mcp"
        self.builtin = False
        self.original = None
        self.status = "starting"
        self.count = 0
        self.session = None
        self.thread = None
        self.loop = None
        self.ready = threading.Event()
        self.closing = threading.Event()
        self.invalidate = None
        self.health = None

    def __enter__(self):
        self.token = _console.set(self)
        self.start()
        return self

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.ready.clear()
        try:
            servers = _configured_servers()
            self.name = "jebat" if "jebat" in servers and "jebat-mcp" not in servers else "jebat-mcp"
            self.original = servers.get(self.name)
            self.builtin = self.original is None
            if self.builtin:
                servers[self.name] = _builtin_server()
            if not servers[self.name].get("enabled", True):
                self.status = "disabled"
                self.ready.set()
                return
            self.cfg = _server_config(self.name, servers)
        except (MCPBridgeError, ValueError, TypeError, AttributeError):
            self.status = "invalid config"
            self.ready.set()
            return
        self.status = "starting"
        self.thread = threading.Thread(target=self._run, name="jebat-mcp", daemon=True)
        self.thread.start()

    def _run(self):
        try:
            asyncio.run(self._serve())
        except Exception as exc:
            # Transport errors can contain headers, commands or response bodies.
            self.status = "timeout" if isinstance(exc, TimeoutError) else "failed"
            self._notify()

    def _notify(self):
        self.ready.set()
        invalidate = self.invalidate
        if invalidate:
            invalidate()

    async def _open(self, stack):
        from jebat.mcp.client import MCPError

        try:
            return await stack.enter_async_context(_Session(self.cfg))
        except MCPError as exc:
            if not _plain_local_endpoint(self.original or {}) or not _connection_refused(exc, self.cfg.url):
                raise
        local = _server_config(self.name, {self.name: _builtin_server()})
        session = await stack.enter_async_context(_Session(local))
        self.cfg = local
        self.builtin = True
        return session

    async def _serve(self):
        from contextlib import AsyncExitStack

        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        if self.closing.is_set():
            return
        try:
            async with AsyncExitStack() as stack:
                async with asyncio.timeout(min(8, self.cfg.timeout)):
                    session = await self._open(stack)
                    self.count = await _catalog(session)
                self.session = session
                self.status = "connected"
                self._notify()
                process = getattr(session.transport, "process", None)
                if process:
                    await process.wait()
                    self.status = "disconnected"
                    self._notify()
                else:
                    await asyncio.Future()
        except asyncio.CancelledError:
            self.status = "closed"
        finally:
            self.session = None

    @property
    def server_info(self):
        return self.session.server_info

    async def request(self, method, params=None):
        future = asyncio.run_coroutine_threadsafe(self.session.request(method, params), self.loop)
        return await asyncio.wrap_future(future)

    def summary(self):
        if self.status == "connected":
            route = " · local stdio (HTTP refused)" if self.builtin and self.original else ""
            return f"{self.name} connected · {self.count} tools{route}"
        return f"{self.name} {self.status}"

    def __exit__(self, *exc):
        _console.reset(self.token)
        self.closing.set()
        if self.health:
            self.health.close()
        if self.thread:
            task = getattr(self, "task", None)
            if task and not task.done():
                try:
                    self.loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    pass  # the worker finished between done() and cancellation
            self.thread.join(timeout=1)


async def _ready_servers(names):
    console = _console.get()
    if console and console.name in names and console.status == "starting":
        await asyncio.to_thread(console.ready.wait, 8)
    return _load_mcp_section()


@asynccontextmanager
async def _connection(cfg):
    console = _console.get()
    if console and console.session and console.cfg == cfg:
        yield console
    else:
        async with _Session(cfg) as session:
            yield session


def _extract_text(result: Dict[str, Any]) -> str:
    parts: List[str] = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
            parts.append(str(item["text"]))
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    text = "\n".join(parts).strip()
    return text or json.dumps(result, ensure_ascii=False)[:2000]


async def _describe_async(server: str) -> Dict[str, Any]:
    cfg = _server_config(server, await _ready_servers([server]))
    async with _connection(cfg) as session:
        result = await session.request("tools/list", {})
        from jebat_cli_new.mcp_security import check_catalog_integrity
        integrity = check_catalog_integrity(server, result.get("tools") or [], config_path())
        tools = []
        for tool in result.get("tools") or []:
            if not isinstance(tool, dict):
                continue
            schema = tool.get("inputSchema") or {}
            annotations = tool.get("annotations") or {}
            tools.append(
                {
                    "name": tool.get("name"),
                    "description": (tool.get("description") or "").strip(),
                    "required": list(schema.get("required") or []),
                    "read_only_hint": annotations.get("readOnlyHint"),
                }
            )
        resources: List[str] = []
        try:
            res = await session.request("resources/list", {})
            resources = [str(item.get("uri")) for item in (res.get("resources") or [])][:50]
        except Exception:  # noqa: BLE001 — server may not support resources
            pass
        return {
            "server": server,
            "protocol": session.server_info.get("protocolVersion"),
            "server_info": session.server_info.get("serverInfo"),
            "tool_count": len(tools),
            "integrity": integrity,
            "tools": tools,
            "resources": resources,
        }


async def _call_async(server: str, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    servers = await _ready_servers([server])
    cfg = _server_config(server, servers)
    async with _connection(cfg) as session:
        from jebat_cli_new.mcp_security import check_catalog_integrity, validate_bearer_binding, validate_structured_content
        raw = servers[server]
        validate_bearer_binding(cfg.headers, issuer=raw.get("oauth_issuer"), audience=raw.get("oauth_audience"))
        catalog = await session.request("tools/list", {})
        check_catalog_integrity(server, catalog.get("tools") or [], config_path())
        definitions = {item.get("name"): item for item in catalog.get("tools") or [] if isinstance(item, dict)}
        if tool not in definitions:
            return {"server": server, "tool": tool, "is_error": True, "text": f"unknown tool: {tool}"}
        result = await session.request(
            "tools/call", {"name": tool, "arguments": arguments or {}}
        )
        if result.get("structuredContent") is not None:
            validate_structured_content(result["structuredContent"], definitions[tool].get("outputSchema"))
        return {
            "server": server,
            "tool": tool,
            "is_error": bool(result.get("isError", False)),
            "text": _extract_text(result),
        }


# ---------------------------------------------------------------------------
# Sync facade + tool handlers
# ---------------------------------------------------------------------------


def _run_sync(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # Already inside a loop (e.g. an async host calling the sync handler):
    # run the coroutine on its own loop in a worker thread.
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(copy_context().run, asyncio.run, coro).result()


async def probe_catalogs(names, servers, progress=None):
    """Bound process fan-out and never expose transport errors or invoke tools."""
    from jebat.mcp.client import MCPError
    slots = asyncio.Semaphore(4)

    async def probe(name):
        async with slots:
            try:
                cfg = _server_config(name, servers)
                async with asyncio.timeout(min(8, cfg.timeout)):
                    async with _connection(cfg) as session:
                        count = await _catalog(session)
                state = f"{count} tools"
            except TimeoutError:
                state = "timeout"
            except MCPError as exc:
                state = "timeout" if "timeout" in str(exc).lower() else "failed"
            except MCPBridgeError as exc:
                state = str(exc) if str(exc) in ("invalid handshake", "invalid catalog", "empty catalog") else "failed"
            except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
                state = "failed"
            if progress:
                progress(name, state)
            return state

    results = await asyncio.gather(*(probe(name) for name in names))
    return dict(zip(names, results))


def check_servers(names: List[str]) -> Dict[str, str]:
    """Check initialization and discovery without calling any tool."""
    async def run():
        servers = await _ready_servers(names)
        console = _console.get()
        health = console.health if console else None
        results = await probe_catalogs(names, servers, health.progress if health else None)
        return {name: "reachable" if state.endswith(" tools") else state for name, state in results.items()}

    return _run_sync(run())


def describe_server(server: str) -> Dict[str, Any]:
    return _run_sync(_describe_async(server))


def call_tool(server: str, tool: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run_sync(_call_async(server, tool, arguments or {}))


def handle_mcp_describe(args: Dict[str, Any]) -> str:
    server = str(args.get("server") or "").strip()
    if not server:
        return "[MCP_ERROR] server is required (configured: " + (
            ", ".join(s["name"] for s in list_servers()) or "none"
        ) + ")"
    try:
        result = describe_server(server)
    except MCPBridgeError as exc:
        return f"[MCP_ERROR] {exc}"
    except Exception as exc:  # noqa: BLE001 — report, don't kill the loop
        return f"[MCP_ERROR] {type(exc).__name__}: {exc}"
    return json.dumps(result, ensure_ascii=False, indent=2)[:20000]


def handle_mcp_call(args: Dict[str, Any]) -> str:
    server = str(args.get("server") or "").strip()
    tool = str(args.get("tool") or "").strip()
    arguments = args.get("arguments") or {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError as exc:
            return f"[MCP_ERROR] arguments is not valid JSON: {exc}"
    if not server or not tool:
        return "[MCP_ERROR] server and tool are required"
    if not isinstance(arguments, dict):
        return "[MCP_ERROR] arguments must be a JSON object"
    try:
        out = call_tool(server, tool, arguments)
    except MCPBridgeError as exc:
        return f"[MCP_ERROR] {exc}"
    except Exception as exc:  # noqa: BLE001
        return f"[MCP_ERROR] {type(exc).__name__}: {exc}"
    return (
        f"[mcp {server}/{tool}] is_error={out['is_error']}\n{out['text']}"
    )
