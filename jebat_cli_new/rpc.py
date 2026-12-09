"""`jebat rpc` — newline-delimited JSON-RPC 2.0 over stdio.

One JSON object per line on stdin, one JSON object per line on stdout.
stdout carries protocol only; all logs go to stderr.

Methods:
    initialize        -> {protocolVersion, serverInfo, capabilities}
    prompt            -> run the agent; params: {prompt, provider?, model?,
                         fallback?, yolo?, plan?, stream?, client_id?}  result: {text, tokens, tools, cancelled?}
    tool              -> execute one tool; params: {name, args, approved?}
                         result: {result}
    models            -> configured providers and models
    skills            -> available skills
    tools             -> available tool names
    shutdown          -> exit 0

Notifications (no id):
    prompt/cancel     -> stop the running prompt; the reply comes back with
                         {cancelled: true} and whatever text already streamed

Prompts run one at a time on the main thread while a reader thread keeps
stdin free, so cancel and approvals are readable while a prompt is in flight
without moving any state off the thread that opened it.

Server-initiated requests (the client answers with the same id):
    approval_request  <- params: {action, details}
                         client replies: {id, result: {approved: bool}}

Notifications (no id) are accepted and ignored.
"""

from __future__ import annotations

import json
import queue
import sys
import threading
from typing import Any, Callable, Dict, Optional

PROTOCOL_VERSION = "2024-11-05"

# stdout is shared by the serve loop and the prompt worker: one writer at a time.
_EMIT_LOCK = threading.Lock()


def _emit(payload: Dict[str, Any]) -> None:
    line = json.dumps(payload, ensure_ascii=False) + "\n"
    with _EMIT_LOCK:
        sys.stdout.write(line)
        sys.stdout.flush()


def _result(msg_id: Any, result: Any) -> None:
    _emit({"jsonrpc": "2.0", "id": msg_id, "result": result})


def _error(msg_id: Any, code: int, message: str) -> None:
    _emit({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def _notify(method: str, params: Dict[str, Any]) -> None:
    """Server-initiated notification (no id, no reply expected)."""
    _emit({"jsonrpc": "2.0", "method": method, "params": params})


def _log(text: str) -> None:
    sys.stderr.write(f"[jebat rpc] {text}\n")
    sys.stderr.flush()


class PromptCancelled(BaseException):
    """Cancellation of the running prompt.

    Deliberately not an Exception: providers wrap their stream loops in
    `except Exception`, and a cancel must not be swallowed there.
    """


class RPCServer:
    # Only these are dispatchable. Built per instance so bound methods resolve.
    _METHOD_NAMES = ("initialize", "prompt", "tool", "models", "skills", "tools", "mcp", "sandbox", "update")

    def __init__(self, ns) -> None:
        self.ns = ns
        self.registry = None
        self.taskdb = None
        self.skills = None
        self.agent = None
        self._compute = None
        self._approval_seq = 0
        # Who is asking, set by the prompt being served: an approval can then
        # say which agent wants the tool. Only meaningful mid-prompt.
        self._prompt_agent: Optional[str] = None
        # Requests are queued by the stdin reader and run on the main thread,
        # one at a time - the thread that owns the state opened at startup.
        self._requests: "queue.Queue[Optional[dict]]" = queue.Queue()
        self._cancel = threading.Event()
        self._partial: list[str] = []
        self._approval_pending: Optional[dict] = None
        # Bind from the class: instance attributes (self.skills, ...) would
        # otherwise shadow same-named protocol methods and hide them.
        self._METHODS = {
            name: getattr(type(self), name).__get__(self) for name in self._METHOD_NAMES
        }
        # Non-interactive transport: never let confirm_action() read the
        # JSON-RPC stream as an answer. Ask the client (approval_request) and
        # wait for its verdict; --yolo pre-approves everything.
        import jebat_cli_new.safety as safety_mod

        safety_mod.CONFIRM_HOOK = self._request_approval

    # ── compute plane: disposable boxes and VMs for the agent ──────────────

    def sandbox(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """One surface for the agent's box: status | create | run | put | get |
        preview | stop. Local is a bwrap box; the ssh backend leases a real VM."""
        from pathlib import Path

        from jebat.harness.compute import ComputePlane

        if self._compute is None:
            self._compute = ComputePlane(Path.home() / ".jebat")
        plane = self._compute
        action = params.get("action") or "status"
        lease = params.get("lease") or ""
        if action == "status":
            return plane.status()
        if action == "create":
            return plane.sandbox_create(
                name=params.get("name") or None,
                backend=params.get("backend") or "local",
                host=params.get("host") or "",
                user=params.get("user") or "root",
            )
        if action == "run":
            if not lease or not params.get("command"):
                raise ValueError("run needs lease and command")
            return plane.command_run(lease, params["command"], int(params.get("timeout") or 60))
        if action == "put":
            return plane.file_edit(lease, params.get("path") or "", params.get("content") or "")
        if action == "get":
            return plane.file_read(lease, params.get("path") or "")
        if action == "preview":
            return plane.preview_create(lease, params.get("html") or "")
        if action == "stop":
            return plane.destroy(lease)
        raise ValueError(f"unknown sandbox action: {action}")

    def _request_approval(self, action: str, details: str) -> bool:
        if self.ns.yolo:
            return True
        self._approval_seq += 1
        approval_id = f"approval-{self._approval_seq}"
        waiter: Dict[str, Any] = {"id": approval_id, "approved": False, "event": threading.Event()}
        self._approval_pending = waiter
        payload: Dict[str, Any] = {"action": action, "details": details}
        if self._prompt_agent:
            payload["agent"] = self._prompt_agent
        _emit({
            "jsonrpc": "2.0",
            "id": approval_id,
            "method": "approval_request",
            "params": payload,
        })
        # serve() owns stdin and hands the verdict over when it arrives.
        waiter["event"].wait()
        self._approval_pending = None
        return bool(waiter["approved"])

    # ── lazy singletons ─────────────────────────────────────────────────────

    def _ensure(self) -> None:
        if self.registry is not None:
            return
        from jebat_cli_new.jebat import ProviderRegistry, SkillManager, TaskDB

        self.registry = ProviderRegistry()
        self.taskdb = TaskDB()
        self.skills = SkillManager()

    def _agent(self):
        from jebat_cli_new.jebat import Agent

        self._ensure()
        if self.agent is None:
            self.agent = Agent(
                self.registry, self.taskdb, self.skills,
                yolo=self.ns.yolo, plan_first=self.ns.plan,
                ghost_mode=True,
            )
            self.agent.spinner = _NullSpinner()
        return self.agent

    # ── methods ─────────────────────────────────────────────────────────────

    def initialize(self, params: Dict[str, Any]) -> Dict[str, Any]:
        from jebat_cli_new import __version__

        return {
            "protocolVersion": PROTOCOL_VERSION,
            "serverInfo": {"name": "jebat-rpc", "version": __version__},
            "capabilities": {"prompt": True, "tool": True, "streaming": True},
        }

    def prompt(self, params: Dict[str, Any]) -> Dict[str, Any]:
        text = (params.get("prompt") or "").strip()
        if not text:
            raise ValueError("params.prompt is required")
        agent = self._agent()
        # The desktop names the agent behind this prompt; approvals echo it.
        who = params.get("agent")
        self._prompt_agent = str(who) if who else None
        provider = params.get("provider")
        model = params.get("model")
        # Model to retry with when the primary call fails: {provider?, model}.
        # A bare string is taken as a model id on the same provider.
        fallback = params.get("fallback")
        if isinstance(fallback, str):
            fallback = {"model": fallback.strip()} if fallback.strip() else None
        if not isinstance(fallback, dict) or not fallback.get("model"):
            fallback = None
        # Per-prompt autonomy headroom from the desktop (falls back to defaults).
        max_iters = params.get("max_iterations")
        if isinstance(max_iters, int) and max_iters > 0:
            setattr(agent, "max_iterations", min(max_iters, 64))
        plan_first = params.get("plan_first")
        if isinstance(plan_first, bool):
            agent.plan_first = plan_first
        # Output budget for this call: a whole page needs more than 4k tokens,
        # and a reply cut mid-fence delivers nothing to a canvas.
        out = params.get("max_tokens")
        if isinstance(out, int) and out > 0:
            agent.max_output_tokens = min(out, 32000)
        # Streaming: text arrives as `prompt/delta` notifications while the
        # prompt runs; the final result is still the whole reply. client_id is
        # echoed back so a UI with several prompts in flight can route deltas.
        token_sink: Optional[Callable[[str], None]] = None
        if params.get("stream"):
            client_id = str(params.get("client_id") or "")

            def _emit_delta(chunk: str) -> None:
                # Cancel is checked here because this runs between tokens,
                # inside the provider's stream loop.
                if self._cancel.is_set():
                    raise PromptCancelled()
                self._partial.append(chunk)
                _notify("prompt/delta", {"client_id": client_id, "text": chunk})

            token_sink = _emit_delta

        step = agent.step(text, provider=provider, model=model, fallback=fallback,
                          on_token=token_sink)
        return {
            "text": step.response.text,
            "provider": step.response.provider,
            "model": step.response.model,
            "tokens": step.tokens,
            "latency_ms": step.latency_ms,
            "tools": step.tool_actions,
            "tool_log": step.tool_log,
        }

    def tool(self, params: Dict[str, Any]) -> Dict[str, Any]:
        from jebat_cli_new.tools import execute_tool

        name = params.get("name")
        if not name:
            raise ValueError("params.name is required")
        # A desktop client can approve a specific call (the UI's Approvals
        # panel), which is equivalent to yolo for that single invocation.
        approved = bool(params.get("approved"))
        result = execute_tool(
            name, params.get("args") or {}, yolo=self.ns.yolo or approved
        )
        return {"result": result}

    def models(self, params: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure()
        out = []
        for cfg in self.registry.list_all():
            out.append({
                "id": cfg.id, "kind": cfg.kind, "model": cfg.model,
                "active": cfg.id == self.registry.active_id,
            })
        return {"active": self.registry.active_id, "providers": out}

    def skills(self, params: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure()
        return {"skills": [{"name": n, "source": s} for n, s in self.skills.list_skills()]}

    def tools(self, params: Dict[str, Any]) -> Dict[str, Any]:
        from jebat_cli_new.tools import TOOL_DEFINITIONS

        return {"tools": [d.get("name") for d in TOOL_DEFINITIONS]}

    def update(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Report the latest release; the desktop shows the notice.

        Cached for an hour, so a UI poll is cheap. Never raises: an offline
        machine answers with the cached state or 'unknown', and the app keeps
        working -- an update notice is a convenience, not a dependency.
        """
        from jebat_cli_new.load_jebat import latest_release, update_summary

        release = latest_release(allow_network=True)
        summary = update_summary(release=release)
        return {
            "current": summary["current"],
            "latest": summary["latest"],
            "update_available": summary["update_available"],
            "url": (release or {}).get("url"),
            "published_at": (release or {}).get("published_at"),
        }

    # ── mcp / plugins ──────────────────────────────────────────────────────

    def mcp(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """List MCP servers + importable sources, or mutate with an action.

        actions: import {source|path, overwrite}, toggle {name, enabled},
                 remove {name}, add {name, transport, command|url, args, env}
        """
        import yaml
        from jebat_cli_new import config_import as ci

        config_path = ci.JEBAT_CONFIG_PATH
        action = params.get("action")
        result: Dict[str, Any] = {}

        if action == "import":
            source = params.get("source")
            path = params.get("path")
            if source and source not in ci._SOURCE_DEFAULTS and not path:
                raise ValueError(f"unknown source '{source}' (use omp | opencode | claude | path)")
            kind, src_path, raw = ci._load_source(str(source or "claude"), path)
            converted = [ci._convert(name, cfg) for name, cfg in raw.items()]
            merged = ci.merge_servers(converted, config_path, overwrite=bool(params.get("overwrite")))
            result = {"kind": kind, "source_path": str(src_path), **merged}

        elif action in ("toggle", "remove", "add"):
            data: Dict[str, Any] = {}
            if config_path.exists():
                data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            servers = data.setdefault("mcp", {}).setdefault("servers", [])
            name = str(params.get("name") or "").strip()
            if not name:
                raise ValueError("'name' is required")
            if action == "toggle":
                hit = False
                for s in servers:
                    if isinstance(s, dict) and s.get("name") == name:
                        s["enabled"] = bool(params.get("enabled"))
                        hit = True
                if not hit:
                    raise ValueError(f"no MCP server named '{name}'")
            elif action == "remove":
                data["mcp"]["servers"] = [
                    s for s in servers if not (isinstance(s, dict) and s.get("name") == name)
                ]
            else:
                entry: Dict[str, Any] = {
                    "name": name,
                    "transport": params.get("transport") or ("http" if params.get("url") else "stdio"),
                    "enabled": True,
                }
                if params.get("url"):
                    entry["url"] = params["url"]
                else:
                    entry["command"] = params.get("command") or ""
                    entry["args"] = list(params.get("args") or [])
                if params.get("env"):
                    entry["env"] = dict(params["env"])
                data["mcp"]["servers"] = [s for s in servers if not (isinstance(s, dict) and s.get("name") == name)]
                data["mcp"]["servers"].append(entry)
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
            result = {"ok": True}

        # Always return the current view (after any mutation).
        servers = []
        if config_path.exists():
            data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            for s in (data.get("mcp") or {}).get("servers") or []:
                if not isinstance(s, dict):
                    continue
                servers.append({
                    "name": s.get("name"),
                    "transport": s.get("transport") or ("http" if s.get("url") else "stdio"),
                    "enabled": bool(s.get("enabled", True)),
                    "where": s.get("url") or " ".join([str(s.get("command", ""))] + [str(a) for a in s.get("args") or []]).strip(),
                })
        sources = []
        for kind, paths in ci._SOURCE_DEFAULTS.items():
            found = next((str(p) for p in paths if p.exists()), None)
            sources.append({"id": kind, "path": found})
        return {"servers": servers, "sources": sources, "config": str(config_path), **result}

    # ── loop ────────────────────────────────────────────────────────────────

    def handle(self, req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        msg_id = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        if msg_id is None:
            return None  # notification
        if method == "shutdown":
            return {"stop": True}
        # Allowlist, not getattr: `serve` would block the loop and `handle`
        # would recurse. Only protocol methods are dispatchable.
        fn = self._METHODS.get(method) if isinstance(method, str) else None
        if fn is None:
            _error(msg_id, -32601, f"unknown method: {method}")
            return None
        try:
            _result(msg_id, fn(params))
        except ValueError as exc:
            _error(msg_id, -32602, str(exc))
        except Exception as exc:
            _error(msg_id, -32603, f"{type(exc).__name__}: {exc}")
        return None

    def _run_prompt(self, req: Dict[str, Any]) -> None:
        """One prompt, on the main thread - the thread that owns the state
        (and SQLite connections) opened at startup."""
        msg_id = req.get("id")
        params = req.get("params") or {}
        self._cancel.clear()
        self._partial = []
        try:
            _result(msg_id, self.prompt(params))
        except PromptCancelled:
            _result(msg_id, {
                "text": "".join(self._partial).strip(),
                "cancelled": True,
                "provider": "", "model": "", "tokens": 0, "latency_ms": 0,
                "tools": [], "tool_log": [],
            })
        except ValueError as exc:
            _error(msg_id, -32602, str(exc))
        except Exception as exc:
            _error(msg_id, -32603, f"{type(exc).__name__}: {exc}")
        finally:
            self._cancel.clear()

    def serve(self) -> int:
        # stdin is read on its own thread so cancel and approval verdicts still
        # arrive while a prompt runs. Requests themselves are handled on this
        # (main) thread, one at a time: the thread that owns the session,
        # memory and task stores opened at startup. Running them on a second
        # thread trips SQLite's same-thread rule.
        threading.Thread(target=self._read_stdin, name="rpc-reader", daemon=True).start()
        while True:
            req = self._requests.get()
            if req is None:
                return 0
            if req.get("method") == "prompt":
                self._run_prompt(req)
                continue
            if self.handle(req) == {"stop": True}:
                return 0

    def _read_stdin(self) -> None:
        """Reader: queue requests, act on notifications, never touch state."""
        while True:
            line = sys.stdin.readline()
            if not line:
                self._requests.put(None)
                return
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                _error(None, -32700, f"parse error: {exc}")
                continue
            if not isinstance(req, dict):
                _error(None, -32600, "request must be an object")
                continue
            # A verdict for the approval the main thread is blocked on.
            pending = self._approval_pending
            if pending is not None and req.get("id") == pending["id"]:
                pending["approved"] = bool((req.get("result") or {}).get("approved"))
                pending["event"].set()
                continue
            if req.get("id") is None:
                # Notification: only cancel has meaning here.
                if req.get("method") == "prompt/cancel":
                    self._cancel.set()
                    _log("cancel requested")
                continue
            self._requests.put(req)


class _NullSpinner:
    def start(self, *args, **kwargs):
        return None

    def stop(self):
        return None


def run_rpc(ns) -> int:
    """Entry point for --mode rpc."""
    server = RPCServer(ns)
    _log("serving JSON-RPC on stdio")
    return server.serve()
