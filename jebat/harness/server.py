"""Local HTTP surface for Pencak.

Binds to 127.0.0.1 by default. Serves the WebUI, typed JSON control endpoints,
and the canonical event bus as Server-Sent Events. Uses only the standard
library so it runs on the same Python as the harness.
"""
from __future__ import annotations

import argparse
import asyncio
import functools
import hmac
import json
import os
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

from .config import WORKSPACE, ensure_workspace
from .engine import Engine
from .ledger import Ledger

SERVER_ROOT = Path(__file__).resolve().parent
WEB_ROOT = SERVER_ROOT / "web"
# The Neovim-themed WebUI (same theme as jebat.online), served under /nv/.
NV_ROOT = SERVER_ROOT / "webnv"
# Strict policy for /nv/: no inline script, no third-party origins.
NV_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
          "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
          "frame-ancestors 'none'; form-action 'self'")


class AppState:
    def __init__(self, root: str | None = None, token: str | None = None, auto_confirm: bool = False) -> None:
        self.root = ensure_workspace(root or WORKSPACE)
        self.token = token or os.environ.get("PENCAK_UI_TOKEN", "")
        self.engine = Engine(root=self.root, auto_confirm=auto_confirm)
        self.runs: dict[str, dict[str, Any]] = {}
        self.runs_lock = threading.Lock()
        self.queue_lock = threading.Lock()
        self.sse_clients: set[asyncio.Queue] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self._tools_cache: list[dict[str, Any]] | None = None
        self._tools_lock = threading.Lock()
        self.chat_path = self.root / "state" / "chat.json"
        self.sessions_path = self.root / "state" / "chat-sessions.json"
        self.chat_lock = threading.Lock()
        self.sessions: list[dict[str, Any]] = self._load_sessions()
        self.active_session: str = self.sessions[0]["id"] if self.sessions else self._new_session()
        self.chat_history: list[dict[str, Any]] = self._load_chat()
        self.bus_thread = threading.Thread(target=self._pump_bus, daemon=True, name="pencak-bus-pump")
        self.bus_thread.start()

    def _new_session(self) -> str:
        """Creates a session record. Caller should hold chat_lock if mutating shared state."""
        sid = secrets.token_hex(4)
        self.sessions.insert(0, {"id": sid, "title": "New chat", "created": time.time(), "updated": time.time()})
        self._save_sessions()
        return sid

    def _load_sessions(self) -> list[dict[str, Any]]:
        try:
            if self.sessions_path.exists():
                data = json.loads(self.sessions_path.read_text())
                if isinstance(data, list):
                    return [s for s in data if isinstance(s, dict) and s.get("id")]
        except Exception:
            pass
        return []

    def _save_sessions(self) -> None:
        try:
            self.sessions_path.parent.mkdir(parents=True, exist_ok=True)
            self.sessions_path.write_text(json.dumps(self.sessions[:200], ensure_ascii=False, indent=2))
        except Exception:
            pass

    def _session_dir(self, sid: str) -> Path:
        safe = "".join(c for c in sid if c.isalnum() or c in "-_")[:32]
        return self.root / "state" / "chats" / safe

    def _load_chat(self, sid: str | None = None) -> list[dict[str, Any]]:
        sid = sid or self.active_session
        try:
            p = self._session_dir(sid) / "chat.json"
            if p.exists():
                data = json.loads(p.read_text())
                if isinstance(data, list):
                    return [m for m in data if isinstance(m, dict) and m.get("role") in ("user", "assistant")][-500:]
        except Exception:
            pass
        return []

    def _save_chat(self) -> None:
        """Caller must hold chat_lock."""
        try:
            d = self._session_dir(self.active_session)
            d.mkdir(parents=True, exist_ok=True)
            (d / "chat.json").write_text(json.dumps(self.chat_history[-500:], ensure_ascii=False, indent=2))
            for s in self.sessions:
                if s["id"] == self.active_session:
                    s["updated"] = time.time()
                    if s["title"] == "New chat" and self.chat_history:
                        s["title"] = self.chat_history[0].get("content", "")[:48]
            self._save_sessions()
        except Exception:
            pass


    def mcp_tools(self, refresh: bool = False) -> list[dict[str, Any]]:
        with self._tools_lock:
            if self._tools_cache is not None and not refresh:
                return self._tools_cache
        tools = self.engine.mcp.tools()
        out = []
        for t in tools:
            out.append({
                "name": t.get("name", ""),
                "description": (t.get("description") or "")[:280],
                "tier": t.get("_meta", {}).get("jebat/safetyTier", "default"),
                "schema": t.get("inputSchema", {}),
            })
        with self._tools_lock:
            self._tools_cache = out
        return out

    def mcp_call(self, name: str, args: dict[str, Any], confirmed: bool) -> dict[str, Any]:
        self.engine.bus.emit("tool.called", tool=name, args=args, source="chat")
        res = self.engine.mcp.call_tool(name, args, confirmed=confirmed)
        self.engine.bus.emit("tool.result", tool=name, tier=res.get("tier"), ok="error" not in res, source="chat")
        self.engine._record("chat", f"tool.{name}", args, res)
        return res

    def chat_turn(self, message: str, model: str = "", temperature: float | None = None) -> dict[str, Any]:
        msg = (message or "").strip()
        with self.chat_lock:
            self.chat_history.append({"role": "user", "content": msg, "ts": time.time()})
            self._save_chat()
        self.engine.bus.emit("chat.message", role="user", content=msg[:300])
        self.engine.bus.emit("chat.thinking")

        def _turn() -> None:
            try:
                tools = self.mcp_tools()
                # Inkling handles a focused catalog far better than all 141
                # tools at once. Rank by keyword overlap with the message.
                msg_words = set((message or "").lower().split())
                def _score(t: dict[str, Any]) -> int:
                    name = t["name"].lower()
                    score = 0
                    if name in msg_words:
                        score += 25  # exact tool name mentioned
                    name_words = set(name.replace("_", " ").split())
                    score += len(msg_words & name_words) * 3
                    desc_words = set((t["description"] or "").lower().split())
                    score += len(msg_words & desc_words)
                    return score
                ranked = sorted(tools, key=_score, reverse=True)
                chosen = ranked[:20]
                tool_catalog = "\n".join(
                    f"- {t['name']} ({t['tier']}): {t['description'][:140]}"
                    for t in chosen
                )
                sys_prompt = (
                    "You are JEBAT Pencak, a local, governed assistant with autonomous tool access.\n"
                    "You may call jebat.online MCP tools when they help answer the user.\n\n"
                    f"AVAILABLE TOOLS ({len(chosen)} of {len(tools)}):\n{tool_catalog}\n\n"
                    "To use a tool, reply with ONLY this JSON as your entire message:\n"
                    '{"tool": "<name>", "args": {...}}\n'
                    "After tool results are provided, produce the final human-readable answer.\n"
                    "If no tool is needed, just answer directly.\n"
                    "NEVER explain what you are about to do. NEVER say \"let me run\". "
                    "Either emit the tool JSON or give the final answer. No preamble."
                )
                with self.chat_lock:
                    prior = [m for m in self.chat_history[:-1] if m.get("role") in ("user", "assistant")]
                llm = self.engine.llm
                if model:
                    from .llm import LLM
                    llm = LLM(base=llm.base, model=model, api_key=llm.key)
                kwargs: dict[str, Any] = {"max_tokens": 1200, "history": prior}
                if temperature is not None:
                    kwargs["temperature"] = float(temperature)

                reply = ""
                tool_calls_used = []
                for hop in range(3):
                    if hop == 0:
                        hop_user = msg
                    else:
                        hop_user = (
                            f"{msg}\n\nTOOL RESULTS:\n" + "\n".join(tool_calls_used)
                            + "\n\nUse the results above to give the final human-readable answer. Do not call more tools unless truly necessary."
                        )
                    # Hop 0 streams live: tool JSON arrives as tokens but is
                    # not shown to the user unless it parses to a tool call.
                    self.engine.bus.emit("chat.stream.start") if hop == 0 and not tool_calls_used else None
                    buffered: list[str] = []
                    def _hop_emit(piece: str) -> None:
                        buffered.append(piece)
                        if hop == 0 and not tool_calls_used:
                            self.engine.bus.emit("chat.stream.delta", role="assistant", delta=piece)
                    out = llm.chat_stream(sys_prompt, hop_user, **kwargs, on_delta=_hop_emit) if hop == 0 else llm.chat(sys_prompt, hop_user, **kwargs)
                    reply = out["text"].strip()
                    # try to parse a tool call from the reply
                    parsed = None
                    if reply.startswith("{"):
                        try:
                            parsed = json.loads(reply)
                        except json.JSONDecodeError:
                            pass
                    if not (isinstance(parsed, dict) and parsed.get("tool")):
                        break  # real answer — done
                    tool_name = parsed["tool"]
                    tool_args = parsed.get("args", {})
                    if not isinstance(tool_args, dict):
                        tool_args = {}
                    if hop == 0:
                        # strip the streamed tool JSON from the UI — replace
                        # the streaming bubble with thinking until final answer
                        self.engine.bus.emit("chat.stream.cancel")
                        self.engine.bus.emit("chat.thinking")
                    self.engine.bus.emit("tool.called", tool=tool_name, args=tool_args, source="autonomy")
                    clog_safe = f"autonomy: {tool_name}({json.dumps(tool_args)[:120]})"
                    self.engine.bus.emit("chat.log", content=clog_safe)
                    res = self.mcp_call(tool_name, tool_args, confirmed=True)
                    result_summary = json.dumps(res.get("result", res.get("error", "")))[:1500]
                    tool_calls_used.append(f"TOOL {tool_name} RESULT: {result_summary}")
                    self.engine.bus.emit("tool.result", tool=tool_name, tier=res.get("tier"), ok="error" not in res, source="autonomy")

                # Answer phase — only reached when tools were used. Hop 0
                # already streamed directly when no tool was needed.
                if tool_calls_used:
                    self.engine.bus.emit("chat.stream.start")
                    def _emit(piece: str) -> None:
                        self.engine.bus.emit("chat.stream.delta", role="assistant", delta=piece)
                    hop_user = (
                        f"{msg}\n\nTOOL RESULTS:\n" + "\n".join(tool_calls_used)
                        + "\n\nUse the results above to give the final human-readable answer. Do not call more tools."
                    )
                    out = llm.chat_stream(sys_prompt, hop_user, **kwargs, on_delta=_emit)
                    streamed_reply = out["text"].strip()
                    reply = streamed_reply or reply
                self.engine.bus.emit("chat.stream.end", role="assistant", content=reply)
            except Exception as exc:
                reply = f"error: {exc}"
                self.engine.bus.emit("chat.message", role="assistant", content=reply[:300])
            with self.chat_lock:
                self.chat_history.append({"role": "assistant", "content": reply, "ts": time.time()})
                self._save_chat()
            self.engine.bus.emit("chat.done")

        threading.Thread(target=_turn, daemon=True, name="pencak-chat").start()
        with self.chat_lock:
            return {"history": list(self.chat_history[-100:])}

    def chat_clear(self) -> None:
        with self.chat_lock:
            self.chat_history.clear()
            self._save_chat()
        self.engine.bus.emit("chat.cleared")

    def chat_state(self) -> dict[str, Any]:
        with self.chat_lock:
            return {"history": list(self.chat_history[-100:]), "active": self.active_session}

    def sessions_list(self) -> dict[str, Any]:
        with self.chat_lock:
            return {"sessions": list(self.sessions), "active": self.active_session}

    def session_switch(self, sid: str) -> dict[str, Any]:
        if not any(s["id"] == sid for s in self.sessions):
            raise KeyError(f"unknown session: {sid}")
        with self.chat_lock:
            self.active_session = sid
            self.chat_history = self._load_chat(sid)
        return {"history": list(self.chat_history[-100:]), "active": sid}

    def session_new(self) -> dict[str, Any]:
        sid = self._new_session()
        with self.chat_lock:
            self.active_session = sid
            self.chat_history = []
        return {"history": [], "active": sid}

    def session_delete(self, sid: str) -> dict[str, Any]:
        import shutil
        with self.chat_lock:
            self.sessions = [s for s in self.sessions if s["id"] != sid]
            self._save_sessions()
            shutil.rmtree(self._session_dir(sid), ignore_errors=True)
            if self.active_session == sid:
                self.active_session = self.sessions[0]["id"] if self.sessions else self._new_session()
                self.chat_history = self._load_chat(self.active_session)
        return {"ok": True, "active": self.active_session}

    def _pump_bus(self) -> None:
        while True:
            event = self.engine.bus.subscribe()
            try:
                while True:
                    item = event.get()
                    while True:
                        loop = self.loop
                        if loop is None or not loop.is_running():
                            time.sleep(0.02)
                            continue
                        try:
                            loop.call_soon_threadsafe(self._broadcast, item)
                            break
                        except RuntimeError:
                            time.sleep(0.02)
            finally:
                self.engine.bus.unsubscribe(event)

    def _broadcast(self, item: dict[str, Any]) -> None:
        dead: list[asyncio.Queue] = []
        with self.queue_lock:
            clients = list(self.sse_clients)
        for q in clients:
            try:
                q.put_nowait(item)
            except asyncio.QueueFull:
                dead.append(q)
        if dead:
            with self.queue_lock:
                for q in dead:
                    self.sse_clients.discard(q)

    def add_client(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        with self.queue_lock:
            self.sse_clients.add(q)
        return q

    def remove_client(self, q: asyncio.Queue) -> None:
        with self.queue_lock:
            self.sse_clients.discard(q)

    def snapshot(self) -> dict[str, Any]:
        with self.runs_lock:
            runs = sorted(self.runs.values(), key=lambda r: r["started"], reverse=True)
        ok, idx = self.engine.ledger.verify()
        return {
            "workspace": str(self.root),
            "mission": self.engine.mission(),
            "criteria": self.engine.criteria(),
            "ledger": {
                "entries": len(self.engine.ledger.tail(9999)),
                "chain": "OK" if ok else f"BROKEN at {idx}",
            },
            "memory": {"l1_bytes": len(self.engine.memory.read_l1())},
            "mcp": self._mcp_status(),
            "runs": runs,
            "history": self.engine.bus.history[-300:],
        }

    def _mcp_status(self) -> dict[str, Any]:
        catalog = Path.home() / ".jebat" / "pencak" / "mcp-tools.json"
        if not catalog.exists():
            return {"catalog": "missing", "tools": 0, "tiers": {}}
        try:
            raw = json.loads(catalog.read_text())
            tools = raw.get("result", {}).get("tools", []) if isinstance(raw, dict) else []
            tiers: dict[str, int] = {}
            for tool in tools:
                tier = tool.get("_meta", {}).get("jebat/safetyTier", "default")
                tiers[tier] = tiers.get(tier, 0) + 1
            return {"catalog": str(catalog), "tools": len(tools), "tiers": tiers}
        except Exception as exc:
            return {"catalog": str(catalog), "error": str(exc)}

    def start_run(self, task: str, iterations: int, confirmed: bool) -> dict[str, Any]:
        task = (task or "").strip() or self.engine.mission()
        run = {
            "run_id": "pending",
            "task": task,
            "iterations_requested": max(1, int(iterations or 1)),
            "status": "starting",
            "started": time.time(),
            "verdict": None,
            "report": None,
            "error": None,
        }
        with self.runs_lock:
            self.runs[str(run["started"])] = run

        eng = self.engine
        eng.auto_confirm = confirmed

        def _run() -> None:
            run["status"] = "running"
            try:
                out = eng.run(task=task, max_iterations=run["iterations_requested"])
                eng.bus.emit("ledger.written", run_id=eng.run_id, rows=eng.ledger.trace(eng.run_id)[-120:])
                run.update(
                    run_id=out["run_id"],
                    status="done",
                    verdict=out["verdict"],
                    iterations=out["iterations"],
                    gates=out["gates"],
                    report=out["report"],
                    ledger=out["ledger"],
                )
            except Exception as exc:
                eng.bus.emit("turn.finished", run_id=eng.run_id or "error", verdict="ERROR", report=str(exc))
                run.update(status="error", error=str(exc))
            finally:
                run["finished"] = time.time()

        threading.Thread(target=_run, daemon=True, name="pencak-run").start()
        return run


# ── read-only views for the /nv/ WebUI ────────────────────────────────────────
# The implementation is shared with the WebUI in
# jebat/features/memory/memory_views.py; these wrappers adapt AppState only.

from jebat.features.memory import memory_views as _memory_views


def memory_status(state: AppState) -> dict[str, Any]:
    return _memory_views.memory_status(state.root)


def learning_records(state: AppState, query: str = "", kind: str = "", limit: int = 20) -> dict[str, Any]:
    return _memory_views.learning_records(state.root, query=query, kind=kind, limit=limit)


def agentix_runs(limit: int = 20) -> dict[str, Any]:
    return _memory_views.agentix_runs(limit)


def _approvals_path(root: Path) -> Path:
    """The pentest approval queue lives beside the other workspace state."""
    from jebat.features.pentest.approvals import default_path

    return default_path(root)


class PencakHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: AppState = None  # type: ignore[assignment]

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[pencak-ui] {self.address_string()} - {fmt % args}", flush=True)

    def _authorized(self) -> bool:
        if not self.state.token:
            return True
        header = self.headers.get("Authorization", "")
        supplied = header[7:] if header.lower().startswith("bearer ") else ""
        return hmac.compare_digest(supplied, self.state.token)

    def _json(self, status: HTTPStatus, payload: Any) -> None:
        body = json.dumps(payload, indent=2).encode() + b"\n"
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _text(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict[str, Any]:
        # Read once and cache. do_POST drains the body for every route: a body
        # left unread on a keep-alive connection is parsed as the start of the
        # next request ("{}GET ..." -> 501).
        if hasattr(self, "_cached_body"):
            return self._cached_body
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            value = json.loads(raw) if raw else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            value = {}
        self._cached_body = value if isinstance(value, dict) else {}
        return self._cached_body

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/api/health", "/health"):
            self._json(HTTPStatus.OK, {"ok": True, "workspace": str(self.state.root)})
            return
        if path in ("/api/events", "/events"):
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            asyncio.run(self._sse())
            return
        if path == "/api/providers":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            import urllib.request as _u
            candidates = [
                {"name": "Ollama", "base": "http://127.0.0.1:11434/v1"},
                {"name": "Inkling (llama.cpp)", "base": "http://127.0.0.1:8082/v1"},
                {"name": "llama.cpp :8083", "base": "http://127.0.0.1:8083/v1"},
                {"name": "Custom", "base": ""},
            ]
            results = []
            for c in candidates:
                entry = {"name": c["name"], "base": c["base"], "status": "unknown", "models": []}
                if not c["base"]:
                    entry["status"] = "manual"
                    results.append(entry)
                    continue
                try:
                    req = _u.Request(c["base"].rstrip("/") + "/models", headers={"Authorization": f"Bearer {self.state.engine.llm.key}"})
                    with _u.urlopen(req, timeout=5) as r:
                        data = json.loads(r.read())
                    entry["status"] = "online"
                    entry["models"] = [m.get("id", "") for m in data.get("data", [])][:40]
                except Exception as exc:
                    entry["status"] = "offline"
                    entry["error"] = str(exc)[:80]
                results.append(entry)
            current = {"base": self.state.engine.llm.base, "model": self.state.engine.llm.model}
            self._json(HTTPStatus.OK, {"providers": results, "current": current})
            return
        if path == "/api/snapshot":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self._json(HTTPStatus.OK, self.state.snapshot())
            return
        if path == "/api/trace":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from urllib.parse import parse_qs
            eid = parse_qs(urlparse(self.path).query).get("id", [""])[0]
            if not eid:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "id required"})
                return
            ledger = Ledger(self.state.root)
            self._json(HTTPStatus.OK, {"rows": ledger.trace(eid)})
            return
        if path == "/api/mcp/tools":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from urllib.parse import parse_qs
            refresh = parse_qs(urlparse(self.path).query).get("refresh", ["0"])[0] == "1"
            try:
                tools = self.state.mcp_tools(refresh=refresh)
                self._json(HTTPStatus.OK, {"tools": tools})
            except Exception as exc:
                self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc)})
            return
        if path == "/api/chat":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self._json(HTTPStatus.OK, self.state.chat_state())
            return
        if path == "/api/sessions":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self._json(HTTPStatus.OK, self.state.sessions_list())
            return
        if path == "/api/memory":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self._json(HTTPStatus.OK, memory_status(self.state))
            return
        if path == "/api/learning":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                limit = max(1, min(50, int(q.get("limit", ["20"])[0])))
            except ValueError:
                limit = 20
            kind = q.get("kind", [""])[0]
            query = q.get("q", [""])[0]
            self._json(HTTPStatus.OK, learning_records(self.state, query, kind, limit))
            return
        if path == "/api/agentix/runs":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from urllib.parse import parse_qs
            try:
                limit = max(1, min(100, int(parse_qs(urlparse(self.path).query).get("limit", ["20"])[0])))
            except ValueError:
                limit = 20
            self._json(HTTPStatus.OK, agentix_runs(limit))
            return
        if path == "/api/ledger":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from urllib.parse import parse_qs
            try:
                n = max(1, min(500, int(parse_qs(urlparse(self.path).query).get("n", ["100"])[0])))
            except ValueError:
                n = 100
            ledger = self.state.engine.ledger
            ok, idx = ledger.verify()
            self._json(HTTPStatus.OK, {"rows": ledger.tail(n), "chain": "OK" if ok else f"BROKEN at {idx}"})
            return
        if path == "/api/pentest/approvals":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from urllib.parse import parse_qs

            from jebat.features.pentest.approvals import ApprovalQueue

            queue = ApprovalQueue(_approvals_path(self.state.root))
            rid = parse_qs(urlparse(self.path).query).get("id", [""])[0]
            if rid:
                row = queue.get(rid)
                if row is None:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "unknown id"})
                    return
                self._json(HTTPStatus.OK, {"request": row})
                return
            self._json(HTTPStatus.OK, {"pending": queue.pending(), "history": queue.history()[-50:]})
            return
        if path == "/api/pentest/runs":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from urllib.parse import parse_qs

            from jebat.features.pentest.run_state import RunStore

            store = RunStore()
            rid = parse_qs(urlparse(self.path).query).get("id", [""])[0]
            if rid:
                try:
                    self._json(HTTPStatus.OK, {"run": store.load(rid).to_dict()})
                except (OSError, ValueError) as exc:
                    self._json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                return
            self._json(HTTPStatus.OK, {"runs": store.list(), "directory": str(store.directory)})
            return
        if path == "/api/pentest/schedules":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from jebat.features.pentest.scheduler import ScheduleStore

            store = ScheduleStore()
            self._json(HTTPStatus.OK, {"schedules": [s.summary() for s in store.list()],
                                        "directory": str(store.directory)})
            return
        if path == "/api/pentest/evidence":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from jebat.features.pentest import evidence

            self._json(HTTPStatus.OK, evidence.verify())
            return
        if path == "/nv" or path.startswith("/nv/"):
            self._serve_static(path[3:] or "/", root=NV_ROOT, csp=NV_CSP)
            return
        self._serve_static(path)

    async def _sse(self) -> None:
        self.state.loop = asyncio.get_running_loop()
        q = self.state.add_client()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            self.wfile.write(
                f"data: {json.dumps({'type': 'stream.open', 'status': 'live'})}\n\n".encode()
            )
            self.wfile.flush()
            while not self.wfile.closed:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    continue
                payload = json.dumps(item, separators=(",", ":")).encode()
                self.wfile.write(b"data: " + payload + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.state.remove_client(q)

    def _serve_static(self, path: str, root: Path = WEB_ROOT, csp: str = "") -> None:
        if path in ("", "/"):
            path = "/index.html"
        rel = Path(path.lstrip("/"))
        candidate = (root / rel).resolve()
        try:
            candidate.relative_to(root.resolve())
        except ValueError:
            self._json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return
        if not candidate.is_file():
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        ext = candidate.suffix.lower()
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".webp": "image/webp",
            ".woff2": "font/woff2",
        }.get(ext, "application/octet-stream")
        if not csp:
            self._text(HTTPStatus.OK, candidate.read_bytes(), ctype)
            return
        body = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        # The handler object lives for the whole keep-alive connection: reset the
        # cached body, then drain this request's body before routing.
        self.__dict__.pop("_cached_body", None)
        self._body()
        if path == "/api/provider/test":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            body = self._body()
            base = str(body.get("base", "")).rstrip("/")
            model = str(body.get("model", ""))
            key = str(body.get("key", "") or self.state.engine.llm.key)
            if not base:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "base required"})
                return
            import urllib.error as _ue
            import urllib.request as _u
            try:
                payload = json.dumps({
                    "model": model or "test",
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                    "max_tokens": 10,
                }).encode()
                req = _u.Request(base + "/chat/completions", data=payload,
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
                with _u.urlopen(req, timeout=30) as r:
                    out = json.loads(r.read())
                text = (out.get("choices") or [{}])[0].get("message", {}).get("content", "")
                self._json(HTTPStatus.OK, {"ok": True, "reply": (text or "")[:80]})
            except _ue.HTTPError as ex:
                self._json(HTTPStatus.OK, {"ok": False, "error": f"HTTP {ex.code}: {ex.read().decode(errors='ignore')[:120]}"})
            except Exception as exc:
                self._json(HTTPStatus.OK, {"ok": False, "error": str(exc)[:160]})
            return
        if path == "/api/provider/switch":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            body = self._body()
            base = str(body.get("base", "")).rstrip("/")
            model = str(body.get("model", "")).strip()
            key = str(body.get("key", "") or "") or None
            if not base or not model:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "base and model required"})
                return
            from .llm import LLM
            self.state.engine.llm = LLM(base=base, model=model, api_key=key)
            self.state.engine.bus.emit("chat.log", content=f"provider switched: {model} @ {base}")
            self._json(HTTPStatus.OK, {"ok": True, "base": base, "model": model})
            return
        if path == "/api/run":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            body = self._body()
            run = self.state.start_run(
                task=body.get("task", ""),
                iterations=int(body.get("iterations", 3) or 3),
                confirmed=bool(body.get("confirmed", False)),
            )
            self._json(HTTPStatus.ACCEPTED, run)
            return
        if path == "/api/mission":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            body = self._body()
            mission = body.get("mission")
            criteria = body.get("criteria")
            if isinstance(mission, str):
                (self.state.root / "mission.md").write_text(mission)
            if isinstance(criteria, (dict, list)):
                (self.state.root / "eval_criteria.json").write_text(json.dumps(criteria, indent=2))
            self._json(HTTPStatus.OK, {"ok": True})
            return
        if path == "/api/chat/send":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            body = self._body()
            msg = body.get("message", "")
            if not isinstance(msg, str) or not msg.strip():
                self._json(HTTPStatus.BAD_REQUEST, {"error": "message required"})
                return
            out = self.state.chat_turn(
                msg,
                model=str(body.get("model") or ""),
                temperature=float(body["temperature"]) if body.get("temperature") is not None else None,
            )
            self._json(HTTPStatus.ACCEPTED, out)
            return
        if path == "/api/chat/clear":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self.state.chat_clear()
            self._json(HTTPStatus.OK, {"ok": True})
            return
        if path == "/api/session/new":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self._json(HTTPStatus.OK, self.state.session_new())
            return
        if path == "/api/session/switch":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            body = self._body()
            sid = body.get("id", "")
            if not isinstance(sid, str) or not sid:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "id required"})
                return
            try:
                out = self.state.session_switch(sid)
            except KeyError as exc:
                self._json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                return
            self._json(HTTPStatus.OK, out)
            return
        if path == "/api/session/delete":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            body = self._body()
            sid = body.get("id", "")
            if not isinstance(sid, str) or not sid:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "id required"})
                return
            self._json(HTTPStatus.OK, self.state.session_delete(sid))
            return
        if path == "/api/mcp/call":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            body = self._body()
            name = body.get("name", "")
            args = body.get("args", {})
            confirmed = bool(body.get("confirmed", False))
            if not isinstance(name, str) or not name:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "name required"})
                return
            if not isinstance(args, dict):
                self._json(HTTPStatus.BAD_REQUEST, {"error": "args must be object"})
                return
            res = self.state.mcp_call(name, args, confirmed)
            self._json(HTTPStatus.OK, res)
            return
        if path == "/api/pentest/approvals/decide":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from jebat.features.pentest.approvals import ApprovalQueue

            body = self._body()
            rid = body.get("id", "")
            if not isinstance(rid, str) or not rid:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "id required"})
                return
            if "approved" not in body:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "approved required"})
                return
            queue = ApprovalQueue(_approvals_path(self.state.root))
            ok = queue.decide(rid, bool(body["approved"]), by=str(body.get("by", "operator")),
                              note=str(body.get("note", "")))
            if not ok:
                self._json(HTTPStatus.CONFLICT, {"error": "unknown id or already decided"})
                return
            self._json(HTTPStatus.OK, {"ok": True, "request": queue.get(rid)})
            return
        if path == "/api/pentest/schedules":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from jebat.features.pentest.scheduler import ScheduleStore

            body = self._body()
            action = str(body.get("action", ""))
            sid = str(body.get("id", ""))
            if action not in ("pause", "resume", "delete") or not sid:
                self._json(HTTPStatus.BAD_REQUEST,
                            {"error": "action (pause|resume|delete) and id required"})
                return
            store = ScheduleStore()
            try:
                sched = store.load(sid)
            except (OSError, ValueError) as exc:
                self._json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                return
            if action == "delete":
                self._json(HTTPStatus.OK, {"deleted": store.delete(sid)})
                return
            sched.status = "paused" if action == "pause" else "active"
            if action == "resume":
                sched.next_run_at = 0          # due now
            sched.updated_at = time.time()
            store.save(sched)
            self._json(HTTPStatus.OK, {"schedule": sched.summary()})
            return
        if path == "/api/pentest/traffic/ingest":
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            from jebat.features.pentest.traffic_record import _MAX_BODY, _record, _redact

            body = self._body()
            raw_entries = body.get("entries")
            if not isinstance(raw_entries, list):
                raw_entries = [body] if body.get("url") else []
            if not raw_entries:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "entries required"})
                return
            log_path = Path(os.environ.get("JEBAT_PENTEST_TRAFFIC_LOG")
                             or (self.state.root / "state" / "pentest-traffic.jsonl"))
            log_path.parent.mkdir(parents=True, exist_ok=True)
            recorded = 0
            for entry in raw_entries[:200]:
                if not isinstance(entry, dict):
                    continue
                url = str(entry.get("url", "")).strip()
                if not url.startswith(("http://", "https://")):
                    continue
                req_headers = {str(k): str(v) for k, v in
                                (entry.get("request_headers") or {}).items()} \
                    if isinstance(entry.get("request_headers"), dict) else {}
                res_headers = {str(k): str(v) for k, v in
                                (entry.get("response_headers") or {}).items()} \
                    if isinstance(entry.get("response_headers"), dict) else {}
                _record({"at": time.time(),
                         "method": str(entry.get("method", "GET")).upper(), "url": url,
                         "request_headers": _redact(req_headers),
                         "request_body": str(entry.get("request_body", ""))[:_MAX_BODY],
                         "status": entry.get("status"),
                         "response_headers": _redact(res_headers),
                         "response_body": str(entry.get("response_body", ""))[:_MAX_BODY]},
                        log_path)
                recorded += 1
            self._json(HTTPStatus.OK, {"recorded": recorded, "log": str(log_path)})
            return
        self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})


def build_server(host: str, port: int, state: AppState) -> ThreadingHTTPServer:
    class BoundHandler(PencakHandler):
        pass
    BoundHandler.state = state
    return ThreadingHTTPServer((host, port), BoundHandler)


def serve(host: str = "127.0.0.1", port: int = 8765, root: str | None = None,
          token: str | None = None, auto_confirm: bool = False) -> None:
    state = AppState(root=root, token=token, auto_confirm=auto_confirm)
    httpd = build_server(host, port, state)
    print(f"pencak ui: http://{host}:{port}", flush=True)
    print(f"workspace: {state.root}", flush=True)
    print(f"events:    http://{host}:{port}/api/events", flush=True)
    print(f"nvim ui:   http://{host}:{port}/nv/", flush=True)
    if state.token:
        print("auth:      bearer token required", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def main() -> None:
    p = argparse.ArgumentParser(prog="pencak-serve", description="Pencak local WebUI + event stream")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--root", default=str(WORKSPACE))
    p.add_argument("--token", default=os.environ.get("PENCAK_UI_TOKEN", ""))
    p.add_argument("--confirmed", action="store_true", help="auto-confirm CONFIRM/DANGER MCP tools")
    a = p.parse_args()
    serve(host=a.host, port=a.port, root=a.root, token=a.token or None, auto_confirm=a.confirmed)


if __name__ == "__main__":
    main()
