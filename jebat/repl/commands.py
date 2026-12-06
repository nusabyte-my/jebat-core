"""The REPL's slash commands, in one table instead of an if/elif chain.

Each command is registered with ``@command`` from ``ui``. Adding a command means adding a
function here (or a module that imports this table) -- never editing the loop.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

from .ui import RICH_AVAILABLE, command, console, table
from .tool_handler import handle_tool_call, parse_kv

if TYPE_CHECKING:  # pragma: no cover
    from .repl_loop import ReplLoop


@command("quit", "Exit the REPL", aliases=("exit", "q"))
def cmd_quit(repl: "ReplLoop", arg: str) -> None:
    repl.running = False


@command("help", "Show this help")
def cmd_help(repl: "ReplLoop", arg: str) -> None:
    from .ui import COMMANDS

    seen: set[str] = set()
    repl.say("Commands:", style="bold")
    for entry in COMMANDS.values():
        if entry.name in seen:
            continue
        seen.add(entry.name)
        aliases = f" ({', '.join('/' + a for a in entry.aliases)})" if entry.aliases else ""
        repl.say(f"  /{entry.name}{aliases:<12} {entry.help}")


@command("clear", "Clear the screen")
def cmd_clear(repl: "ReplLoop", arg: str) -> None:
    if RICH_AVAILABLE and console() is not None:
        console().clear()
    else:
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()


@command("history", "Show recent session history")
def cmd_history(repl: "ReplLoop", arg: str) -> None:
    limit = int(arg) if arg.strip().isdigit() else 20
    for m in repl.session.load_history(limit=limit):
        content = m["content"]
        if len(content) > 80:
            content = content[:77] + "..."
        repl.say(f"  [{m['role']}] {content}")


@command("tool", "Invoke a registered tool: /tool <name> [key=val ...]")
def cmd_tool(repl: "ReplLoop", arg: str) -> None:
    parts = arg.strip().split(maxsplit=1)
    if not parts:
        repl.say("Usage: /tool <name> [key=val ...]", style="yellow")
        return
    repl.say(handle_tool_call(parts[0], parse_kv(parts[1] if len(parts) > 1 else "")))


@command("tools", "List registered tools")
def cmd_tools(repl: "ReplLoop", arg: str) -> None:
    from ..tools import TOOL_REGISTRY

    if not TOOL_REGISTRY:
        repl.say("  No tools registered.", style="yellow")
        return
    t = table("Available Tools", ["Tool", "Tier", "Description"])
    lines = []
    for name, tdef in sorted(TOOL_REGISTRY.items()):
        tier = getattr(tdef, "safety_tier", None) or "auto"
        desc = (getattr(tdef, "description", None) or "No description")[:60]
        if t is not None:
            t.add_row(name, tier, desc)
        else:
            lines.append(f"  {name} [{tier}] -- {desc}")
    if t is not None and console() is not None:
        console().print(t)
    else:
        for line in lines:
            repl.say(line)


@command("save", "Save the current session")
def cmd_save(repl: "ReplLoop", arg: str) -> None:
    if repl.ephemeral:
        repl.say("  Cannot save in ephemeral mode", style="yellow")
    else:
        repl.say(
            f"  Session {repl.session_id} saved ({repl.session.message_count()} messages)",
            style="green",
        )


@command("status", "Show session stats")
def cmd_status(repl: "ReplLoop", arg: str) -> None:
    provider, model = repl.provider, repl.model
    repl.say(f"  Session:   {repl.session_id}", style="bold")
    repl.say(f"  Messages:  {repl.session.message_count()}")
    repl.say(f"  Tokens:    {repl.session.total_tokens()}")
    repl.say(f"  Model:     {provider}/{model}")
    repl.say(f"  Safety:    {repl.safety_mode}")
    repl.say(f"  Ephemeral: {repl.ephemeral}")
    if repl.preset:
        repl.say(f"  Preset:    {repl.preset}")
    if repl.mode:
        repl.say(f"  Mode:      {repl.mode}")


@command("ephemeral", "Toggle ephemeral mode (nothing is saved)")
def cmd_ephemeral(repl: "ReplLoop", arg: str) -> None:
    repl.ephemeral = not repl.ephemeral
    repl.say(f"  Ephemeral mode: {'ON' if repl.ephemeral else 'OFF'}", style="yellow")


@command("sys", "Set the system prompt: /sys <text>")
def cmd_sys(repl: "ReplLoop", arg: str) -> None:
    if not arg:
        repl.say(f"  System prompt ({len(repl.system_prompt)} chars): {repl.system_prompt[:120]}")
        return
    repl.system_prompt = arg
    repl.say(f"  System prompt updated ({len(repl.system_prompt)} chars)", style="green")


@command("model", "Switch model: /model [provider/]model")
def cmd_model(repl: "ReplLoop", arg: str) -> None:
    if not arg:
        repl.say(f"  Model: {repl.provider}/{repl.model}")
        return
    if "/" in arg:
        prov, mod = arg.split("/", 1)
        repl.provider_override = prov.strip()
        repl.model_override = mod.strip()
    else:
        repl.model_override = arg.strip()
    repl.say(f"  Model switched to: {repl.provider}/{repl.model}", style="green")


@command("provider", "Switch provider only: /provider <name>")
def cmd_provider(repl: "ReplLoop", arg: str) -> None:
    if not arg:
        repl.say(f"  Provider: {repl.provider}")
        return
    repl.provider_override = arg.strip()
    repl.say(f"  Provider switched to: {repl.provider}/{repl.model}", style="green")


@command("preset", "Switch chat preset: /preset <name>")
def cmd_preset(repl: "ReplLoop", arg: str) -> None:
    repl.preset = arg.strip() or None
    repl.say(f"  Preset: {repl.preset or '(default)'}", style="green")


@command("mode", "Set reasoning mode: /mode <name>")
def cmd_mode(repl: "ReplLoop", arg: str) -> None:
    repl.mode = arg.strip() or None
    repl.say(f"  Mode: {repl.mode or '(default)'}", style="green")


@command("safety", "Set safety tier: /safety auto|confirm|dangerous")
def cmd_safety(repl: "ReplLoop", arg: str) -> None:
    tier = arg.strip().lower()
    if tier not in ("auto", "confirm", "dangerous"):
        repl.say(f"  Unknown tier: {tier or '(none)'}. Use: auto, confirm, dangerous", style="yellow")
        return
    repl.safety_mode = tier
    repl.say(f"  Safety mode: {tier}", style="yellow")
    if tier == "dangerous":
        repl.say("  WARNING: all tools execute without confirmation.", style="bold red")


@command("reset", "Clear this session's conversation history")
def cmd_reset(repl: "ReplLoop", arg: str) -> None:
    if repl.ephemeral:
        repl.say("  Nothing to reset in ephemeral mode.", style="yellow")
        return
    repl.session.clear()
    repl.say("  Conversation history cleared.", style="green")


@command("context", "Show context window usage")
def cmd_context(repl: "ReplLoop", arg: str) -> None:
    if repl.ephemeral:
        repl.say("  No context tracking in ephemeral mode.", style="yellow")
        return
    history = repl.session.load_history(limit=50)
    max_tokens = int(repl.config.get("model.max_tokens", 32000))
    used = repl.session.total_tokens()
    pct = (used / max_tokens * 100) if max_tokens else 0
    repl.say(f"  Context: {used}/{max_tokens} tokens ({pct:.1f}%)", style="bold")
    repl.say(f"  Messages in context: {len(history)}")
    if pct > 80:
        repl.say("  WARNING: context window nearly full. Consider /reset.", style="bold red")


@command("sessions", "List recent sessions")
def cmd_sessions(repl: "ReplLoop", arg: str) -> None:
    for row in repl.session.list_sessions(limit=10):
        title = (row.get("title") or "(untitled)")[:50]
        repl.say(f"  {row['id'][:8]}  {title}  ({row.get('msg_count', '?')} msgs)")


@command("resume", "Resume a session by id prefix: /resume <id>")
def cmd_resume(repl: "ReplLoop", arg: str) -> None:
    prefix = arg.strip()
    if not prefix:
        repl.say("Usage: /resume <session id prefix>", style="yellow")
        return
    matches = [r["id"] for r in repl.session.list_sessions(limit=100) if r["id"].startswith(prefix)]
    if len(matches) != 1:
        repl.say(f"  {len(matches)} sessions match {prefix!r}; be more specific.", style="yellow")
        return
    repl.resume(matches[0])


@command("shell", "Run a shell command: /shell <command>")
def cmd_shell(repl: "ReplLoop", arg: str) -> None:
    if not arg:
        repl.say("Usage: /shell <command>", style="yellow")
        return
    if repl.safety_mode != "dangerous":
        repl.say("  Refused: /shell needs /safety dangerous first.", style="yellow")
        return
    repl.say(os.popen(arg).read() or "(no output)")
