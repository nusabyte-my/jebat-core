"""Warkah daemon — the sovereign agent workstation surface (v0).

The letter: send work, receive proof. A thin, two-process split over the
Pencak engine:

- Warkah owns the HTTP plane ONLY: typed JSON control + one SSE fold.
  Every agent process and protocol stays inside the harness Engine, the
  way OpenMausBot does it (harness server owns agents; client sends
  commands and folds ONE event stream).
- Initiator stamps on every run and tool call (person/routine/channel),
  the CopilotKit lesson: unattended drift must be visible in the ledger.
- Bearer-token auth, 127.0.0.1-only bind. Remote access goes through the
  .65 tunnel exactly like :8000 — never a new public surface (ARTEX rule).

Stdlib only: the daemon must run lean on .206 (7 GiB RAM headroom next to
the PM2 + Docker fleet). It imports the harness package but adds no other
dependency.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..harness.config import WORKSPACE, ensure_workspace
from ..harness.engine import Engine
from ..harness.ledger import Ledger

DEFAULT_PORT = 8791
VERSION = "0.1.0"


def _load_persona(name: str) -> str:
    """Channel voice data files, never code: a missing file means no
    voice layer, missions still run."""
    try:
        p = Path(__file__).resolve().parent.parent / "harness" / "personas" / name
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


PERSONA_TEXT = _load_persona("hangtuah.md")
CAPABILITIES_TEXT = _load_persona("capabilities.md")
FLEET_TEXT = _load_persona("fleet.md")

_PLACEHOLDER_BRIEFS = ("a specific action", "the fix", "the assignment",
                        "specific action", "do the thing", "")


def _enrich_brief(brief: str, task: str) -> str:
    """The model sometimes copies the prompt's example brief verbatim.
    A placeholder brief is replaced with the user's actual request —
    the officer should never receive 'the fix' as their marching orders."""
    b = (brief or "").strip()
    if b.lower() in _PLACEHOLDER_BRIEFS:
        return (task or "").strip()[:400]
    return b[:400]


def append_turn_row(root: str | Path, row: dict) -> None:
    """S5: queryable per-turn ops rows. Chat tail only, never content.
    File capped at 5000 rows (rewritten, never appended to forever)."""
    try:
        p = Path(root) / "state" / "chat_turns.ndjson"
        p.parent.mkdir(parents=True, exist_ok=True)
        row = dict(row, ts=time.strftime("%Y-%m-%dT%H:%M:%S"))
        if p.is_file():
            with open(p, encoding="utf-8") as f:
                if sum(1 for _ in f) >= 5000:
                    lines = p.read_text(encoding="utf-8").splitlines()[-3000:]
                    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


class WarkahState:
    """Owns the Engine, run registry, and per-run threads."""

    def __init__(self, root: str | None = None, token: str | None = None,
                 auto_confirm: bool = False) -> None:
        self.root = ensure_workspace(root or WORKSPACE)
        self.token = token or os.environ.get("WARKAH_TOKEN", "")
        self.engine = Engine(root=self.root, auto_confirm=auto_confirm)
        from ..harness.compute import ComputePlane
        from ..harness.tg_channel import TelegramChannel
        from ..harness.wa_channel import WhatsAppChannel
        self.compute = ComputePlane(self.root)
        self.wa = WhatsAppChannel()
        self.tg = TelegramChannel()
        self.runs: dict[str, dict[str, Any]] = {}
        self.runs_lock = threading.Lock()

        # Idempotency across restarts: Telegram updates already handled.
        self._seen_updates: set[str] = set()
        try:
            p = Path(self.root) / "state" / "tg_seen.txt"
            if p.is_file():
                self._seen_updates = set(
                    p.read_text(encoding="utf-8").splitlines()[-2000:])
        except OSError:
            pass

        # S3 lanes: one active mission per conversation lane (tg:<chat>,
        # WA sender, or initiator), with a small global cap as backpressure.
        self.active: dict[str, str] = {}
        self.history: list[dict[str, Any]] = []
        self.history_lock = threading.Lock()

    # ── runs ─────────────────────────────────────────────────────────
    def start_run(self, task: str, initiator: str, iterations: int,
                  confirmed: bool, reply_to: str = "",
                  mission_class: str = "structured",
                  token_budget: int = 0) -> dict[str, Any]:
        task = (task or "").strip() or self.engine.mission()
        initiator = initiator if initiator in ("person", "routine", "channel") else "person"
        key = f"w{secrets.token_hex(4)}"
        run: dict[str, Any] = {
            "run_id": key,
            "task": task[:200],
            "initiator": initiator,
            "mission_class": mission_class,
            "token_budget": token_budget,
            "iterations_requested": max(1, int(iterations or 1)),
            "status": "running",
            "started": time.time(),
            "verdict": None,
            "report": None,
            "error": None,
        }
        lane = reply_to or initiator
        with self.runs_lock:
            cur = self.active.get(lane)
            if cur and self.runs.get(cur, {}).get("status") == "running":
                raise RuntimeError("a run is already active for this chat — one at a time")
            running = sum(1 for r in self.runs.values() if r.get("status") == "running")
            if running >= 3:  # global backpressure; lanes stay independent
                raise RuntimeError("all lanes busy — try again shortly")
            self.runs[key] = run
            self.active[lane] = key
        self._emit("run.started", run_id=key, initiator=initiator, task=run["task"])

        eng = self.engine
        eng.auto_confirm = confirmed

        def _reply(message: str) -> None:
            """Fold the outcome back to the channel that asked.
            tg:<chat> replies route through the Telegram Bot API;
            anything else is a WhatsApp recipient (gateway, queued)."""
            if not reply_to:
                return
            if reply_to.startswith("tg:"):
                self.tg.send(reply_to[3:], message)
            else:
                self.wa.send(reply_to, message)

        def _run() -> None:
            try:
                out = eng.run(task=task, max_iterations=run["iterations_requested"],
                              initiator=initiator, mission_class=mission_class,
                              token_budget=token_budget)
                run.update(
                    status="done",
                    verdict=out["verdict"],
                    iterations=out["iterations"],
                    gates=out["gates"],
                    report=out["report"],
                )
                self._emit("run.finished", run_id=key, verdict=out["verdict"])
                if mission_class == "freeform":
                    # Chat voice: the persona IS the reply. No mission overalls.
                    _reply(out.get("report_text") or f"Warkah: mission {key} VERDICT {out['verdict']}")
                else:
                    _reply(f"Warkah: mission {key} VERDICT {out['verdict']} "
                           f"({out['iterations']} iter). "
                           + (out.get("report_text") or "")[:300])
            except Exception as exc:  # degrade, never crash the daemon
                run.update(status="error", error=str(exc)[:300])
                self._emit("run.finished", run_id=key, verdict="ERROR", error=str(exc)[:300])
                _reply(f"Warkah: mission {key} failed: {str(exc)[:200]}")
            finally:
                run["finished"] = time.time()
                with self.runs_lock:
                    if self.active.get(lane) == key:
                        del self.active[lane]

        threading.Thread(target=_run, daemon=True, name=f"warkah-run-{key}").start()
        return dict(run)

    def list_runs(self) -> dict[str, Any]:
        with self.runs_lock:
            runs = sorted(self.runs.values(), key=lambda r: r["started"], reverse=True)
        return {"runs": [dict(r) for r in runs[:50]]}

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.runs_lock:
            run = self.runs.get(run_id)
        return dict(run) if run else None

    # ── snapshot ─────────────────────────────────────────────────────
    def snapshot(self) -> dict[str, Any]:
        ok, idx = self.engine.ledger.verify()
        with self.history_lock:
            history = list(self.history[-200:])
        return {
            "service": "warkah",
            "version": VERSION,
            "workspace": str(self.root),
            "mission": self.engine.mission(),
            "ledger": {
                "entries": len(self.engine.ledger.tail(9999)),
                "chain": "OK" if ok else f"BROKEN at {idx}",
            },
            "memory": {"l1_bytes": len(self.engine.memory.read_l1())},
            "history": history,
            **self.list_runs(),
        }

    def _emit(self, event_type: str, **data: Any) -> None:
        item = {"type": event_type, "ts": time.time(), **data}
        self.engine.bus.emit(event_type, **data)
        with self.history_lock:
            self.history.append(item)


class WarkahHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: WarkahState  # type: ignore[assignment]

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[warkah] {self.address_string()} - {fmt % args}", flush=True)

    def _authorized(self) -> bool:
        if not self.state.token:
            return True
        header = self.headers.get("Authorization", "")
        supplied = header[7:] if header.lower().startswith("bearer ") else ""
        return hmac.compare_digest(supplied, self.state.token)

    def _classify(self, text: str) -> tuple[str, int]:
        """Mission shape -> (mission_class, token_budget).
        Freeform chat (greetings, questions, short text without a
        directive verb) runs with empty gates and an advisory verdict —
        a 'hey hey' is not a mission failure. Directive text
        (verify/write/analyze/report/decide...) runs structured with
        the workspace gates. Freeform gets a small token ceiling; the
        budget ledger discipline applies to every channel mission.
        """
        t = (text or "").strip()
        words = t.split()
        if len(words) <= 8 and not any(
                v in t.lower() for v in ("verify", "write", "analyze", "report",
                                          "decide", "check", "summar", "find",
                                          "monitor", "create", "review")):
            return "freeform", 6000
        return "structured", 0
    def _json(self, status: HTTPStatus, payload: Any) -> None:
        body = json.dumps(payload, indent=2).encode() + b"\n"
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        try:
            value = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/api/health", "/health"):
            self._json(HTTPStatus.OK, {"ok": True, "service": "warkah", "version": VERSION})
            return
        if not self._authorized():
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return
        if path in ("/api/snapshot", "/"):
            self._json(HTTPStatus.OK, self.state.snapshot())
            return
        if path == "/api/runs":
            self._json(HTTPStatus.OK, self.state.list_runs())
            return
        if path == "/api/turns":
            n = 50
            qs = urlparse(self.path).query
            if qs:
                try:
                    n = min(max(int(qs.split("=")[-1]), 1), 500)
                except ValueError:
                    pass
            rows: list = []
            try:
                p = Path(self.state.root) / "state" / "chat_turns.ndjson"
                if p.is_file():
                    lines = p.read_text(encoding="utf-8").splitlines()
                    for ln in lines[-n:]:
                        try:
                            rows.append(json.loads(ln))
                        except ValueError:
                            continue
            except OSError:
                pass
            self._json(HTTPStatus.OK, {"turns": rows})
            return
        if path == "/api/run":
            run_id = urlparse(self.path).query.split("=", 1)[-1].strip()
            run = self.state.get_run(run_id)
            if run is None:
                self._json(HTTPStatus.NOT_FOUND, {"error": "unknown run"})
            else:
                self._json(HTTPStatus.OK, run)
            return
        if path == "/api/trace":
            run_id = urlparse(self.path).query.split("=", 1)[-1].strip()
            if not run_id:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "id required"})
                return
            ledger = Ledger(self.state.root)
            self._json(HTTPStatus.OK, {"rows": ledger.trace(run_id)})
            return
        if path == "/api/box":
            from ..harness import bot_box
            self._json(HTTPStatus.OK, bot_box.status().as_dict())
            return
        if path == "/api/box/check":
            from ..harness import bot_box
            self._json(HTTPStatus.OK, bot_box.self_check(self.state.root))
            return
        if path == "/api/compute":
            self._json(HTTPStatus.OK, self.state.compute.status())
            return
        if path == "/api/wa":
            self._json(HTTPStatus.OK, self.state.wa.status())
            return
        if path == "/api/tg":
            self._json(HTTPStatus.OK, self.state.tg.status())
            return
        # /api/wa/flush is POST-only: it mutates the outbox (see do_POST).
        if path == "/api/events":
            self._stream_events()
            return
        self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def _stream_events(self) -> None:
        """Long-poll the engine bus history — the SSE fold comes from the
        harness server's event stream; warkah v0 exposes the rolling window."""
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            last = 0
            while not self.wfile.closed:
                with self.state.history_lock:
                    items = self.state.history[last:]
                    last = len(self.state.history)
                for item in items:
                    self.wfile.write(b"data: " + json.dumps(item, separators=(",", ":")).encode() + b"\n\n")
                if items:
                    self.wfile.flush()
                time.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return
        path = urlparse(self.path).path
        if path == "/api/run":
            body = self._body()
            try:
                run = self.state.start_run(
                    task=str(body.get("task", "")),
                    initiator=str(body.get("initiator", "person")),
                    iterations=int(body.get("iterations", 3) or 3),
                    confirmed=bool(body.get("confirmed", False)),
                    mission_class=str(body.get("mission_class", "structured")),
                    token_budget=int(body.get("token_budget", 0) or 0),
                )
            except RuntimeError as exc:
                self._json(HTTPStatus.CONFLICT, {"error": str(exc)})
                return
            self._json(HTTPStatus.ACCEPTED, run)
            return
        if path == "/api/box/run":
            body = self._body()
            from ..harness import bot_box
            st = bot_box.status()
            if not st.ok:
                self._json(HTTPStatus.SERVICE_UNAVAILABLE, {
                    "error": "bot-box off on this host",
                    "status": st.as_dict(),
                })
                return
            command = str(body.get("command", "")).strip()
            if not command:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "command required"})
                return
            name = str(body.get("name") or f"box{secrets.token_hex(3)}")
            timeout = min(int(body.get("timeout", 60) or 60), 600)
            box = bot_box.Box(self.state.root, name)
            result = box.shell(command, timeout=timeout)
            # Evidence: every boxed action lands in the hash-chained ledger
            # under the actor that asked for it.
            ev = self.state.engine.ledger.record(
                "Warkah", "box.run", {"command": command[:400], "box": name},
                {"rc": result["rc"], "ok": result["ok"]},
                metadata={"box": name, "initiator": str(body.get("initiator", "person"))},
            )
            result["evidence_id"] = ev["id"]
            self.state._emit("box.run", box=name, rc=result["rc"], ok=result["ok"])
            self._json(HTTPStatus.OK, result)
            return
        if path == "/api/compute":
            body = self._body()
            verb = str(body.get("op", ""))
            cp = self.state.compute
            lease = str(body.get("lease", ""))
            if verb == "create":
                res = cp.sandbox_create(
                    name=str(body.get("name") or "") or None,
                    backend=str(body.get("backend", "local")),
                    host=str(body.get("host", "")),
                    user=str(body.get("user", "root")),
                )
            elif verb == "run":
                res = cp.command_run(lease, str(body.get("command", "")),
                                     timeout=min(int(body.get("timeout", 60) or 60), 600))
            elif verb == "write":
                res = cp.file_edit(lease, str(body.get("path", "")),
                                   str(body.get("content", "")))
            elif verb == "read":
                res = cp.file_read(lease, str(body.get("path", "")))
            elif verb == "preview":
                res = cp.preview_create(lease, str(body.get("html", "")))
            elif verb == "destroy":
                res = cp.destroy(lease)
            else:
                self._json(HTTPStatus.BAD_REQUEST, {
                    "error": "op required: create|run|write|read|preview|destroy"})
                return
            if "error" in res and res["error"].startswith("unknown lease"):
                self._json(HTTPStatus.NOT_FOUND, res)
                return
            self.state.engine.ledger.record(
                "Warkah", f"compute.{verb}", {"lease": lease},
                {"ok": res.get("ok", False)},
                metadata={"initiator": str(body.get("initiator", "person"))},
            )
            self.state._emit("compute", op=verb, lease=lease, ok=res.get("ok", False))
            self._json(HTTPStatus.OK, res)
            return
        if path == "/api/wa/flush":
            self._json(HTTPStatus.OK, self.state.wa.flush())
            return
        if path == "/api/wa/webhook":
            body = self._body()
            sender = str(body.get("from", ""))
            text = str(body.get("text", ""))
            gate = self.state.wa.gate_inbound(sender, text)
            self.state.engine.ledger.record(
                "Warkah", "wa.inbound",
                {"from": sender[:16], "len": len(text)},
                {"action": gate["action"]},
                metadata={"initiator": "channel"},
            )
            if gate["action"] != "run":
                # Refusals fold straight back to the sender.
                self.state.wa.send(sender, gate["reply"])
                self._json(HTTPStatus.OK, {"action": "refuse",
                                           "reply": gate["reply"]})
                return
            try:
                cls, budget = self._classify(gate["task"])
                run = self.state.start_run(
                    task=gate["task"], initiator="channel", iterations=1,
                    confirmed=False, reply_to=sender,
                    mission_class=cls, token_budget=budget,
                )
            except RuntimeError as exc:
                self.state.wa.send(sender, f"Warkah: {exc}")
                self._json(HTTPStatus.CONFLICT, {"error": str(exc)})
                return
            self.state.wa.send(sender, f"Warkah: mission {run['run_id']} started. "
                                       "Verdict follows.")
            self._json(HTTPStatus.ACCEPTED, {"action": "run", "run_id": run["run_id"]})
            return
        if path == "/api/tg/webhook":
            body = self._body()
            chat_id = str(body.get("chat_id", ""))
            text = str(body.get("text", ""))
            # Idempotency: a redelivered Telegram update (retry after a
            # slow decision round) must not run twice. Dedupe on update_id.
            uid = str(body.get("update_id", "")).strip()
            if uid:
                seen = self.state._seen_updates
                if uid in seen:
                    self._json(HTTPStatus.OK, {"action": "duplicate"})
                    return
                seen.add(uid)
                # Persist: daemon restarts (every deploy) must not re-run a
                # turn Telegram redelivers after a crash mid-LLM.
                try:
                    p = Path(self.state.root) / "state" / "tg_seen.txt"
                    with open(p, "a", encoding="utf-8") as f:
                        f.write(uid + "\n")
                    if len(seen) > 4000:
                        # keep newest 2000 (file tail, no blanket wipe)
                        lines = p.read_text(
                            encoding="utf-8").splitlines()
                        p.write_text("\n".join(lines[-2000:]) + "\n",
                                     encoding="utf-8")
                        seen = set(lines[-2000:])
                        self.state._seen_updates = seen
                except OSError:
                    pass
            # Approval decisions from Telegram (T13): "/approve <id>" or
            # "/deny <id>" answer a pending WebUI approval over the relay.
            stripped = text.strip()
            if stripped.lower().startswith(("/approve", "/deny")):
                parts = stripped.split()
                if len(parts) == 2:
                    try:
                        from ..services.webui import approvals as _approvals

                        rec = _approvals.decide(parts[1], stripped.lower().startswith("/approve"), "telegram")
                        self.state.tg.send(chat_id, f"approval {parts[1]}: {rec['decision']}")
                    except LookupError:
                        self.state.tg.send(chat_id, f"approval {parts[1]} not found")
                    except ValueError:
                        self.state.tg.send(chat_id, f"approval {parts[1]} already decided")
                else:
                    self.state.tg.send(chat_id, "usage: /approve <id> or /deny <id>")
                self._json(HTTPStatus.OK, {"action": "approval"})
                return
            gate = self.state.tg.gate_inbound(chat_id, text)
            self.state.engine.ledger.record(
                "Warkah", "tg.inbound",
                {"chat": chat_id[:12], "len": len(text)},
                {"action": gate["action"]},
                metadata={"initiator": "channel"},
            )
            if gate["action"] == "paired":
                # /start code matched: the chat is now the admin.
                self.state.tg.send(chat_id, gate["reply"])
                self._json(HTTPStatus.OK, {"action": "paired"})
                return
            if gate["action"] != "run":
                self.state.tg.send(chat_id, gate["reply"])
                self._json(HTTPStatus.OK, {"action": "refuse",
                                           "reply": gate["reply"]})
                return
            task = gate["task"]
            if task.startswith("[telegram "):
                # Non-text content the receiver cannot transcribe yet: answer
                # in voice, deterministically, no LLM spend. Never silent-drop.
                reply = ("I have no ears for voices nor eyes for pictures in this "
                         "incarnation — only words. Write, and I shall answer "
                         "as Hang Tuah answers: without hesitation.")
                self.state.tg.send(chat_id, reply)
                self.state.engine.ledger.record(
                    "Warkah", "tg.chat",
                    {"chat": chat_id[:12], "len": len(task)},
                    {"len": len(reply)},
                    metadata={"initiator": "channel"})
                append_turn_row(self.state.root, {"turn": "tg.chat",
                    "route": "nomedia",
                    "kind": str(body.get("kind", "text")),
                    "ms": 0, "tokens": 0, "chat": str(chat_id)[-4:]})
                self._json(HTTPStatus.OK, {"action": "chat-nomedia"})
                return
            kind = str(body.get("kind", "text"))
            if kind == "voice":
                # Spoken words are conversation, not assignments: the
                # persona answers by voice, whatever the length.
                cls, budget = "freeform", 6000
            else:
                cls_input = task
                if task.startswith(("[photo: ", "[sticker: ")):  # tuple prefix test
                    # Classify on the human's caption, not the machine
                    # description: a short question about a picture is chat.
                    tail = task.split("]\n", 1)
                    cap = tail[1].strip() if len(tail) > 1 else ""
                    cls_input = cap or "describe this"
                cls, budget = self._classify(cls_input)
            if PERSONA_TEXT:  # every chat meets the persona first; length decides nothing
                # Chat: session history + persona + one bounded tool round.
                # Tools never silence: any failure degrades to a direct
                # answer, and anything unhandled falls to the pipeline.
                import time as _time
                from ..harness import chat_sessions, chat_tools
                t0 = _time.time()
                route = "fast"
                try:
                    sess = chat_sessions.ChatSessions(self.state.root)
                    skey = f"tg:{chat_id}"
                    hist = sess.history(skey)
                    system = PERSONA_TEXT
                    if CAPABILITIES_TEXT:
                        system += "\n\n" + CAPABILITIES_TEXT
                    if FLEET_TEXT:
                        system += "\n\nFLEET (confer for counsel, dispatch for real tasking):\n" + FLEET_TEXT
                    try:
                        mem = self.state.engine.memory.read_l1() or ""
                    except Exception:
                        mem = ""
                    if mem:
                        system += "\n\nMEMORY (L1):\n" + mem
                    out = self.state.engine.llm.chat(
                        system + chat_tools.DECISION_SUFFIX, gate["task"],
                        temperature=0.7, max_tokens=600, timeout=120,
                        history=hist)
                    first = (out.get("text") or "").strip()
                    dec = chat_tools.parse_decision(first)
                    reply = ""
                    if dec is None:
                        reply = first
                    elif (isinstance(dec.get("escalate"), str)
                            and dec["escalate"].strip()):
                        route = "escalated"
                        _cls2, _budget2 = self._classify(dec["escalate"])
                        self.state.engine.memory.add_l3(
                            "channel escalated to mission: "
                            + dec["escalate"].strip()[:120])
                        run = self.state.start_run(
                            task=dec["escalate"].strip()[:500],
                            initiator="channel", iterations=1,
                            confirmed=False, reply_to=f"tg:{chat_id}",
                            mission_class="structured", token_budget=_budget2)
                        self.state.tg.send(
                            chat_id,
                            f"Warkah: mission {run['run_id']} started. "
                            "Verdict follows.")
                        print(json.dumps(
                            {"turn": "tg.chat", "route": "escalated",
                             "kind": kind, "ms": 0, "tokens": 0,
                             "chat": str(chat_id)[-4:]}), flush=True)
                        append_turn_row(self.state.root, {"turn": "tg.chat",
                            "route": "escalated", "kind": kind,
                            "ms": 0, "tokens": 0,
                            "chat": str(chat_id)[-4:]})
                        self._json(HTTPStatus.ACCEPTED,
                                   {"action": "run",
                                    "run_id": run["run_id"]})
                        return
                    elif ((dec.get("tool") in chat_tools.TOOLS
                            and isinstance(dec.get("arg"), str))
                           or (isinstance(dec.get("confer"), list)
                               and dec["confer"])
                           or isinstance(dec.get("dispatch"), dict)):
                        route = "fast-tool"
                        tool_text = ""
                        try:
                            if (isinstance(dec.get("confer"), list)
                                    and dec["confer"]):
                                # Counsel: fast opinions from named hats.
                                route = "conferred"
                                import sys as _sys
                                print("warkah-tg confer entered", flush=True)
                                print("warkah-tg confer entered",
                                      file=_sys.stderr, flush=True)
                                from ..harness import orchestrate as _orc
                                jobs = []
                                for item in dec["confer"][:3]:
                                    if not isinstance(item, dict):
                                        continue
                                    agent = str(item.get("agent",
                                                         "specialist")).strip()
                                    if (not agent
                                            or agent.lower() in (
                                                "codename",
                                                "codename or slug",
                                                "specialist", "...")):
                                        # placeholder leak — skip, never
                                        # counsel as a fake identity
                                        continue
                                    jobs.append({
                                        "agent": agent[:60],
                                        "domain": _orc.fleet_domain(agent),
                                        "task": str(item.get("task",
                                                             ""))[:500]})
                                if not jobs:
                                    raise RuntimeError(
                                        "no valid confer assignments")
                                names = ", ".join(j["agent"] for j in jobs)
                                self.state.tg.send(
                                    chat_id, f"Consulting {names}…")
                                subs = _orc.fanout(self.state.engine, jobs)
                                print(f"warkah-tg fanout done n={len(subs)}",
                                      flush=True)
                                tool_text = "\n\n".join(
                                    f"[{s['agent']}] {s['text']}"
                                    for s in subs)
                                # Chained action: "get X's take, THEN tell
                                # Y to fix" — confer alone drops the second
                                # half. One bounded act-check decides if a
                                # dispatch is also owed; a bad parse is a
                                # no-op (never blocks the counsel reply).
                                try:
                                    act = self.state.engine.llm.chat(
                                        system + "\n\nThe user's message may "
                                        "also request an ACTION (fix/build/"
                                        "repair/deploy) by a named officer. "
                                        "If it does, reply with ONLY a "
                                        "dispatch JSON using the officer's "
                                        "EXACT codename from your FLEET "
                                        "roster (e.g. Hang Lekir for web "
                                        'work), like {"dispatch": {"agent":'
                                        ' "Hang Lekir", "brief": "one '
                                        "specific action from the counsel "
                                        'above"}}.'
                                        " If no action is owed, reply with "
                                        "the single word: none.",
                                        gate["task"] + "\n\nCOUNSEL:\n"
                                        + tool_text[:1500],
                                        temperature=0.3, max_tokens=200,
                                        timeout=90)
                                    act_dec = chat_tools.parse_decision(
                                        act.get("text") or "")
                                    print(f"warkah-tg act-check raw: "
                                          f"{(act.get('text') or '')[:120]}",
                                          flush=True)
                                except Exception as act_exc:
                                    act_dec = None
                                    print(f"warkah-tg act-check error: "
                                          f"{type(act_exc).__name__}:"
                                          f"{str(act_exc)[:120]}", flush=True)
                                print(f"warkah-tg act-check -> "
                                      f"{'dispatch' if (isinstance(act_dec, dict) and isinstance(act_dec.get('dispatch'), dict)) else 'none' if act_dec is None else act_dec}",
                                      flush=True)
                                if (isinstance(act_dec, dict)
                                        and isinstance(
                                            act_dec.get("dispatch"), dict)):
                                    spec = act_dec["dispatch"]
                                    _since2 = time.time()
                                    res2 = _orc.dispatch_brief(
                                        str(spec.get("agent", "")),
                                        _enrich_brief(str(spec.get("brief", "")),
                                                      gate["task"]),
                                        origin=f"tg:{chat_id}")
                                    tool_text += (
                                        f"\n\n[action] Dispatched "
                                        f"{res2['codename']} "
                                        f"({res2['slug']}) to act — "
                                        f"{res2['file']}.")
                                    _orc.watch_outbox(
                                        lambda t: self.state.tg.send(
                                            chat_id, t),
                                        lambda f, n: self.state.engine.ledger.record(  # noqa: E731
                                            "Warkah", "agent.answer",
                                            {"slug": res2["slug"],
                                             "file": f},
                                            {"len": n},
                                            metadata={"initiator":
                                                      "channel"}),
                                        res2["slug"], res2["codename"],
                                        since=_since2)
                                    route = "conferred+dispatched"
                            elif isinstance(dec.get("dispatch"), dict):
                                # Command: a REAL brief on the fleet bus.
                                route = "dispatched"
                                from ..harness import orchestrate as _orc
                                spec = dec["dispatch"]
                                _since = time.time()
                                res = _orc.dispatch_brief(
                                    str(spec.get("agent", "")),
                                    _enrich_brief(str(spec.get("brief", "")),
                                                  gate["task"]),
                                    origin=f"tg:{chat_id}")
                                tool_text = (
                                    f"Dispatched to {res['codename']} "
                                    f"({res['slug']}). Task file: "
                                    f"{res['file']}. {res['note']}")
                                # Auto-handshake: watch the outbox and
                                # deliver the answer the moment it lands.
                                # Agent answers arrive as text (reports with
                                # filenames) — voice is for conversation.
                                _orc.watch_outbox(
                                    lambda text: self.state.tg.send(
                                        chat_id, text),
                                    lambda fname, ln: self.state.engine.ledger.record(  # noqa: E731
                                        "Warkah", "agent.answer",
                                        {"slug": res["slug"],
                                         "file": fname},
                                        {"len": ln},
                                        metadata={"initiator": "channel"}),
                                    res["slug"], res["codename"],
                                    since=_since)
                            else:
                                tool_text = chat_tools.run_tool(
                                    self.state.engine, dec["tool"],
                                    dec["arg"])
                        except Exception as tool_exc:
                            print(f"warkah-tg fast-tool error -> "
                                  f"{type(tool_exc).__name__}:"
                                  f"{str(tool_exc)[:160]}", flush=True)
                            tool_text = (
                                f"(fleet/tool failed: {tool_exc}; answer "
                                f"from your own knowledge.)")
                        out = self.state.engine.llm.chat(
                            system + "\n\nAnswer directly in character. "
                            "No more tool calls.",
                            gate["task"] + "\n\nTOOL RESULT:\n" + tool_text,
                            temperature=0.7, max_tokens=400, timeout=120,
                            history=hist)
                        reply = (out.get("text") or "").strip()
                    else:
                        reply = first
                    # The persona's word is final: missions run ONLY on
                    # explicit escalate. A duplicate/redelivered message
                    # gets another chat answer — never a second mission.
                    if reply:
                        answered = ""
                        if kind == "voice":
                            # Voice in, voice out: Hang Tuah speaks.
                            # Any TTS failure falls back to text below.
                            try:
                                ogg = self.state.tg.synth_voice(reply)
                                if self.state.tg.send_voice(
                                        chat_id, ogg).get("ok"):
                                    answered = "voice"
                            except Exception as tts_exc:
                                print(f"warkah-tg TTS fallback: "
                                      f"{type(tts_exc).__name__}:"
                                      f"{str(tts_exc)[:160]}", flush=True)
                                pass
                        if not answered:
                            self.state.tg.send(chat_id, reply)
                        sess.append(skey, "user", gate["task"])
                        sess.append(skey, "assistant", reply)
                        self.state.engine.ledger.record(
                            "Warkah", "tg.chat",
                            {"chat": chat_id[:12], "len": len(gate["task"])},
                            {"len": len(reply),
                             "voice": answered == "voice"},
                            metadata={"initiator": "channel"})
                        print(json.dumps(
                            {"turn": "tg.chat", "route": route, "kind": kind,
                             "ms": int((_time.time() - t0) * 1000),
                             "tokens": out.get("tokens", 0)}), flush=True)
                        append_turn_row(self.state.root, {"turn": "tg.chat",
                            "route": route, "kind": kind,
                            "ms": int((_time.time() - t0) * 1000),
                            "tokens": out.get("tokens", 0),
                            "chat": str(chat_id)[-4:]})
                        self._json(HTTPStatus.OK,
                                   {"action": "chat-voice"
                                    if answered else "chat"})
                        return
                except (BrokenPipeError, ConnectionResetError):
                    # The client vanished mid-turn (receiver timeout or
                    # probe disconnect): the work already completed or the
                    # reply is undeliverable. End the turn — NEVER fall
                    # through and re-run the same message as a mission.
                    return
                except Exception as exc:
                    # Only genuine processing failures reach here, and they
                    # are logged, not swallowed.
                    print(f"warkah-tg fast-path error -> "
                          f"{type(exc).__name__}:{str(exc)[:160]}",
                          flush=True)
                    pass  # fall through to the mission pipeline
            try:
                task_text = gate["task"]
                if cls == "freeform" and PERSONA_TEXT:
                    task_text = PERSONA_TEXT + "\n\nUser message:\n" + gate["task"]
                run = self.state.start_run(
                    task=task_text, initiator="channel", iterations=1,
                    confirmed=False, reply_to=f"tg:{chat_id}",
                    mission_class=cls, token_budget=budget,
                )
            except RuntimeError as exc:
                self.state.tg.send(chat_id, f"Warkah: {exc}")
                self._json(HTTPStatus.CONFLICT, {"error": str(exc)})
                return
            self.state.tg.send(chat_id, f"Warkah: mission {run['run_id']} started. "
                                        "Verdict follows.")
            append_turn_row(self.state.root, {"turn": "tg.chat",
                "route": "mission", "kind": kind, "ms": 0, "tokens": 0,
                "chat": str(chat_id)[-4:]})
            self._json(HTTPStatus.ACCEPTED, {"action": "run", "run_id": run["run_id"]})
            return
        if path == "/api/approval/decision":
            body = self._body()
            try:
                from ..services.webui import approvals as _approvals

                approved = str(body.get("decision") or "").lower() in ("approve", "approved", "yes")
                rec = _approvals.decide(str(body.get("id") or ""), approved,
                                        str(body.get("reason") or "telegram"))
            except LookupError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "unknown_approval"})
                return
            except ValueError:
                self._json(HTTPStatus.CONFLICT, {"error": "already_decided"})
                return
            self._json(HTTPStatus.OK, {"ok": True, "decision": rec["decision"], "id": rec["id"]})
            return
        if path == "/api/tg/pair":
            # Mints a pairing code for the `jebat warkah tg-pair` CLI verb.
            res = self.state.tg.mint_pair_code()
            self.state._emit("tg.pair", code=res.get("code"))
            self._json(HTTPStatus.OK, res)
            return
        self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})


def build_server(host: str, port: int, state: WarkahState) -> ThreadingHTTPServer:
    class BoundHandler(WarkahHandler):
        pass
    BoundHandler.state = state
    return ThreadingHTTPServer((host, port), BoundHandler)


def serve(host: str = "127.0.0.1", port: int = DEFAULT_PORT, root: str | None = None,
          token: str | None = None, auto_confirm: bool = False) -> None:
    state = WarkahState(root=root, token=token, auto_confirm=auto_confirm)
    httpd = build_server(host, port, state)
    from .tg_receiver import start_receiver_if_token
    rx = start_receiver_if_token(f"http://{host}:{port}", state.token,
                                 state_dir=str(state.root / "state"))

    def _fire_routine(entry: dict) -> None:
        """Routine trigger -> channel run with verdict fold-back."""
        reply_to = (f"tg:{entry['target']}" if entry.get("channel") == "tg"
                    else str(entry["target"]))
        state.start_run(task=str(entry["task"]), initiator="routine",
                        iterations=int(entry.get("iterations", 1) or 1),
                        confirmed=False, reply_to=reply_to,
                        mission_class=str(entry.get("mission_class", "structured")),
                        token_budget=int(entry.get("token_budget", 0) or 0))

    from ..harness.routines import start_runner_if_routines, load as load_routines
    rcx = start_runner_if_routines(state.root, _fire_routine)
    n_routines = len(load_routines(state.root))
    print(f"warkah v{VERSION}: http://{host}:{port}", flush=True)
    print(f"workspace: {state.root}", flush=True)
    print("initiators: person | routine | channel", flush=True)
    if rx:
        print("telegram: receiver polling (WARKAH_TG_TOKEN set)", flush=True)
    if n_routines:
        print(f"routines: {n_routines} scheduled", flush=True)
    if state.token:
        print("auth: bearer token required", flush=True)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def main() -> None:
    p = argparse.ArgumentParser(prog="warkah", description="Warkah — sovereign agent workstation daemon")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--root", default=str(WORKSPACE))
    p.add_argument("--token", default=os.environ.get("WARKAH_TOKEN", ""))
    p.add_argument("--confirmed", action="store_true", help="auto-confirm CONFIRM/DANGER MCP tools")
    a = p.parse_args()
    serve(host=a.host, port=a.port, root=a.root, token=a.token or None, auto_confirm=a.confirmed)


if __name__ == "__main__":
    main()
