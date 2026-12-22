"""Agent Client Protocol (ACP) core for JEBAT.

ACP (https://agentclientprotocol.com) is the "LSP for coding agents": an
editor hosts any agent over newline-delimited JSON-RPC 2.0 on stdio. This
module holds the protocol logic (method dispatch, streaming updates,
permission round-trips, cancellation); the runner that binds it to the JEBAT
CLI agent is ``jebat_cli_new/acp.py``.

Agent side implemented here:
    initialize              -> negotiate protocolVersion 1 + capabilities
    authenticate            -> no-op (no auth methods advertised)
    session/new             -> {sessionId}
    session/load            -> replay the stored transcript, then {}
    session/prompt          -> stream updates, then {stopReason}
    session/cancel          -> notification; aborts the running turn

Client-side requests the agent may send while a prompt runs:
    session/request_permission
    fs/read_text_file, fs/write_text_file   (when the client advertises them)
    terminal/*                             (when the client advertises it)
"""

from __future__ import annotations

import json
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional

PROTOCOL_VERSION = 1

# JSON-RPC error codes (spec-defined) plus the ACP range (-32000..-32099).
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
ACP_AUTH_REQUIRED = -32000
ACP_RESOURCE_NOT_FOUND = -32002

# How much of a loaded session's transcript to replay to the editor.
LOAD_REPLAY_LIMIT = 200


class AcpRpcError(Exception):
    """A request failure that maps onto a JSON-RPC error response."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class AcpCancelled(BaseException):
    """Cancellation of the running prompt turn.

    Deliberately not an Exception: provider stream loops wrap their work in
    ``except Exception`` and a cancel must not be swallowed there (same rule
    as rpc.PromptCancelled).
    """


class AcpAgent:
    """Transport-agnostic ACP agent.

    ``runner`` executes one prompt turn: ``runner(text, on_delta, on_tool)``
    returns ``(final_text, info)`` where info carries provider/model/tokens.
    ``on_delta(chunk)`` streams assistant text; ``on_tool(name, args, result,
    ms, ok)`` reports one executed tool call.
    """

    def __init__(
        self,
        runner: Callable[..., tuple[str, Dict[str, Any]]],
        *,
        sessions: Any = None,
        name: str = "jebat",
        title: str = "JEBAT",
        version: str = "",
        cwd: Optional[Path] = None,
        context_window: int = 16384,
        emit: Optional[Callable[[Dict[str, Any]], None]] = None,
        request: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
    ) -> None:
        self.runner = runner
        self.sessions_store = sessions
        self.name = name
        self.title = title
        self.version = version
        self.cwd = Path(cwd or Path.cwd())
        self.context_window = context_window
        self._out = emit or self._stdout
        self._request_fn = request or self._stdin_request
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._cancel = threading.Event()
        self._next_request_id = 0
        self._pending: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._initialized = False

    # ── transport ──────────────────────────────────────────────────────────

    @staticmethod
    def _stdout(payload: Dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def _send(self, payload: Dict[str, Any]) -> None:
        with self._lock:
            self._out(payload)

    def notify(self, method: str, params: Dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _stdin_request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Blocking client request on stdio, answered by the stdin reader."""
        self._next_request_id += 1
        rid = f"acp-{self._next_request_id}"
        waiter: Dict[str, Any] = {"event": threading.Event(), "result": None, "error": None}
        self._pending[rid] = waiter
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        waiter["event"].wait()
        self._pending.pop(rid, None)
        if waiter["error"] is not None:
            raise AcpRpcError(INTERNAL_ERROR, str(waiter["error"]))
        return waiter["result"] or {}

    def request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        return self._request_fn(method, params)

    # ── incoming messages ──────────────────────────────────────────────────

    def handle(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Process one incoming JSON-RPC message.

        Returns a response dict when ``msg`` is a request, else None
        (notifications and client replies are handled in place).
        """
        if not isinstance(msg, dict):
            return _error(None, INVALID_REQUEST, "request must be an object")
        msg_id = msg.get("id")
        method = msg.get("method")
        # A reply to a client request we sent (permission, fs, terminal).
        if method is None and msg_id is not None:
            waiter = self._pending.get(str(msg_id))
            if waiter is not None:
                waiter["result"] = msg.get("result")
                waiter["error"] = (msg.get("error") or {}).get("message") if msg.get("error") else None
                waiter["event"].set()
            return None
        params = msg.get("params") or {}
        if msg_id is None:
            # Notification: only session/cancel has meaning while a turn runs.
            if method == "session/cancel":
                self._cancel.set()
            return None
        try:
            result = self._dispatch(method, params)
        except AcpRpcError as exc:
            return _error(msg_id, exc.code, str(exc))
        except ValueError as exc:
            return _error(msg_id, INVALID_PARAMS, str(exc))
        except Exception as exc:  # noqa: BLE001 - protocol boundary: always answer
            return _error(msg_id, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _dispatch(self, method: Any, params: Dict[str, Any]) -> Any:
        handlers = {
            "initialize": self.initialize,
            "authenticate": self.authenticate,
            "session/new": self.new_session,
            "session/load": self.load_session,
            "session/prompt": self.prompt,
        }
        fn = handlers.get(method) if isinstance(method, str) else None
        if fn is None:
            raise AcpRpcError(METHOD_NOT_FOUND, f"unknown method: {method}")
        return fn(params)

    # ── agent methods ──────────────────────────────────────────────────────

    def initialize(self, params: Dict[str, Any]) -> Dict[str, Any]:
        self._initialized = True
        wanted = params.get("protocolVersion")
        # Version negotiation (ACP spec): echo the client's version when we
        # support it, otherwise answer with the latest version we support.
        # We implement v1; a client asking for a future major gets 1 back.
        version = (wanted if isinstance(wanted, int) and 1 <= wanted <= PROTOCOL_VERSION
                   else PROTOCOL_VERSION)
        info: Dict[str, Any] = {"name": self.name}
        if self.title:
            info["title"] = self.title
        if self.version:
            info["version"] = self.version
        return {
            "protocolVersion": version,
            "agentCapabilities": {
                "loadSession": True,
                "promptCapabilities": {"image": False, "audio": False, "embeddedContext": True},
                "mcpCapabilities": {"http": False, "sse": False},
            },
            "agentInfo": info,
            "authMethods": [],
        }

    def authenticate(self, params: Dict[str, Any]) -> Dict[str, Any]:
        return {}

    def new_session(self, params: Dict[str, Any]) -> Dict[str, Any]:
        cwd = params.get("cwd") or str(self.cwd)
        sid = ""
        if self.sessions_store is not None:
            row = self.sessions_store.create(title="", surface="acp", cwd=str(cwd))
            sid = str(row.get("id") or "")
        if not sid:
            sid = f"acp-{uuid.uuid4().hex[:12]}"
        self._sessions[sid] = {"cwd": str(cwd), "history": []}
        return {"sessionId": sid}

    def load_session(self, params: Dict[str, Any]) -> Dict[str, Any]:
        sid = str(params.get("sessionId") or "")
        if not sid:
            raise AcpRpcError(INVALID_PARAMS, "sessionId is required")
        history: list[Dict[str, Any]] = []
        if self.sessions_store is not None:
            row = self.sessions_store.get(sid)
            if not row:
                raise AcpRpcError(ACP_RESOURCE_NOT_FOUND, f"unknown session: {sid}")
            for m in self.sessions_store.history(sid, limit=LOAD_REPLAY_LIMIT):
                role = m.get("role")
                text = m.get("content") or ""
                if role not in ("user", "assistant") or not text:
                    continue
                history.append({"role": role, "content": text})
                update = "user_message_chunk" if role == "user" else "agent_message_chunk"
                self.notify("session/update", {
                    "sessionId": sid,
                    "update": {"sessionUpdate": update,
                               "content": {"type": "text", "text": text}},
                })
        cwd = str(params.get("cwd") or self.cwd)
        self._sessions[sid] = {"cwd": cwd, "history": history}
        return {}

    def prompt(self, params: Dict[str, Any]) -> Dict[str, Any]:
        sid = str(params.get("sessionId") or "")
        if sid not in self._sessions and self.sessions_store is not None and self.sessions_store.get(sid):
            # A prompt can follow session/load on a fresh process.
            self.load_session({"sessionId": sid})
        blocks = params.get("prompt") or []
        text = content_text(blocks)
        if not text.strip():
            raise AcpRpcError(INVALID_PARAMS, "prompt contains no text content")
        sess = self._sessions.setdefault(sid, {"cwd": str(self.cwd), "history": []})
        self._cancel.clear()
        tool_seq = 0
        tool_ids: Dict[int, str] = {}

        def on_delta(chunk: str) -> None:
            if self._cancel.is_set():
                raise AcpCancelled()
            self._streamed_any = True
            self.notify("session/update", {
                "sessionId": sid,
                "update": {"sessionUpdate": "agent_message_chunk",
                           "content": {"type": "text", "text": chunk}},
            })

        def on_tool(name: str, args: Dict[str, Any], result: str, ms: int, ok: bool) -> None:
            nonlocal tool_seq
            tool_seq += 1
            tcid = f"tool-{tool_seq}"
            tool_ids[tool_seq] = tcid
            self.notify("session/update", {
                "sessionId": sid,
                "update": {
                    "sessionUpdate": "tool_call",
                    "toolCallId": tcid,
                    "title": f"{name} {json.dumps(args, ensure_ascii=False)[:120]}".strip(),
                    "kind": "execute",
                    "status": "in_progress",
                },
            })
            self.notify("session/update", {
                "sessionId": sid,
                "update": {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": tcid,
                    "status": "completed" if ok else "failed",
                    "content": [{"type": "content",
                                 "content": {"type": "text", "text": (result or "")[:2000]}}],
                },
            })

        stop_reason = "end_turn"
        try:
            final, info = self.runner(text, on_delta, on_tool,
                                      history=list(sess.get("history") or []))
        except AcpCancelled:
            final, info = "", {}
            stop_reason = "cancelled"
        except Exception as exc:  # noqa: BLE001 - a failed turn is a stop reason, not a crash
            final, info = "", {}
            stop_reason = "refusal"
            self.notify("session/update", {
                "sessionId": sid,
                "update": {"sessionUpdate": "agent_message_chunk",
                           "content": {"type": "text", "text": f"[turn failed: {exc}]"}},
            })

        if final and stop_reason != "cancelled":
            # The runner streams deltas for most providers; when it did not
            # stream at all, deliver the whole answer as one chunk so the
            # editor never ends a turn with an empty transcript.
            if not getattr(self, "_streamed_any", False):
                self.notify("session/update", {
                    "sessionId": sid,
                    "update": {"sessionUpdate": "agent_message_chunk",
                               "content": {"type": "text", "text": final}},
                })
        self._streamed_any = False

        tokens = int((info or {}).get("tokens") or 0)
        if tokens:
            self.notify("session/update", {
                "sessionId": sid,
                "update": {"sessionUpdate": "usage_update",
                           "used": tokens, "size": self.context_window},
            })
        sess.setdefault("history", []).extend([
            {"role": "user", "content": text},
            {"role": "assistant", "content": final or ""},
        ])
        return {"stopReason": stop_reason}

    # ── stdio loop ────────────────────────────────────────────────────────

    def serve(self, stdin=None) -> int:
        """Run the ACP stdio loop: requests on the main thread, one at a time.

        stdin is read on its own thread so ``session/cancel`` and client
        replies (permission verdicts) arrive while a prompt is in flight.
        """
        import queue

        stream = stdin or sys.stdin
        requests: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()

        def reader() -> None:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    self._send(_error(None, PARSE_ERROR, "parse error"))
                    continue
                # Replies and notifications never touch session state, so the
                # reader handles them directly; requests run on the main thread.
                if not isinstance(msg, dict):
                    self._send(_error(None, INVALID_REQUEST, "request must be an object"))
                elif msg.get("method") is None or msg.get("id") is None:
                    self.handle(msg)
                else:
                    requests.put(msg)
            requests.put(None)

        threading.Thread(target=reader, name="acp-reader", daemon=True).start()
        while True:
            msg = requests.get()
            if msg is None:
                return 0
            resp = self.handle(msg)
            if resp is not None:
                self._send(resp)


def _error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def content_text(blocks: list[Dict[str, Any]]) -> str:
    """Flatten ACP ContentBlocks into prompt text (text + embedded context)."""
    parts: list[str] = []
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            parts.append(block.get("text") or "")
        elif kind == "resource":
            res = block.get("resource") or {}
            text = res.get("text")
            if text:
                uri = res.get("uri") or ""
                parts.append(f"\n<file uri={json.dumps(uri)}>\n{text}\n</file>\n")
        elif kind == "resource_link":
            parts.append(f"\n[resource: {block.get('uri') or block.get('name') or ''}]\n")
    return "".join(parts)
