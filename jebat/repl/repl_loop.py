"""The JEBAT REPL -- one interactive loop, the agent's and the person's.

This is the merge of the two REPLs that used to exist (``jebat/repl`` and ``jebat/features/repl``):
it keeps the agentic loop (AgentLoop with real tool-calling, safety modes, presets) and the
extensible shell around it (slash commands in a registry, a pluggable message handler, a session
that survives restarts).

Structure, kept deliberately small:

- ``ReplLoop`` owns state and one loop. It does no printing of its own beyond ``say``.
- Commands live in ``commands.py``, registered on ``ui.COMMANDS``. The loop only splits
  ``/name rest`` and dispatches.
- The agent work is one method, ``_run_agent``, which can be replaced by ``set_handler`` for
  tests or embedding: a handler returns the reply text for a message.
- Tools go through ``tool_handler.handle_tool_call``, never called directly.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any, Callable

from ..config import load_config
from .commands import *  # noqa: F401,F403 -- importing the module registers its commands
from .agents_cmd import *  # noqa: F401,F403 -- registers /agents
from .repl_session import ReplSession
from .ui import COMMANDS, RICH_AVAILABLE, console, print_md, resolve
from .input_box import close_box, prompt_text
from .cards import detail as card_detail, header as card_header, status as card_status
from .palette import render, suggest
from .overlay import render as overlay_render
from .diffs import render_result as diff_lines
from .completion import JebatCompleter
from .picker import choose
from .settings import from_config as repl_settings
from .wordmark import splash

try:  # history-aware input when available
    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import FileHistory

    PROMPT_TOOLKIT_AVAILABLE = True
except ImportError:  # pragma: no cover
    PROMPT_TOOLKIT_AVAILABLE = False

HISTORY_FILE = Path.home() / ".jebat" / "repl_history"


HISTORY_MAX_LINES = 2_000


def _secure_history(path: Path, max_lines: int = HISTORY_MAX_LINES) -> None:
    """Keep the history file private and bounded, and redact anything secret-looking.

    Called before the prompt session opens it: 0600 permissions, the last
    [max_lines] lines only, and every line scrubbed with the redaction helper --
    the history is a plain file on disk, so a pasted key must not stay there.
    """
    from .redact import redact

    if not path.exists():
        path.touch(mode=0o600)
        return
    path.chmod(0o600)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    kept = [redact(line) for line in lines[-max_lines:]]
    if kept != lines:
        path.write_text("\n".join(kept) + "\n", encoding="utf-8")


SAFETY = ("auto", "confirm", "dangerous")


class ReplLoop:
    """The interactive REPL: reads a line, dispatches it, persists what happened."""

    def __init__(
        self,
        db_path: str | None = None,
        session_id: str | None = None,
        ephemeral: bool = False,
        system_prompt: str | None = None,
        readonly: bool = False,
    ) -> None:
        self.config = load_config()
        self.session = ReplSession(db_path)
        self.ephemeral = ephemeral
        self._readonly = readonly
        self.system_prompt = system_prompt or (
            "You are JEBAT, a pragmatic engineering assistant. "
            "Be direct, use tools when appropriate, and keep responses actionable."
        )
        self.running = True
        self.safety_mode = "auto"
        self.provider_override: str | None = None
        self.model_override: str | None = None
        self.preset: str | None = None
        self.mode: str | None = None
        self._on_message: Callable[[str], str] | None = None
        self._prompt: Any = None
        self.settings = repl_settings(self.config)

        self._start(session_id)

    def _start(self, session_id: str | None) -> None:
        """Resume [session_id], or -- on a bare start -- let the picker choose one, then load it."""
        if session_id:
            self.resume(session_id)
            return
        recent = self.session.list_sessions(limit=9)
        choice = choose(recent)
        if choice is None:
            self.running = False
            self.resume(self.session.create_or_load())
        elif choice:
            self.resume(choice)
        else:
            self.session.create_or_load()

    # ── state ─────────────────────────────────────────────────────────────────

    @property
    def session_id(self) -> str:
        return self.session.session_id

    @property
    def provider(self) -> str:
        return self.provider_override or str(self.config.get("model.provider", "openai"))

    @property
    def model(self) -> str:
        return self.model_override or str(self.config.get("model.model", "gpt-4o"))

    def resume(self, session_id: str) -> None:
        """Make [session_id] current, saying so when it is not found."""
        try:
            self.session.create_or_load(session_id)
        except Exception as e:  # a bad id must not end the REPL
            self.say(f"  Could not resume {session_id}: {e}", style="yellow")
            self.session.create_or_load()

    # ── output ────────────────────────────────────────────────────────────────

    def say(self, text: str, style: str = "") -> None:
        """Print one line, styled when Rich is available."""
        if RICH_AVAILABLE and console() is not None:
            console().print(text, style=style) if style else console().print(text)
        else:
            print(text)

    # ── input ─────────────────────────────────────────────────────────────────

    async def _read_line(self) -> str:
        if PROMPT_TOOLKIT_AVAILABLE and self._prompt is None:
            HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
            _secure_history(HISTORY_FILE)
            self._prompt = PromptSession(
                history=FileHistory(str(HISTORY_FILE)),
                completer=JebatCompleter(),
                # Ctrl+R searches history as you type, like the shell it borrows the key from.
                enable_history_search=True,
            )
        facts = (self.provider, self.model, self.safety_mode, self.session.message_count())
        prompt = prompt_text(*facts) if self.settings.box else "\n> "
        try:
            if self._prompt is not None:
                line = await self._prompt.prompt_async(prompt)
            else:
                line = input(prompt)
        finally:
            bottom = close_box(*facts) if self.settings.box else ""
            if bottom:
                print(bottom)
        return line.strip()

    # ── the loop ──────────────────────────────────────────────────────────────

    def set_handler(self, handler: Callable[[str], str]) -> None:
        """Replace the agent with [handler]: input text in, reply text out (tests, embedding)."""
        self._on_message = handler

    def run(self) -> None:
        """Start the interactive REPL, in or out of a running event loop."""
        try:
            asyncio.get_running_loop()
            running = True
        except RuntimeError:
            running = False
        if running:
            # Called from inside an async context (an MCP host, a test): cannot block here.
            raise RuntimeError("ReplLoop.run() is blocking; use `await run_async()` inside a loop")
        asyncio.run(self.run_async())

    async def run_async(self) -> None:
        original = signal.getsignal(signal.SIGINT)
        try:
            signal.signal(signal.SIGINT, self._on_sigint)
        except ValueError:  # not in the main thread: nothing to install
            original = None

        if self.settings.shimmer:
            splash(
                self.say,
                provider=self.provider,
                model=self.model,
                safety=self.safety_mode,
                session_id=self.session_id,
                ephemeral=self.ephemeral,
            )
        else:
            from .wordmark import WORDMARK_LINES

            for line in WORDMARK_LINES:
                self.say(line)
            self.say(f"  JEBAT · session {self.session_id} · {self.provider}/{self.model}", style="dim")

        if not self.ephemeral:
            recent = self.session.load_history(limit=5)
            for m in recent[-3:]:
                label = {"user": "You", "assistant": "JEBAT"}.get(m["role"], m["role"])
                preview = m["content"][:80] + ("..." if len(m["content"]) > 80 else "")
                self.say(f"  [{label}] {preview}", style="dim")

        while self.running:
            try:
                line = await self._read_line()
            except (EOFError, KeyboardInterrupt):
                self.say("\n  Bye.", style="dim")
                break
            if not line:
                continue
            try:
                await self.dispatch(line)
            except (EOFError, KeyboardInterrupt):
                self.say("\n  (Ctrl+C again to quit, or /quit)", style="dim")

        if original is not None:
            signal.signal(signal.SIGINT, original)

        # Auto-title from the first user message once there is a conversation.
        if not self.ephemeral and self.session.message_count() >= 2:
            first = self.session.load_history(limit=1)
            if first and first[0]["content"]:
                self.session.retitle(first[0]["content"][:60].strip())

        self.say(f"\n  Session {self.session_id} saved. Bye!\n", style="dim blue")

    async def dispatch(self, line: str) -> None:
        """Handle one typed line: a slash command, or a message to the agent."""
        if line == "?":
            self.say(overlay_render())
            return
        if line.startswith("/"):
            name, _, rest = line[1:].partition(" ")
            entry = resolve(name)
            if entry is None:
                self.say(render(suggest(name)), style="yellow")
                return
            entry.handler(self, rest.strip())
            return

        if not self.ephemeral and not self._readonly:
            self.session.add_message("user", line)

        reply = await self._respond(line)
        # The agent streams its answer as it runs; only a non-streaming handler prints here.
        if self._on_message is not None:
            print_md(reply) if RICH_AVAILABLE else self.say(reply)
        else:
            print()

        if not self.ephemeral and not self._readonly:
            self.session.add_message("assistant", reply)

    async def _respond(self, line: str) -> str:
        if self._on_message is not None:
            return self._on_message(line)
        return await self._run_agent(line)

    # ── the agent ─────────────────────────────────────────────────────────────

    async def _run_agent(self, user_input: str) -> str:
        """Run one AgentLoop turn, showing tool calls and ending with the reply text."""
        from ..core.agent_loop import AgentLoop, SafetyMode

        history = [] if self.ephemeral else self.session.load_history(limit=20)
        messages = [{"role": m["role"], "content": m["content"]} for m in history]

        safety = {"auto": SafetyMode.AUTO, "confirm": SafetyMode.CONFIRM, "dangerous": SafetyMode.DANGEROUS}.get(
            self.safety_mode, SafetyMode.AUTO
        )
        loop = AgentLoop(
            provider_override=self.provider_override,
            model_override=self.model_override,
            preset=self.preset,
            safety_mode=safety,
            max_iterations=10,
            interactive_confirm=self._confirm if self.safety_mode == "auto" else None,
        )

        self.say("  [thinking...]", style="dim")
        started = time.time()
        result = await loop.run(
            user_message=user_input,
            conversation_history=messages,
            mode=self.mode,
            stream_callback=self._stream_token,
        )
        elapsed = time.time() - started

        for step in result.tool_calls_made:
            mark = card_status(step.approved, step.error)
            style = "green" if mark == "OK" else ("yellow" if mark == "SKIP" else "red")
            from .redact import redact as _redact

            self.say(
                "  " + _redact(card_header(step.tool_name, step.params, step.duration_ms, step.approved, step.error)),
                style,
            )
            if step.error:
                self.say(_redact(card_detail(step.error)), style="red")
            for style, line in diff_lines(step.result):
                self.say("  " + _redact(line), style=style)

        stats = [f"provider: {result.provider_used}"] if result.provider_used else []
        if result.iterations_used > 1:
            stats.append(f"iterations: {result.iterations_used}")
        if result.tokens_used.get("total_tokens"):
            stats.append(f"tokens: {result.tokens_used['total_tokens']}")
        stats.append(f"time: {elapsed:.1f}s")
        if result.tool_calls_made:
            stats.append(f"tools: {len(result.tool_calls_made)} calls")
        self.say("  " + " | ".join(stats), style="dim")
        return result.final_response

    async def _stream_token(self, token: str) -> None:
        """Print one streamed token as it arrives: the answer builds itself in place."""
        sys.stdout.write(token)
        sys.stdout.flush()

    def _confirm(self, prompt_text: str) -> bool:
        try:
            return input(f"  {prompt_text} [Y/n] ").strip().lower() in ("", "y", "yes")
        except (EOFError, KeyboardInterrupt):
            return False

    def _on_sigint(self, sig: int, frame: Any) -> None:  # noqa: ARG002
        print()
        raise KeyboardInterrupt


__all__ = ["ReplLoop", "COMMANDS"]
