"""Interactive REPL console.

The command chain is split: each slash command is its own handler taking a
ReplState (see _DISPATCH), instead of one 900-line function with a 60-branch
elif chain.

A small set of helper names (cprint, C, the tool functions, the state paths)
is still late-bound from the jebat module by _bind(), because jebat.py
imports this module while it is still initializing and owns live state that
--profile rebinds after import. The helpers must be bound before a handler
runs; _dispatch_command checks that and fails loudly instead of raising a
bare NameError.
"""
from __future__ import annotations

import os
import re
import sys
import time
from collections import deque
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


# The names _bind() manages. Anything already overridden in this module's
# globals (a test's monkeypatch, a host's injection) is left alone.
_SHIM_NAMES: list[str] = [
    "AGENT_PROFILES",
    "Agent",
    "AgentMessage",
    "AutoOrchestrator",
    "BRAINSTORM_PROMPTS",
    "C",
    "CHECKPOINTS_DIR",
    "CHROME_IS_TTY",
    "MODES",
    "RateLimiter",
    "VERSION",
    "_JEBAT_HOME",
    "_add_api_key",
    "_auto_mimpi_check",
    "_banner_for",
    "_compact_messages",
    "_delegate_to_agent",
    "_editor_input",
    "_expand_file_refs",
    "_fork_session",
    "_format_model_row",
    "_fetch_live_models",
    "_get_models_for_provider",
    "_interactive_add_provider",
    "_interactive_command_picker",
    "_interactive_remove_provider",
    "_interactive_test_provider",
    "_list_auth",
    "_load_dream_state",
    "_load_session_by_id",
    "_load_session_history",
    "_maybe_auto_compact",
    "_multiline_input",
    "_print_answer",
    "_print_categorized_help",
    "_run_dream",
    "_run_shell_inline",
    "_save_session_history",
    "_session_files",
    "_show_matches",
    "_validate_input",
    "bottom_bar",
    "cprint",
    "_all_commands",
    "estimate_cost",
    "format_cost",
    "memory_list",
    "memory_store",
    "panel",
    "tool_dependency_audit",
    "tool_diff_preview",
    "tool_export_backup",
    "tool_framework_detect",
    "tool_framework_scaffold",
    "tool_port_scan",
    "tool_provider_health",
    "tool_security_scan",
]
# Names a caller overrode in this module's globals (e.g. patch.object).
_OVERRIDDEN: set[str] = set()


def _bind() -> None:
    """Refresh every shimmed name from the jebat module.

    Called at the start of each console run: jebat.py owns the live state
    (paths rebound by --profile, the per-session _CHECKPOINTER), so the
    console must never keep a stale copy. A name a caller patched since
    the last bind is left alone -- see _BOUND.
    """
    from jebat_cli_new import jebat as _j

    g = globals()
    for name in _SHIM_NAMES:
        live = getattr(_j, name, None)
        if name in _BOUND and g.get(name) is not _BOUND[name]:
            continue  # patched by a caller (e.g. patch.object) since last bind
        g[name] = live
        _BOUND[name] = live


# What _bind() last assigned per name, so a later bind can tell a shim
# apart from a deliberate override.
_BOUND: dict[str, object] = {}





from dataclasses import dataclass, field


@dataclass
class ReplState:
    """Everything a slash-command handler may read or change.

    Handlers used to be branches of one 900-line function closing over its
    locals. Passing this explicitly keeps the command chain testable and
    makes it obvious which commands mutate session state.
    """
    agent: Any
    registry: Any
    taskdb: Any
    skills: Any
    arg: str = ""
    cmd: str = ""
    prompt: str = ""
    queued_prompt: Any = None
    show_thinking: bool = False
    persist_session: bool = True
    checkpointer: Any = None
    status_state: Dict[str, Any] = field(default_factory=dict)
    startup: Any = None


def _cmd_exit(st: "ReplState") -> str | None:
    """/exit /quit /q"""
    if st.agent.messages and st.persist_session:
        active = st.registry.get_active()
        _save_session_history(st.agent.messages, st.taskdb, model=(active.model if active else ""))
    cprint(f"\n  {C.DIM}Goodbye. 👋{C.RESET}\n")
    return "exit"

    return None


def _cmd_palette(st: "ReplState") -> str | None:
    """/"""
    picked = _interactive_command_picker()
    if picked:
        picked_cmd, picked_arg = picked
        st.queued_prompt = picked_cmd + (f" {picked_arg}" if picked_arg else "")
    return None


def _cmd_load_jebat(st: "ReplState") -> str | None:
    """/load-jebat"""
    if not st.startup:
        from jebat_cli_new.load_jebat import load_jebat
        load_jebat(check_latest=True)
        return
    st.startup.mcp.start()
    st.startup.health.start()
    for name in ("jebat-harness", "jebat"):
        if st.skills.get_skill_info(name):
            st.arg = name
            _cmd_skill(st)
            break
    cprint(st.startup.report(os.get_terminal_size().columns))


def _cmd_update(st: "ReplState") -> None:
    from jebat_cli_new.theme import _fit_label

    if st.startup:
        health = st.startup.health
        if st.arg.strip() == "check":
            st.startup.mcp.start()
            health.start()
            cprint("  Rechecking tool catalogs · /mcp for results")
            return
        cprint(f"  JEBAT {VERSION} · {st.startup.update}")
        cprint(f"  {st.startup.mcp.summary()} · {health.local}")
        if health.issues:
            cprint("  Unavailable tools: " + ", ".join(_fit_label(name, 60) for name in health.issues))
        for name in health.failures:
            state = st.startup.mcp.status if name == st.startup.mcp.name else health.states.get(name)
            cprint(f"  {_fit_label(name, 60)} · {state}")
        if health.failures:
            cprint("  Check the failing server’s command, credentials and connection. A CLI update may not fix it.")
        cprint("  /update check retries discovery without running tools.")
    cprint("  Update JEBAT? Use your original installation method, then restart.")
    cprint("  npm install: npm install -g @nusabyte/jebat@latest")
    cprint("  Source install: update the trusted checkout and reinstall it in its virtual environment.")


def _cmd_changelog(st: "ReplState") -> None:
    from jebat_cli_new.load_jebat import changelog_topics, cli_section, release_notes

    notes = release_notes()
    cprint(f"  {C.BOLD}What's new · v{VERSION}{C.RESET}")
    if not notes:
        cprint("  https://jebat.online/changelog.html")
        return
    topics = changelog_topics()
    query = st.arg.strip().lower().replace(" ", "-")
    if query and query != "all" and query not in topics:
        cprint(f"  Usage: /changelog [all | {' | '.join(topics)}]")
        return
    selected = topics.get(query) if query else cli_section(notes)
    if live := st.status_state.get("live"):
        from jebat_cli_new.live_console import release_actions
        entries = notes[selected] if selected else [note for group in notes.values() for note in group]
        live.actions = release_actions(entries)
        if query != "all":
            from jebat_cli_new.live_console import Action
            live.actions.append(Action("All changes", "/changelog all"))
    for section, entries in notes.items():
        if selected and section != selected:
            continue
        cprint(f"  {C.CYAN}{section}{C.RESET}")
        for entry in entries:
            cprint(f"    · {entry}")
    if selected and len(notes) > 1:
        cprint(f"  {C.DIM}/changelog all · Type /changelog and a space to choose a section.{C.RESET}")


def _cmd_help(st: "ReplState") -> str | None:
    """/help"""
    _print_categorized_help()
    cprint()

    return None


def _cmd_clear(st: "ReplState") -> str | None:
    """/clear"""
    # Wiping the conversation is destructive (and unrecoverable unless a
    # checkpoint covers it), so ask first when there is something to lose.
    if st.agent.messages:
        try:
            answer = input(f"  {C.DIM}Clear {len(st.agent.messages)} messages? [y/N]:{C.RESET} ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if answer not in ("y", "yes"):
            cprint(f"  {C.DIM}Kept.{C.RESET}")
            return None
    os.system("cls" if os.name == "nt" else "clear")
    st.agent.messages.clear()
    cprint(f"  {C.GREEN}Screen cleared.{C.RESET}")

    return None


def _cmd_plan(st: "ReplState") -> str | None:
    """/plan"""
    st.agent.plan_first = not st.agent.plan_first
    state = "ON" if st.agent.plan_first else "OFF"
    cprint(f"  Plan mode: {C.CYAN}{state}{C.RESET}")
    if st.agent.plan_first:
        cprint(f"  {C.DIM}💡 Tip: Use {C.CYAN}/advisor score <plan> --criteria risky,feasible,optimal{C.RESET}{C.DIM} to test feasibility.{C.RESET}")

    return None


def _cmd_provider(st: "ReplState") -> str | None:
    """/provider"""
    if not st.arg:
        # One active provider, not a wall of 15: /model lists them all when
        # you need that, and this stays a short, actionable screen.
        from jebat_cli_new.command_palette import pick_from_list

        active = st.registry.get_active()
        if active:
            key_mask = f" {C.DIM}key:••••{active.api_key[-4:]}{C.RESET}" if active.api_key else ""
            cprint(f"\n  {C.BOLD}Active:{C.RESET} {C.GREEN}*{C.RESET} {C.CYAN}{active.id}{C.RESET}: "
                   f"{active.kind} / {active.model}{key_mask}")
        cprint(f"  {C.DIM}add · remove · test · <id> to switch · /model to pick one{C.RESET}\n")
        chosen = pick_from_list(
            [(p.id, f"{p.name}  {p.model}") for p in st.registry.list_all()],
            title="Switch provider")
        if chosen and st.registry.use(chosen):
            cprint(f"  {C.GREEN}Switched to:{C.RESET} {chosen}")
    elif st.arg.startswith("add"):
        kind = st.arg.split(maxsplit=1)[1].strip() if len(st.arg.split()) > 1 else ""
        _interactive_add_provider(st.registry, kind if kind else None)
    elif st.arg.startswith("remove") or st.arg.startswith("rm"):
        _interactive_remove_provider(st.registry)
    elif st.arg.startswith("test") or st.arg.startswith("ping"):
        _interactive_test_provider(st.registry)
    else:
        if st.registry.use(st.arg):
            cprint(f"  {C.GREEN}Switched to:{C.RESET} {st.arg}")
        else:
            cprint(f"  {C.RED}Unknown provider: {st.arg}{C.RESET}")

    return None


def _model_choices(cfg):
    """Models to offer for one provider: curated first, then its live list.

    A custom gateway (openai-compat and friends) has no curated entry, which
    is why /model used to say "No curated models" with 15 providers set up.
    """
    rows = list(_get_models_for_provider(cfg.kind))
    if rows:
        return rows
    live = _fetch_live_models(cfg.api_base, cfg.api_key) if cfg.api_base else []
    return [(m, m, 0, 0, 0, 0, ["code"]) for m in live]


def _show_model_overview(st: "ReplState") -> None:
    """The full listing (/model list): active models, then every provider."""
    cfg_now = st.registry.get_active()
    models = _model_choices(cfg_now)
    cprint(f"\n  {C.NEON_CYAN}Current:{C.RESET} {C.BOLD}{cfg_now.model}{C.RESET} on {cfg_now.name}")
    if models:
        cprint(f"\n  {C.NEON_PURPLE}{C.BOLD}Models for {cfg_now.name}:{C.RESET}")
        print(f"  {C.BORDER}{'─' * 100}{C.RESET}")
        for i, m in enumerate(models):
            print(_format_model_row(i + 1, m, cfg_now.model))
        print(f"  {C.BORDER}{'─' * 100}{C.RESET}")
    else:
        cprint(f"  {C.DIM}No model list from this provider (offline or no /models). "
               f"Use: /model <model-name>{C.RESET}")
    others = [p for p in st.registry.list_all() if p.id != cfg_now.id]
    if others:
        cprint(f"\n  {C.NEON_PURPLE}{C.BOLD}Other providers:{C.RESET} {C.DIM}(/model p<number> to switch){C.RESET}")
        for i, p in enumerate(others, 1):
            cprint(f"    {C.CYAN}p{i}{C.RESET}  {p.name:18s} {C.DIM}{p.model}{C.RESET}")
    cprint(f"\n  {C.DIM}/model = pick from a list · /model <number|p<N>|name>{C.RESET}")


def _pick_provider_then_model(st: "ReplState") -> None:
    """Two small choices instead of remembering numbers: provider, then model.

    Provider first (so you can switch gateway and model in one go), then
    that provider's models. Each step is cancellable and changes nothing
    until the model is chosen.
    """
    from jebat_cli_new.command_palette import pick_from_list

    active = st.registry.get_active()
    providers = st.registry.list_all()
    rows = [(p.id, f"{p.name}  {p.model}" + ("  (active)" if p.id == active.id else ""))
            for p in providers]
    provider_id = pick_from_list(rows, title="Select a provider")
    if not provider_id:
        return
    cfg = st.registry.configs.get(provider_id)
    if cfg is None:
        cprint(f"  {C.RED}Unknown provider: {provider_id}{C.RESET}")
        return
    models = _model_choices(cfg)
    if not models:
        # Nothing to list: switching provider is still useful.
        st.registry.use(provider_id)
        cprint(f"  {C.GREEN}✓{C.RESET} Provider: {C.BOLD}{cfg.name}{C.RESET} "
               f"{C.DIM}(no model list; current: {cfg.model}){C.RESET}")
        cprint(f"  {C.DIM}Set a model with: /model <name>{C.RESET}")
        return
    model_rows = [(m[0], f"{m[0]}" + ("  (current)" if m[0] == cfg.model else ""))
                  for m in models]
    model_id = pick_from_list(model_rows, title=f"Select a model for {cfg.name}")
    if not model_id:
        return
    st.registry.use(provider_id)
    cfg.model = model_id
    st.registry.save()
    cprint(f"  {C.GREEN}✓{C.RESET} {C.BOLD}{cfg.name}{C.RESET} → {C.CYAN}{model_id}{C.RESET}")


def _cmd_model(st: "ReplState") -> str | None:
    """/model"""
    cfg_now = st.registry.get_active()
    if not cfg_now:
        cprint(f"  {C.DIM}No provider configured. Use: /provider add{C.RESET}")
        return None

    if not st.arg:
        _pick_provider_then_model(st)
        return None

    arg = st.arg.strip()
    if arg in ("list", "ls"):
        _show_model_overview(st)
        return None
    # p<N>: switch the active provider.
    if arg.lower().startswith("p") and arg[1:].isdigit():
        others = [p for p in st.registry.list_all() if p.id != cfg_now.id]
        idx = int(arg[1:]) - 1
        if 0 <= idx < len(others):
            st.registry.use(others[idx].id)
            cprint(f"  {C.GREEN}✓{C.RESET} Provider: {C.BOLD}{others[idx].name}{C.RESET} "
                   f"({others[idx].model})")
        else:
            cprint(f"  {C.RED}Invalid provider number.{C.RESET}")
        return None

    models = _model_choices(cfg_now)
    if arg.isdigit() and models:
        idx = int(arg) - 1
        if 0 <= idx < len(models):
            selected = models[idx]
            cfg_now.model = selected[0]
            st.registry.save()
            cprint(f"  {C.GREEN}✓{C.RESET} Model set to: {C.BOLD}{selected[1]}{C.RESET} ({selected[0]})")
        else:
            cprint(f"  {C.RED}Invalid number.{C.RESET}")
    else:
        cfg_now.model = arg
        st.registry.save()
        cprint(f"  {C.GREEN}✓{C.RESET} Model set to: {C.CYAN}{arg}{C.RESET}")

    return None


def _cmd_think(st: "ReplState") -> str | None:
    """/think"""
    st.agent.plan_first = not st.agent.plan_first
    state = "ON" if st.agent.plan_first else "OFF"
    cprint(f"  Think mode: {C.CYAN}{state}{C.RESET}")

    return None


def _cmd_verbose(st: "ReplState") -> str | None:
    """/verbose"""
    st.agent.verbose = not st.agent.verbose
    state = "ON" if st.agent.verbose else "OFF"
    cprint(f"  Verbose: {C.CYAN}{state}{C.RESET}")

    return None


def _cmd_yolo(st: "ReplState") -> str | None:
    """/yolo"""
    setting = st.arg.strip().lower()
    if setting in ("on", "off"):
        st.agent.yolo = setting == "on"
    elif not setting:
        st.agent.yolo = not st.agent.yolo
    else:
        cprint(f"  {C.DIM}Usage: /yolo [on|off]{C.RESET}")
        return None
    state = "ON — automatic approvals" if st.agent.yolo else "OFF — staged approvals"
    cprint(f"  Tool approvals: {C.CYAN}{state}{C.RESET}")

    return None


def _cmd_compact(st: "ReplState") -> str | None:
    """/compact [focus] — summarize the transcript; optional focus directive."""
    focus = (st.arg or "").strip()
    if focus.lower().startswith("focus"):
        focus = focus[5:].lstrip(" :")
    if not st.agent.messages or len(st.agent.messages) < 4:
        cprint(f"  {C.DIM}Not enough conversation to compact.{C.RESET}")
    else:
        cprint(f"  {C.CYAN}⏳{C.RESET} {C.DIM}Compacting {len(st.agent.messages)} messages"
               f"{(' (focus: ' + focus[:40] + ')') if focus else ''}...{C.RESET}")
        st.agent.messages = _compact_messages(st.agent, st.agent.messages, focus=focus)
        rules = _reload_project_rules() or ""
        cprint(f"  {C.GREEN}✓{C.RESET} Compacted to {len(st.agent.messages)} message(s). "
               f"Context reclaimed.{(' Project rules reloaded.' if rules else '')}")

    return None


def _reload_project_rules() -> str:
    """AGENTS.md + MEMORY.md, capped — re-read after a compaction."""
    chunks = []
    for name in ("AGENTS.md", "MEMORY.md"):
        try:
            path = Path.cwd() / name
            if path.is_file():
                chunks.append(path.read_text(encoding="utf-8", errors="replace")[:2000])
        except OSError:
            continue
    return "\n".join(chunks)


def _memory_file() -> Path:
    """The project's MEMORY.md — auto-memory lives here, in the repo."""
    return Path.cwd() / "MEMORY.md"


def _cmd_name(st: "ReplState"):
    from jebat_cli_new.preferred_name import preference
    text = st.arg.strip()
    action = "clear" if text == "--clear" else "set" if text else "get"
    cprint("  " + preference(action, text if action == "set" else None, explicit=True))


def _cmd_secret(st: "ReplState"):
    from jebat_cli_new.local_secrets import manage
    from jebat_cli_new.session_screen import current_screen
    screen = current_screen.get()
    if not screen or not screen.active:
        cprint("  Use /banner auto to manage secrets in the full-screen console.")
        return
    cprint("  " + manage(_JEBAT_HOME, st.arg, screen))


def _cmd_find(st: "ReplState"):
    from jebat_cli_new.code_search import search
    from jebat_cli_new.tool_cards import record_work
    start = time.monotonic()
    result = search(st.arg)
    live = st.status_state.get("live")
    if (live and live.focus) or not record_work("find_code", {"query": st.arg}, result, start,
                                               not result.startswith("Error:")):
        cprint(result)


def _cmd_remember(st: "ReplState") -> str | None:
    """/remember <fact> — append an auto-memory note to MEMORY.md."""
    fact = (st.arg or "").strip()
    if not fact:
        cprint(f"  {C.DIM}Usage: /remember <fact>  (also: /remember user|feedback|project|reference <fact>){C.RESET}")
        return None
    kind = "project"
    for candidate in ("user", "feedback", "project", "reference"):
        if fact.lower().startswith(candidate + " "):
            kind, fact = candidate, fact[len(candidate) + 1:].strip()
            break
    if not fact:
        cprint(f"  {C.DIM}Nothing to remember.{C.RESET}")
        return None
    path = _memory_file()
    section = f"## {kind.capitalize()}"
    stamp = datetime.now().strftime("%Y-%m-%d")
    try:
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        if section not in existing:
            if existing and not existing.endswith("\n"):
                existing += "\n"
            existing += f"\n{section}\n"
        existing += f"- {stamp}: {fact[:500]}\n"
        path.write_text(existing, encoding="utf-8")
        if live := st.status_state.get("live"):
            live.workspace.record("Decision", fact)
            live.save(live.recovery.pending)
        cprint(f"  {C.GREEN}✓{C.RESET} Remembered ({kind}) in MEMORY.md")
    except OSError as exc:
        cprint(f"  {C.RED}✗{C.RESET} Could not write MEMORY.md: {exc}")
    return None


def _cmd_memory(st: "ReplState") -> str | None:
    """/memory — stored facts + MEMORY.md sections + recall stats."""
    mem = memory_list()
    lines = []
    if mem:
        lines += [f"  {C.CYAN}{k}{C.RESET}: {v}" for k, v in mem.items()]
    else:
        lines.append(f"  {C.DIM}No store entries.{C.RESET}")
    path = _memory_file()
    try:
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            lines.append(f"  {C.CYAN}MEMORY.md{C.RESET} ({len(text):,} bytes, {text.count(chr(10))} lines)")
            for line in text.splitlines()[:30]:
                if line.strip():
                    lines.append(f"    {line[:120]}")
    except OSError:
        pass
    try:
        from jebat.core.memory.manager import MemoryManager

        stats = MemoryManager({}).get_stats()
        if isinstance(stats, dict) and stats:
            parts = ", ".join(f"{k}={v}" for k, v in list(stats.items())[:6])
            lines.append(f"  {C.DIM}recall stats: {parts}{C.RESET}")
    except Exception:
        pass
    panel("Memory", "\n".join(lines))
    return None


def _cmd_mem_plus(st: "ReplState") -> str | None:
    """/mem+"""
    if not st.arg:
        cprint(f"  {C.DIM}Usage: /mem+ key value{C.RESET}")
    else:
        parts = st.arg.split(maxsplit=1)
        key = parts[0]
        value = parts[1] if len(parts) > 1 else ""
        memory_store(key, value)
        live = st.status_state.get('live')
        if live:
            live.workspace.recalled.pop(key, None)
        cprint(f"  {C.GREEN}Stored:{C.RESET} {key}")

    return None


def _cmd_mem(st: "ReplState") -> str | None:
    """/mem"""
    mem = memory_list()
    if mem:
        for k, v in mem.items():
            cprint(f"  {C.CYAN}{k}{C.RESET}: {v}")
    else:
        cprint(f"  {C.DIM}No memory entries.{C.RESET}")

    return None


def _cmd_tasks(st: "ReplState") -> str | None:
    """/tasks"""
    tasks = st.taskdb.list_tasks(10)
    if tasks:
        lines = []
        for t in tasks:
            tag_str = f" [{C.YELLOW}{t[4]}{C.RESET}]" if t[4] else ""
            lines.append(f"  {C.CYAN}#{t[0]}{C.RESET} {t[1][:16]} {C.DIM}{t[2][:50]}{C.RESET}{tag_str}")
        panel("Recent Tasks", "\n".join(lines))
    else:
        cprint(f"  {C.DIM}No tasks yet.{C.RESET}")

    return None


def _cmd_task(st: "ReplState") -> str | None:
    """/task"""
    if not st.arg:
        cprint(f"  {C.DIM}Usage: /task <id>{C.RESET}")
    else:
        try:
            tid = int(st.arg)
            row = st.taskdb.get_task(tid)
            if row:
                lines = [
                    f"  {C.CYAN}ID:{C.RESET} {row[0]}",
                    f"  {C.CYAN}Time:{C.RESET} {row[1]}",
                    f"  {C.CYAN}Prompt:{C.RESET} {row[2][:100]}",
                    f"  {C.CYAN}Response:{C.RESET} {(row[3] or '')[:200]}",
                    f"  {C.CYAN}Tokens:{C.RESET} {row[4]}  {C.CYAN}Status:{C.RESET} {row[5]}  {C.CYAN}Tag:{C.RESET} {row[6] or 'none'}",
                ]
                panel(f"Task #{tid}", "\n".join(lines))
            else:
                cprint(f"  {C.RED}Task #{tid} not found.{C.RESET}")
        except ValueError:
            cprint(f"  {C.RED}Invalid task ID.{C.RESET}")

    return None


def _cmd_session(st: "ReplState") -> str | None:
    """/session"""
    if st.agent.messages:
        path = st.taskdb.save_session(st.agent.messages)
        cprint(f"  {C.GREEN}Session saved:{C.RESET} {path}")
    else:
        cprint(f"  {C.DIM}No messages to save.{C.RESET}")

    return None


def _cmd_sessions(st: "ReplState") -> str | None:
    """/sessions"""
    sessions = st.taskdb.load_sessions()
    if sessions:
        lines = [f"  {C.CYAN}{s['file']}{C.RESET} — {s['messages']} messages" for s in sessions]
        panel("Saved Sessions", "\n".join(lines))
    else:
        cprint(f"  {C.DIM}No sessions saved yet.{C.RESET}")

    return None


def _cmd_health(st: "ReplState") -> str | None:
    """/health"""
    lines = []
    try:
        from jebat.features.memory import EnhancedMemorySystem
        mem = EnhancedMemorySystem()
        traces = list(mem.traces.values())
        strengths = [t.calculate_current_strength() for t in traces]
        healthy = sum(1 for s in strengths if s > 0.5)
        health_pct = (healthy / len(strengths) * 100) if strengths else 0
        lines.append(f"  Memory: {len(traces)} traces, {health_pct:.0f}% healthy")
    except Exception:
        lines.append("  Memory: unavailable")
    state = _load_dream_state()
    lines.append(f"  Dreams: {state.get('dream_count', 0)} total, {state.get('sessions_since_dream', 0)} sessions since last")
    cfg = st.registry.get_active()
    if cfg:
        lines.append(f"  Provider: {cfg.kind}/{cfg.model}")
    else:
        lines.append("  Provider: none")
    jebat_dir = Path.home() / '.jebat'
    if jebat_dir.exists():
        total = sum(f.stat().st_size for f in jebat_dir.rglob('*') if f.is_file())
        lines.append(f"  Storage: {total / 1024:.0f} KB in ~/.jebat/")
    panel("System Health", "\n".join(lines))

    return None


def _cmd_advisor(st: "ReplState") -> str | None:
    """/advisor"""
    if not st.arg:
        cprint(f"  {C.DIM}Usage: /advisor classify <text> --categories cat1,cat2,cat3{C.RESET}")
        cprint(f"  {C.DIM}       /advisor verify <text> --claim <claim>{C.RESET}")
        cprint(f"  {C.DIM}       /advisor score <text> --criteria low,medium,high{C.RESET}")
    else:
        # Parse subcommand
        parts = st.arg.split(maxsplit=1)
        sub = parts[0] if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        try:
            import asyncio
            from routers.advisor import _decide
            if sub == "classify" and "--categories" in rest:
                text, _, cats = rest.partition("--categories")
                categories = [c.strip() for c in cats.strip().split(",")]
                questions = {"category": {"type": "Choice", "instructions": "Classify", "candidates": categories}}
                answers, _ = asyncio.run(_decide(text.strip(), questions))
                result = answers.get("category", {})
                cprint(f"  {C.GREEN}Category:{C.RESET} {result.get('answer', '?')} ({result.get('confidence', 0):.0%})")
            elif sub == "verify" and "--claim" in rest:
                text, _, claim = rest.partition("--claim")
                questions = {"check": {"type": "Noul", "instructions": claim.strip()}}
                answers, _ = asyncio.run(_decide(text.strip(), questions))
                result = answers.get("check", {})
                prob = result.get("probability", 0.5)
                verdict = f"{C.GREEN}YES{C.RESET}" if result.get("answer") else f"{C.RED}NO{C.RESET}"
                cprint(f"  {verdict} ({prob:.0%} confidence)")
            elif sub == "score" and "--criteria" in rest:
                text, _, crits = rest.partition("--criteria")
                criteria = [c.strip() for c in crits.strip().split(",")]
                questions = {"rating": {"type": "Score", "instructions": "Rate", "criteria": criteria}}
                answers, _ = asyncio.run(_decide(text.strip(), questions))
                result = answers.get("rating", {})
                score_val = result.get("answer", 0)
                cprint(f"  {C.CYAN}Score:{C.RESET} {score_val}/{len(criteria)-1}")
            else:
                cprint(f"  {C.DIM}Unknown subcommand. Use classify/verify/score.{C.RESET}")
        except Exception as e:
            cprint(f"  {C.RED}Advisor error: {e}{C.RESET}")

    return None


def _cmd_providers(st: "ReplState") -> str | None:
    """/providers"""
    result = tool_provider_health()
    panel("Provider Health", result)

    return None


def _cmd_diff(st: "ReplState") -> str | None:
    """/diff"""
    from jebat_cli_new.tool_cards import record_work
    start = time.monotonic()
    result = tool_diff_preview(st.arg if st.arg else None)
    if not record_work("git_diff", {"target": st.arg or "unstaged"}, result, start, not result.startswith("Error:")):
        panel("Git Diff", result)

    return None


def _cmd_tool(st: "ReplState") -> str | None:
    """/tool /tools"""
    from jebat_cli_new.tool_command import run_tool_command
    import shlex
    try:
        tokens = shlex.split(st.arg) if st.arg else ["list"]
    except ValueError as exc:
        cprint(f"  {C.RED}Tool command error: {exc}{C.RESET}")
        return None
    if tokens and tokens[0] in ("open", "cards"):
        # Interactive card viewer: navigate and expand tool output in place.
        from jebat_cli_new import jebat as _j
        from jebat_cli_new.tool_cards import browse

        browse(_j._TOOL_LOG)
        return None
    if tokens and tokens[0] == "log":
        # Reopen a folded tool card: the full output of the last calls.
        from jebat_cli_new import jebat as _j

        log = _j._TOOL_LOG
        if not log:
            cprint(f"  {C.DIM}No tool output in this session yet.{C.RESET}")
            return None
        want = tokens[1] if len(tokens) > 1 else "1"
        entries = log[-int(want):] if want.isdigit() else log[-1:]
        for entry in entries:
            cprint(f"  {C.CYAN}{entry['name']}{C.RESET} {C.DIM}{entry['ms']:.0f}ms{C.RESET}")
            for line in str(entry["result"]).splitlines():
                cprint(f"    {line}")
        return None
    if st.agent.yolo and "--yolo" not in tokens:
        tokens.append("--yolo")
    try:
        rc = run_tool_command(tokens)
    except KeyboardInterrupt:
        cprint("  Tool call cancelled.")
        return
    if rc:
        cprint(f"  {C.YELLOW}Tool command exited with code {rc}.{C.RESET}")

    return None


def _cmd_export(st: "ReplState") -> str | None:
    """/export"""
    output = st.arg if st.arg else None
    result = tool_export_backup(output)
    panel("Export", result)

    return None


def _cmd_dream(st: "ReplState") -> str | None:
    """/dream /mimpi"""
    job = st.status_state.get("dream_job")
    if job and job.status() == "running":
        cprint(f"  Auto-Mimpi is already running ({job.id}). Use /status for progress.")
        return
    cprint(f"  {C.DIM}Running dream cycle...{C.RESET}")
    _run_dream(st.taskdb)

    return None


def _cmd_history(st: "ReplState") -> str | None:
    """/history"""
    sessions = _load_session_history()
    if sessions:
        lines = [f"  {C.CYAN}{s['file']}{C.RESET} — {s['count']} messages" for s in sessions]
        panel("Session History", "\n".join(lines))
    else:
        cprint(f"  {C.DIM}No sessions saved yet.{C.RESET}")

    return None


def _cmd_swarm(st: "ReplState") -> str | None:
    """/swarm [status|stop [id]|board] <task> [--budget 50k]"""
    from jebat_cli_new import swarm as _swarm

    arg = (st.arg or "").strip()
    if not arg:
        cprint(f"  {C.YELLOW}Usage: /swarm <task> [--budget 50k]{C.RESET}")
        cprint(f"  {C.DIM}        /swarm board | results — live status or collected output{C.RESET}")
        cprint(f"  {C.DIM}        /swarm stop [id] — cancel the run or one task{C.RESET}")
        return None
    lower = arg.lower()
    run = _swarm.current()
    if lower == "results":
        from jebat.repl.redact import redact
        if run is None:
            cprint("  No swarm run in this session.")
            return
        for task in run.tasks:
            cprint(f"  {C.CYAN}{task.id}  {task.role or 'agent'} · {task.state()}{C.RESET}")
            cprint(redact(task.details()))
        return
    if lower in ("status", "board"):
        if run is None:
            cprint(f"  {C.DIM}No swarm run in this session.{C.RESET}")
            return None
        panel("Swarm Board", run.board())
        return None
    if lower.startswith("stop"):
        if run is None:
            cprint(f"  {C.DIM}No swarm run to stop.{C.RESET}")
            return None
        target = arg[4:].strip()
        stopped = run.stop(target)
        cprint(f"  {C.GREEN}✓{C.RESET} Stopped: {', '.join(stopped) or 'nothing'}")
        return None
    budget = 0
    if "--budget" in arg:
        head, _, budget_text = arg.partition("--budget")
        budget = _swarm.parse_budget(budget_text.strip().split()[0] if budget_text.strip() else "")
        arg = head.strip()
    if not arg:
        cprint(f"  {C.YELLOW}Usage: /swarm <task> [--budget 50k]{C.RESET}")
        return None

    # Sequential AutoOrchestrator for short tasks: the plan is cheap and
    # in-process. A budget or the `status` expectation implies the parallel
    # supervisor (background jobs + worktree board).
    orch = AutoOrchestrator(lambda: Agent(st.registry, st.taskdb, st.skills, yolo=st.agent.yolo, verbose=st.agent.verbose, plan_first=False))
    if budget or "--parallel" in arg:
        if run and any(task.state() in ('running', 'waiting') for task in run.tasks):
            cprint("  A swarm is running. Use /swarm board or /stop.")
            return
        prompts = [part.strip() for part in arg.replace("--parallel", "").split(";") if part.strip()]
        if not prompts:
            cprint("  Supply at least one assignment.")
            return
        run = _swarm.SwarmRun(budget_tokens=budget, label="repl")
        try:
            run.launch(prompts)
        except ValueError as exc:
            cprint(f'  {exc}')
            return
        _swarm.set_current(run)
        cprint(f"  {C.GREEN}✓{C.RESET} Swarm started: {len(run.tasks)} task(s) (budget {budget:,} tok)")
        panel("Swarm Board", run.board())
        return None
    from jebat_cli_new import jebat as cli
    from jebat.repl.redact import redact
    try:
        result = orch.run(arg, live=st.status_state.get("live"))
    except KeyboardInterrupt:
        cprint("  Swarm cancelled.")
        return
    except cli.ProviderError as exc:
        cprint(f"  Swarm failed: {redact(str(exc))[:320]}")
        return
    panel("Auto-Orchestration Result", result)

    return None


def _cmd_stop(st: "ReplState") -> str | None:
    """/stop [id] — stop the active swarm (or one of its tasks)."""
    from jebat_cli_new import swarm as _swarm

    run = _swarm.current()
    if run is None:
        cprint(f"  {C.DIM}No swarm run in this session.{C.RESET}")
        return None
    stopped = run.stop((st.arg or "").strip())
    cprint(f"  {C.GREEN}✓{C.RESET} Stopped: {', '.join(stopped) or 'nothing'}")
    return None


def _cmd_agentdb(st: "ReplState") -> str | None:
    """/agentdb"""
    runs = st.taskdb.get_agent_runs(10)
    if runs:
        lines = []
        for r in runs:
            ts, task_text, prov, mdl, tok, lat, tc, stat, ghost = r
            ghost_str = " 👻" if ghost else ""
            lines.append(f"  {C.CYAN}{ts[:19]}{C.RESET} {prov}/{mdl} {tok:,}tok {lat}ms {tc}tools {C.DIM}{task_text[:40]}{C.RESET}{ghost_str}")
        panel("Agent Runs (agent_runs)", "\n".join(lines))
    else:
        cprint(f"  {C.DIM}No st.agent runs recorded yet.{C.RESET}")

    return None


def _cmd_commit(st: "ReplState") -> str | None:
    from jebat_cli_new.commit_review import commit_staged
    from jebat_cli_new.session_screen import current_screen
    from jebat_cli_new.workspace import safe_text

    screen = current_screen.get()
    if not screen or not screen.active or not screen.reader:
        cprint('  Open the fullscreen console with /banner auto to review staged files.')
        return
    ok, message = commit_staged(screen, st.arg)
    if not ok:
        cprint('  ' + safe_text(message))


def _cmd_live(st: "ReplState"):
    live = st.status_state.get("live")
    if not live:
        cprint("  Open an interactive JEBAT session to use this command.")
        return
    mode = st.arg.strip().lower()
    views = {"/timeline": "timeline", "/sources": "sources", "/changes": "git", "/pulse": "pulse", "/mimpi-recall": "memory",
             "/pendekar": "agents", "/pencak-live": "phases", "/search": "search", "/review": "git",
             "/shortcuts": "shortcuts", "/rewind": "rewind", "/favorites": "favorites", "/queue": "queue"}
    if st.cmd in views:
        if live.reader.busy.get("panel"):
            live.open_view = views[st.cmd]
        else:
            cprint("  Switch to /banner auto to open this inspector.")
    elif st.cmd == "/report":
        if not live.report:
            cprint("  No turn to report yet.")
        for label, detail in live.report:
            cprint(f"  {label}: {detail}")
    elif st.cmd == "/undo-edit":
        from jebat_cli_new.live_console import confirm
        try:
            cprint("  " + live.workspace.undo_edit(confirm))
        except (OSError, ValueError) as exc:
            cprint(f"  Cannot undo: {exc}")
    elif st.cmd == "/focus":
        if mode not in ("", "on", "off"):
            cprint("  Use /focus on or /focus off.")
            return
        live.focus = mode == "on" if mode else not live.focus
        cprint("  Focus on · /focus off restores tool history" if live.focus else "  Focus off")
        if warning := live.save_display():
            cprint(warning)
    elif st.cmd == "/autofold":
        if mode in ("on", "off"):
            live.autofold = mode == "on"
            if warning := live.save_display():
                cprint(warning)
        cprint(f"  Auto-fold: {'on' if live.autofold else 'off'} · /autofold on|off")
    elif st.cmd == "/pin":
        try:
            cprint("  " + live.pin(st.arg))
        except OSError as exc:
            cprint(f"  Could not save instructions: {exc}")
    elif st.cmd == "/handoff":
        cprint(live.handoff_summary() or "  No work to hand off.")
    elif st.cmd == "/failure":
        cprint(live.failure or "  No tool failure in the last turn.")
    elif st.cmd == "/retry":
        if live.retry:
            live.draft = live.retry
        else:
            cprint("  No failed turn to retry.")
    elif st.cmd == "/rounds":
        if mode:
            if not mode.isdecimal() or len(mode) > 3 or not 1 <= int(mode) <= 500:
                cprint("  Use /rounds 1–500.")
                return
            live.rounds = int(mode)
            if warning := live.save_display():
                cprint(warning)
        unit = "round" if live.rounds == 1 else "rounds"
        cprint(f"  Tool budget: {live.rounds} {unit} per turn · /more resumes a pause")
    elif st.cmd == "/more":
        if not live.paused_task:
            cprint("  No paused tool run.")
            return
        st.prompt = "Continue the previous task."
        return "fallthrough"
    elif st.cmd == "/decision":
        if st.arg.strip():
            live.workspace.record("Decision", st.arg.strip())
            live.save(live.recovery.pending)
            cprint("  Decision pinned · /timeline")
        else:
            cprint("\n".join(live.workspace.decisions()) or "  /decision <text> pins a decision.")
    elif st.cmd == "/recover":
        try:
            if not live.recovery.enabled:
                cprint("  Session recovery is disabled for this session.")
                return
            if st.agent.messages and not live.recovery.pending and live.recovery.previous:
                from jebat_cli_new.live_console import confirm
                if not confirm("Replace this conversation with the interrupted session?"):
                    return
            events, live.draft = live.recovery.restore(st.agent)
            live.workspace.events = events
            cprint("  Restored session. Review any unfinished prompt before sending.")
        except (OSError, ValueError) as exc:
            cprint(f"  {exc}")
    elif st.cmd == "/onboard":
        live.onboard(st.registry)
    elif st.cmd == "/autoswarm":
        cprint("  " + live.team.configure(mode))
    elif st.cmd == "/autoskill":
        if mode in ("ask", "on", "off"):
            live.skills.mode = mode
            if mode == "off":
                live.skills.release(st.agent)
        cprint(f"  Auto Skill: {live.skills.mode} · /autoskill on|ask|off · /skill why")
    elif st.cmd == "/motion":
        if live.reduced_motion:
            cprint("  Motion off · JEBAT_REDUCED_MOTION=1")
            return
        if mode in ("on", "off"):
            live.motion = mode == "on"
            if warning := live.save_display():
                cprint(warning)
        cprint("  Motion: " + ("on" if live.motion else "off") + " · /motion on|off")
    elif st.cmd == "/todo":
        cprint(live.todo(st.arg))
    elif st.cmd == "/unfinished":
        live.refresh_tasks()
        cprint("\n".join(live.task_rows) or "  No unfinished tasks.")


def _skill_card(skills, name, reason):
    from jebat_cli_new import jebat as cli
    from jebat_cli_new.live_console import skill_card

    import shutil
    size = shutil.get_terminal_size()
    skill_card(skills, name, reason, cli._TOOL_LOG, max(20, size.columns - min(40, size.columns // 4)))


def _cmd_skill(st: "ReplState") -> str | None:
    """/skill"""
    if not st.arg:
        return _cmd_skills(st)
    active = st.agent.active_skill_names
    live = st.status_state.get("live")
    if st.arg == "why" and live:
        cprint(live.skills.why(active))
        return
    info = st.skills.get_skill_info(st.arg)
    if not info:
        cprint(f"  {C.RED}Skill not found: {st.arg}{C.RESET}")
        return None
    names = active if st.arg in active else [*active, st.arg]
    if not any(name == st.arg for name, _ in st.skills.context_skills(names)):
        cprint(f"  {C.YELLOW}Not loaded: {st.arg} is empty or exceeds the skill budget.{C.RESET}")
        return None
    if st.arg not in active:
        active.append(st.arg)
    if live:
        live.skills.manual(st.arg)
        _skill_card(st.skills, st.arg, "Selected manually")
    else:
        cprint(f"  {C.GREEN}✓{C.RESET} {C.CYAN}{st.arg}{C.RESET} · loaded")
    return None


def _cmd_unskill(st: "ReplState") -> None:
    from jebat_cli_new.command_palette import pick_from_list

    active = st.agent.active_skill_names
    if not active:
        cprint("  No skills loaded.")
        return
    name = st.arg or pick_from_list([(n, n) for n in active], title="Unload a skill")
    if not name:
        return
    if name not in active:
        cprint(f"  Not loaded: {name}")
        return
    active.remove(name)
    if live := st.status_state.get("live"):
        live.skills.removed(name)
    cprint(f"  {C.CYAN}{name}{C.RESET} · unloaded")


def _cmd_mcp(st: "ReplState") -> None:
    from jebat_cli_new import mcp_bridge
    from jebat_cli_new.theme import _fit_label

    action, _, target = st.arg.strip().partition(" ")
    target = target.strip()
    if action not in ("", "list", "check") or (target and action != "check"):
        cprint("  Usage: /mcp [check [server]]")
        return
    try:
        servers = mcp_bridge.list_servers()
    except (mcp_bridge.MCPBridgeError, AttributeError, TypeError, ValueError):
        cprint("  Cannot read MCP configuration.")
        return
    if not servers:
        cprint("  No MCP servers configured.")
        return
    if target:
        servers = [s for s in servers if s["name"] == target]
        if not servers:
            cprint("  Unknown server. Use /mcp to list configured names.")
            return
    checks = {}
    if st.startup:
        checks.update(st.startup.health.states)
        mcp = st.startup.mcp
        checks[mcp.name] = f"{mcp.count} tools" if mcp.status == "connected" else mcp.status
    if action == "check":
        enabled = [s["name"] for s in servers if s["enabled"]]
        if enabled:
            cprint(f"  Checking {len(enabled)} MCP server(s)…", flush=True)
            try:
                checks = mcp_bridge.check_servers(enabled)
            except KeyboardInterrupt:
                cprint("  Check cancelled.")
                return
    cprint(f"  {C.BOLD}MCP servers  {len(servers)}{C.RESET}")
    for server in servers:
        name = server["name"]
        state = checks.get(name, "configured") if server["enabled"] else "disabled"
        color = C.GREEN if state.endswith(" tools") else {"reachable": C.GREEN, "configured": C.CYAN, "disabled": C.DIM}.get(state, C.YELLOW)
        transport = _fit_label(server["transport"], 18)
        cprint(f"  {color}{state:<17}{C.RESET} {transport:<10}  {_fit_label(name, len(name) * 2)}")
    if not action or action == "list":
        cprint("  /mcp check [server] · verify the handshake and tool catalog")


def _cmd_status(st: "ReplState") -> str | None:
    """/status"""
    cfg = st.registry.get_active()
    procs = len([m for m in st.agent.messages if m.role == "assistant"])
    ctx = st.agent._estimate_context_tokens(st.agent.messages)
    cprint(f"  {C.BOLD}JEBAT Status:{C.RESET}")
    cprint(f"    {C.CYAN}Provider{C.RESET}  {cfg.kind if cfg else 'none'}")
    cprint(f"    {C.CYAN}Model{C.RESET}     {cfg.model if cfg else 'none'}")
    cprint(f"    {C.CYAN}Messages{C.RESET}  {procs}")
    cprint(f"    {C.CYAN}Iterations{C.RESET} {st.agent.iterations}")
    cprint(f"    {C.CYAN}Tokens{C.RESET}    ~{st.agent.total_tokens}")
    cprint(f"    {C.CYAN}Latency{C.RESET}   {st.agent.total_latency:.1f}s")
    cprint(f"    {C.CYAN}Context{C.RESET}   {ctx} tokens (~)")
    cprint(f"    {C.CYAN}Ghost{C.RESET}     { 'ON' if st.agent.ghost_mode else 'OFF'}")
    cprint(f"    {C.CYAN}Plan{C.RESET}      { 'ON' if st.agent.plan_first else 'OFF'}")
    cprint(f"    {C.CYAN}Verbose{C.RESET}   { 'ON' if st.agent.verbose else 'OFF'}")
    job = st.status_state.get("dream_job")
    if job:
        cprint(f"    {C.CYAN}Auto-Mimpi{C.RESET} {job.status()} · {job.out_path}")
    if live := st.status_state.get("live"):
        cprint(f"    Memory    {live.memories} stored · {live.recalled} recalled last turn")
        cprint(f"    {live.dream_status()}")
    from jebat_cli_new import desktop_bridge

    desktop = (f"{C.GREEN}ON{C.RESET}  {C.DIM}DeskDive computer use{C.RESET}"
               if desktop_bridge.available()
               else f"{C.DIM}off  (install DeskDive for computer use){C.RESET}")
    cprint(f"    {C.CYAN}Desktop{C.RESET}   {desktop}")

    return None


def _cmd_ping(st: "ReplState") -> str | None:
    """/ping"""
    cprint(f"  {C.CYAN}Pinging providers...{C.RESET}")
    _interactive_test_provider(st.registry)

    return None


def _cmd_mode(st: "ReplState") -> str | None:
    """/mode"""
    arg_lower = (st.arg or "").lower()
    if arg_lower and arg_lower in MODES:
        if live := st.status_state.get("live"):
            live.chat_agents.select(arg_lower)
        else:
            st.agent.mode = arg_lower
        m = MODES[arg_lower]
        cprint(f"  {m['icon']} Mode: {m['color']}{m['name']}{C.RESET} — {m['desc']}")
        cprint(f"  {C.DIM}Tools: {', '.join(m['tools'])}{C.RESET}")
    elif arg_lower == "list" or not st.arg:
        cprint(f"  {C.BOLD}Modes:{C.RESET}")
        for key, m in MODES.items():
            marker = f" {C.GREEN}←{C.RESET}" if key == st.agent.mode else ""
            cprint(f"    {m['icon']} {m['color']}{key:12s}{C.RESET} {m['desc']}{marker}")
        cprint(f"  {C.DIM}Usage: /mode <name>{C.RESET}")
    else:
        cprint(f"  {C.RED}Unknown mode: {st.arg}{C.RESET}. Use /mode list")

    return None


def _cmd_brainstorm(st: "ReplState") -> str | None:
    """/brainstorm"""
    topic = st.arg or "general"
    mode = "default"
    if ":" in topic:
        parts = topic.split(":", 1)
        mode = parts[0].strip().lower()
        topic = parts[1].strip()
    prompt = BRAINSTORM_PROMPTS.get(mode, BRAINSTORM_PROMPTS["default"])
    cprint(f"  {C.MAGENTA}🧠 Brainstorm:{C.RESET} {topic} (mode: {mode})")
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": topic}]
    st.agent.spinner.start("Brainstorming")
    resp = st.agent._call_llm(messages)
    st.agent.spinner.stop()
    _print_answer(resp.text)
    cprint(f"  {C.DIM}💡 Tip: Use {C.CYAN}/advisor score <idea> --criteria weak,viable,strong{C.RESET}{C.DIM} to rank ideas.{C.RESET}")

    return None


def _cmd_scan(st: "ReplState") -> str | None:
    """/scan"""
    path = st.arg or "."
    cprint(f"  {C.RED}🛡️ Security Scan:{C.RESET} {path}")
    result = tool_security_scan(path)
    _print_answer(result)

    return None


def _cmd_audit(st: "ReplState") -> str | None:
    """/audit"""
    path = st.arg or "."
    cprint(f"  {C.YELLOW}📋 Dependency Audit:{C.RESET} {path}")
    result = tool_dependency_audit(path)
    _print_answer(result)

    return None


def _cmd_ports(st: "ReplState") -> str | None:
    """/ports"""
    host = st.arg or "127.0.0.1"
    cprint(f"  {C.CYAN}🔌 Port Scan:{C.RESET} {host}")
    result = tool_port_scan(host)
    _print_answer(result)

    return None


def _cmd_detect(st: "ReplState") -> str | None:
    """/detect"""
    path = st.arg or "."
    cprint(f"  {C.CYAN}🔍 Framework Detection:{C.RESET} {path}")
    result = tool_framework_detect(path)
    _print_answer(result)

    return None


def _cmd_scaffold(st: "ReplState") -> str | None:
    """/scaffold"""
    if not st.arg:
        cprint(f"  {C.DIM}Usage: /scaffold <framework> [name]{C.RESET}")
        cprint(f"  {C.DIM}Available: fastapi, flask, express{C.RESET}")
    else:
        parts = st.arg.split()
        fw = parts[0]
        name = parts[1] if len(parts) > 1 else f"my-{fw}-app"
        cprint(f"  {C.GREEN}📁 Scaffold:{C.RESET} {fw} → {name}")
        result = tool_framework_scaffold(fw, name)
        _print_answer(result)

    return None


def _cmd_ctx(st: "ReplState") -> str | None:
    """/ctx"""
    if hasattr(st.agent, "context_tracker"):
        st.agent.context_tracker.display()
    else:
        cprint(f"  {C.DIM}Context tracker not active. Run a task first.{C.RESET}")

    return None


def _context_breakdown(st: "ReplState") -> str:
    """Token breakdown of everything that occupies the context window."""
    from jebat_cli_new.jebat import _JEBAT_HOME

    agent = st.agent

    def _tokens(text: str) -> int:
        return max(0, len(text or "") // 4)

    parts: List[tuple[str, int]] = []
    system = str(getattr(getattr(agent, "system_prompt", ""), "__str__", lambda: "")() or "")
    parts.append(("system prompt", _tokens(system)))
    for name in ("AGENTS.md", "MEMORY.md", "DESIGN.md"):
        for root in (Path.cwd(), _JEBAT_HOME):
            candidate = root / name
            try:
                if candidate.is_file():
                    parts.append((f"{name} ({root.name})", _tokens(candidate.read_text(encoding="utf-8", errors="replace"))))
                    break
            except OSError:
                continue
    skills = list(getattr(agent, "active_skill_names", []) or [])
    if skills:
        parts.append((f"skills ({len(skills)})", _tokens(" ".join(skills)) * 4))
    msgs = getattr(agent, "messages", []) or []
    parts.append((f"history ({len(msgs)} msgs)", _tokens("".join(str(getattr(m, "content", "")) for m in msgs))))
    tools = []
    try:
        tools = [t for t in (getattr(agent, "allowed_tools", None) or [])]
    except Exception:
        pass
    if tools:
        parts.append((f"tools ({len(tools)})", _tokens(",".join(str(t) for t in tools))))

    live = st.status_state.get('live')
    if live and live.usage.context:
        parts = list(live.usage.context.items())
    total = sum(v for _, v in parts)
    limit = int(getattr(st.agent, "_context_window", 0) or 0)
    if not limit:
        cfg = st.registry.get_active()
        limit = 0
        try:
            from jebat_cli_new import jebat as _j

            model = (getattr(cfg, "model", "") or "").strip().lower()
            for rows in _j.MODEL_CATALOG.values():
                for row in rows:
                    if str(row[0]).lower() == model:
                        limit = int(row[2] or 0)
                        break
        except Exception:
            limit = 0
    scope = 'last request' if live and live.usage.context else 'local inventory'
    lines = [f"  {C.CYAN}Context breakdown{C.RESET} · {scope} ({total:,} est. tokens)"]
    for name, value in sorted(parts, key=lambda x: -x[1]):
        pct = (value * 100 // total) if total else 0
        bar = "█" * (pct // 5)
        lines.append(f"    {name:26s} {value:>8,} {C.DIM}{bar}{C.RESET} {pct}%")
    if limit:
        lines.append(f"  {C.DIM}window {limit:,} tok — {min(100, total * 100 // limit)}% used{C.RESET}")
        if total * 100 // limit > 80:
            lines.append(f"  {C.YELLOW}above 80% — run /compact to make room{C.RESET}")
    else:
        lines.append(f"  {C.DIM}model window unknown for this model{C.RESET}")
    return "\n".join(lines)


def _cmd_context(st: "ReplState") -> str | None:
    """/context"""
    cprint(_context_breakdown(st))
    return None


def _cmd_memory_plus(st: "ReplState") -> str | None:
    """/memory+"""
    if not st.arg:
        cprint(f"  {C.DIM}Usage: /memory+ <key> = <value>{C.RESET}")
    elif "=" in st.arg:
        key, val = st.arg.split("=", 1)
        memory_store(key.strip(), val.strip())
        cprint(f"  {C.GREEN}Stored:{C.RESET} {key.strip()}")
    else:
        cprint(f"  {C.DIM}Usage: /memory+ <key> = <value>{C.RESET}")

    return None


def _cmd_recall(st: "ReplState") -> str | None:
    """/recall"""
    query = st.arg or ""
    try:
        from jebat.features.memory import EnhancedMemorySystem
        mem = EnhancedMemorySystem()
        traces = list(mem.traces.values())
        if query:
            traces = [t for t in traces if query.lower() in t.content.lower() or any(query.lower() in tag.lower() for tag in t.tags)]
        if not traces:
            cprint(f"  {C.DIM}No memories found{' for: ' + query if query else ''}.{C.RESET}")
        else:
            traces.sort(key=lambda t: t.calculate_current_strength(), reverse=True)
            lines = []
            for t in traces[:10]:
                strength = t.calculate_current_strength()
                bar = '█' * int(strength * 5) + '░' * (5 - int(strength * 5))
                lines.append(f"  {bar} {C.CYAN}{t.content[:60]}{C.RESET} {C.DIM}[{', '.join(sorted(t.tags)[:3])}]{C.RESET}")
            panel(f"Recall ({len(traces)} found)", "\n".join(lines))
    except Exception as e:
        cprint(f"  {C.RED}Memory error: {e}{C.RESET}")

    return None


def _cmd_delegate(st: "ReplState") -> str | None:
    """/delegate"""
    from jebat_cli_new import jebat as _j
    isolate = st.arg.startswith("--isolated")
    rest = st.arg
    if isolate:
        rest = st.arg[len("--isolated"):].strip()
    if not rest or ":" not in rest:
        cprint(f"  {C.DIM}Usage: /delegate [--isolated] <agent>:<task>{C.RESET}")
        cprint(f"  {C.DIM}Agents: {', '.join(AGENT_PROFILES.keys())}{C.RESET}")
    else:
        agent_name, task = rest.split(":", 1)
        agent_name = agent_name.strip().lower()
        if agent_name in AGENT_PROFILES:
            profile = AGENT_PROFILES[agent_name]
            cprint(f"  {profile['icon']} Delegating to {agent_name}..."
                   + (f" {C.DIM}(isolated worktree){C.RESET}" if isolate else ""))
            try:
                result = _delegate_to_agent(agent_name, task.strip(), st.registry, st.taskdb, st.skills,
                                            isolate=isolate, parent=st.agent)
            except KeyboardInterrupt:
                cprint("  Delegation cancelled.")
                return
            except _j.ProviderError as exc:
                from jebat.repl.redact import redact
                cprint(f"  Delegation failed: {redact(str(exc))[:320]}")
                return
            if st.status_state.get("live"):
                from jebat_cli_new.live_console import clean_reply, speaker
                cprint(speaker("assistant"))
                result = clean_reply(result)
            _print_answer(result)
        else:
            cprint(f"  {C.RED}Unknown agent: {agent_name}{C.RESET}")

    return None


def _cmd_auth(st: "ReplState") -> str | None:
    """/auth"""
    result = _list_auth()
    _print_answer(result)

    return None


def _cmd_apikey(st: "ReplState") -> str | None:
    """/apikey"""
    if not st.arg or ":" not in st.arg:
        cprint(f"  {C.DIM}Usage: /apikey <name>:<key>{C.RESET}")
    else:
        name, key = st.arg.split(":", 1)
        _add_api_key(name.strip(), key.strip())
        cprint(f"  {C.GREEN}API key stored for {name.strip()}{C.RESET}")

    return None


def _cmd_ratelimit(st: "ReplState") -> str | None:
    """/ratelimit"""
    if not hasattr(st.agent, "rate_limiter"):
        st.agent.rate_limiter = RateLimiter()
    cprint(f"  {C.CYAN}Rate Limiter:{C.RESET}")
    cprint(f"    Max per minute: {st.agent.rate_limiter.max_per_minute}")
    cprint(f"    Remaining: {st.agent.rate_limiter.remaining()}")

    return None


def _cmd_validate(st: "ReplState") -> str | None:
    """/validate"""
    if not st.arg:
        cprint(f"  {C.DIM}Usage: /validate <string>{C.RESET}")
    else:
        valid, msg = _validate_input(st.arg)
        if valid:
            cprint(f"  {C.GREEN}✓ Valid input{C.RESET}")
        else:
            cprint(f"  {C.RED}✗ Invalid: {msg}{C.RESET}")

    return None


def _cmd_db(st: "ReplState") -> str | None:
    """/db"""
    if not st.arg:
        tasks = st.taskdb.list_tasks(5)
        cprint(f"  {C.CYAN}Recent Tasks:{C.RESET}")
        for t in tasks:
            cprint(f"    [{t[3]}] {t[2][:60]}")
    elif st.arg == "stats":
        cprint(f"  {C.CYAN}Database Stats:{C.RESET}")
        cprint(f"    Tasks: {len(st.taskdb.list_tasks(100))}")

    return None


def _cmd_search(st: "ReplState") -> str | None:
    """/search"""
    if not st.arg:
        cprint(f"  {C.DIM}Usage: /search <query>{C.RESET}")
    else:
        tasks = st.taskdb.list_tasks(50)
        matches = [t for t in tasks if st.arg.lower() in t[2].lower()]
        if matches:
            cprint(f"  {C.CYAN}Found {len(matches)} tasks:{C.RESET}")
            for t in matches[:10]:
                cprint(f"    [{t[3]}] {t[2][:70]}")
        else:
            cprint(f"  {C.DIM}No tasks matching: {st.arg}{C.RESET}")

    return None


def _quick_tool(name: str, args: dict, yolo: bool) -> str:
    """Run one shared tool from a quick menu; never raises."""
    from jebat_cli_new.tool_bridge import execute_shared_tool

    try:
        return execute_shared_tool(name, args, yolo=yolo)
    except Exception as exc:  # the menu must not crash the REPL
        return f"{type(exc).__name__}: {exc}"


def _studio_help() -> None:
    cprint(f"  {C.NEON_CYAN}{C.BOLD}🎮 Game Studio quick menu{C.RESET}")
    rows = [
        ("/studio build <prompt> [out]",   "prompt → GameSpec → project → headless playtest (Phaser) or structural check (Godot)"),
        ("/studio spec <prompt>",          "compile a prompt to a validated GameSpec only"),
        ("/studio ideas <prompt>",         "N seeded game ideas to pick from"),
        ("/studio character <prompt>",     "seeded character spec"),
        ("/studio npc <prompt>",           "seeded NPC spec (ticks)"),
        ("/studio balance <prompt>",       "seeded progression simulation"),
        ("/studio audit <prompt>",         "design audit of a GameSpec (contrast, palette, rules)"),
        ("/studio godot <prompt> <out>",   "write a Godot project"),
        ("/studio export <dir> <out>",     "audit + hash + release archive"),
        ("/studio playtest <dir>",         "replay a built web project's logic.js headlessly"),
        ("/studio sprites|art <prompt> [out]", "art bible + per-entity sprite PNGs + sprite sheet HTML"),
        ("/studio tools",                  "list the game_* shared tools"),
    ]
    for cmd, desc in rows:
        cprint(f"    {C.NEON_CYAN}{cmd:34s}{C.RESET} {C.TEXT_DIM}{desc}{C.RESET}")
    cprint(f"  {C.DIM}Also: game_build, game_spec, game_character, game_npc, game_balance, game_design_audit, game_playtest tools{C.RESET}")
    cprint(f"  {C.DIM}Engines: phaser (default) · godot   ·   prompt to project is deterministic — same prompt, same output{C.RESET}")


def _cmd_studio(st: "ReplState") -> str | None:
    """/studio [build|spec|ideas|character|npc|balance|audit|godot|export|playtest|tools] ... — game dev tooling."""
    arg = (st.arg or "").strip()
    parts = arg.split(None, 1)
    verb = parts[0].lower() if parts else ""
    rest = parts[1].strip() if len(parts) > 1 else ""

    def need(text: str, usage: str) -> bool:
        if text:
            return True
        cprint(f"  {C.YELLOW}Usage: /studio {usage}{C.RESET}")
        return False

    if verb == "tools":
        from jebat_cli_new.tool_bridge import shared_tool_definitions

        rows = [d for d in shared_tool_definitions() if d["name"].startswith("game_")]
        for row in rows:
            cprint(f"  {C.NEON_CYAN}{row['name']:24s}{C.RESET} {C.DIM}{row['description']}{C.RESET}")
        if not rows:
            cprint(f"  {C.DIM}No game_* tools loaded.{C.RESET}")
        return None
    if verb == "build":
        if not need(rest, "build <prompt> [out_dir]"):
            return None
        prompt, _, out_dir = rest.rpartition(" ") if " " in rest else (rest, "", "")
        if not out_dir or " " in out_dir or out_dir.startswith("-"):
            prompt, out_dir = rest, "game-out"
        cprint(f"  {C.CYAN}🎮 building GameSpec → project → playtest{C.RESET}")
        _print_answer(_quick_tool("game_build", {"prompt": prompt, "out_dir": out_dir}, st.agent.yolo))
        return None
    if verb == "spec":
        if not need(rest, "spec <prompt>"):
            return None
        _print_answer(_quick_tool("game_spec", {"prompt": rest}, st.agent.yolo))
        return None
    if verb == "ideas":
        if not need(rest, "ideas <prompt>"):
            return None
        try:
            from jebat.features.game_studio.ideation import ideas

            for i, idea in enumerate(ideas(rest, n=5), 1):
                cprint(f"  {C.NEON_CYAN}{i}.{C.RESET} {getattr(idea, 'title', idea)} — {getattr(idea, 'hook', '')}")
        except Exception as exc:
            cprint(f"  {C.RED}{type(exc).__name__}: {exc}{C.RESET}")
        return None
    if verb == "character":
        if not need(rest, "character <prompt>"):
            return None
        _print_answer(_quick_tool("game_character", {"prompt": rest}, st.agent.yolo))
        return None
    if verb == "npc":
        if not need(rest, "npc <prompt>"):
            return None
        _print_answer(_quick_tool("game_npc", {"prompt": rest}, st.agent.yolo))
        return None
    if verb == "balance":
        if not need(rest, "balance <prompt>"):
            return None
        _print_answer(_quick_tool("game_balance", {"prompt": rest}, st.agent.yolo))
        return None
    if verb == "audit":
        if not need(rest, "audit <prompt>"):
            return None
        _print_answer(_quick_tool("game_design_audit", {"prompt": rest}, st.agent.yolo))
        return None
    if verb in ("art", "sprites"):
        if not need(rest, "art|sprites <prompt> [out_dir]"):
            return None
        prompt, out_dir = rest, ""
        head, sep, tail = rest.rpartition(" ")
        if sep and (" " not in tail and not tail.endswith((".py",)) and any(c in tail for c in ("-","/"))) :
            prompt, out_dir = head, tail
        # A bare last token like "shooter" is part of the prompt; an explicit
        # path-looking token is the output directory.
        try:
            from jebat.features.game_studio.art import sprite_sheet, style_bible
            from jebat.features.game_studio.image_gen import entity_sprites
            from jebat.features.game_studio.spec import compile_spec
            import base64
            from pathlib import Path as _Path

            spec = compile_spec(prompt, engine="phaser")
            sb = style_bible(spec)
            dest = _Path(out_dir) if out_dir else _Path("game-art")
            dest.mkdir(parents=True, exist_ok=True)
            manifest = entity_sprites(spec, sprite_dir=str(dest))
            written = 0
            for e in manifest.entities:
                (dest / f"{e.entity_id}.{e.kind}.png").write_bytes(e.png)
                written += 1
            (dest / "sprite-sheet.html").write_text(
                sprite_sheet(spec), encoding="utf-8"
            )
            cprint(f"  {C.GREEN}✓{C.RESET} art bible: {sb.direction}")
            cprint(f"  {C.DIM}palette: {', '.join(sb.palette)}{C.RESET}")
            cprint(f"  {C.DIM}contrast: {sb.contrast}{C.RESET}")
            cprint(f"  {C.GREEN}✓{C.RESET} {written} sprite PNGs + sprite-sheet.html → {dest}/")
        except Exception as exc:
            cprint(f"  {C.RED}{type(exc).__name__}: {exc}{C.RESET}")
        return None
    if verb in ("godot", "export", "playtest"):
        if not need(rest, f"{verb} {('<prompt> <out_dir>' if verb == 'godot' else '<dir> [out_dir]')}"):
            return None
        if verb == "playtest":
            _print_answer(_quick_tool("game_playtest", {"out_dir": rest}, st.agent.yolo))
            return None
        if verb == "godot":
            prompt, _, out_dir = rest.rpartition(" ") if " " in rest else (rest, "", "")
            if not out_dir or " " in out_dir:
                prompt, out_dir = rest, "godot-out"
            try:
                from jebat.features.game_studio.godot import build_godot_project, write_godot_project
                from jebat.features.game_studio.spec import compile_spec

                spec = compile_spec(prompt, engine="godot")
                path = write_godot_project(spec, out_dir)
                cprint(f"  {C.GREEN}✓{C.RESET} Godot project → {path}")
            except Exception as exc:
                cprint(f"  {C.RED}{type(exc).__name__}: {exc}{C.RESET}")
            return None
        # export <dir> <out_dir>: audit + hash + release archive
        src, _, out = rest.rpartition(" ") if " " in rest else (rest, "", "")
        if not out:
            src, out = rest, "dist"
        try:
            from jebat.features.game_studio.export import export_project
            from jebat.features.game_studio.spec import compile_spec

            spec = compile_spec(src or "export")
            release = export_project(spec, src, out)
            cprint(f"  {C.GREEN}✓{C.RESET} release: {getattr(release, 'path', release)}")
            cprint(f"  {C.DIM}files: {len(getattr(release, 'files', []) or [])}{C.RESET}")
        except Exception as exc:
            cprint(f"  {C.RED}{type(exc).__name__}: {exc}{C.RESET}")
        return None
    _studio_help()
    return None


def _cyber_pending() -> None:
    """Show the pentest approval queue (confirm-gated calls waiting for a human)."""
    try:
        from jebat.features.pentest.approvals import ApprovalQueue, default_path

        q = ApprovalQueue(default_path())
        rows = q.pending()
    except Exception as exc:
        cprint(f"  {C.DIM}pending approvals unavailable: {type(exc).__name__}: {exc}{C.RESET}")
        return
    if not rows:
        cprint(f"  {C.DIM}no pending cybersecurity approvals.{C.RESET}")
        return
    for r in rows:
        cprint(
            f"  {C.NEON_CYAN}{r.get('id','')}{C.RESET}  {r.get('action','')} "
            f"{C.DIM}{r.get('target','')}{C.RESET}"
        )
    cprint(f"  {C.DIM}{len(rows)} pending — approve/deny in the WebUI approvals page or the pentest approval route.{C.RESET}")


def _cmd_cyber(st: "ReplState") -> str | None:
    """/cyber [scan|orchestrate|subs|dns|headers|ssl|cve|secrets|sbom|shodan|breach] <target> — cybersecurity toolkit."""
    arg = (st.arg or "").strip()
    parts = arg.split(None, 1)
    verb = parts[0].lower() if parts else ""
    rest = parts[1].strip() if len(parts) > 1 else ""
    map_args = {
        "scan": ("pentest_scan", {"target": rest}),
        "orchestrate": ("pentest_orchestrate", {"target": rest}),
        "subs": ("pentest_subdomain_enum", {"domain": rest}),
        "dns": ("pentest_dns_recon", {"domain": rest}),
        "headers": ("pentest_header_check", {"url": rest}),
        "ssl": ("pentest_ssl_check", {"domain": rest}),
        "cve": ("pentest_cve_search", {"keyword": rest}),
        "secrets": ("pentest_secrets", {"path": rest or "."}),
        "sbom": ("pentest_sbom_vulns", {"path": rest or "."}),
        "shodan": ("pentest_shodan", {"ip": rest}),
        "breach": ("pentest_breach_check", {"email": rest}),
    }
    if verb in ("pend", "pending", "queue"):
        _cyber_pending()
        return None
    if verb in map_args:
        tool, args = map_args[verb]
        if not rest and verb not in ("secrets", "sbom"):
            cprint(f"  {C.YELLOW}Usage: /cyber {verb} <target>{C.RESET}")
            return None
        cprint(f"  {C.RED}🛡️ cyber {verb}{C.RESET} {rest[:60]}")
        _print_answer(_quick_tool(tool, args, st.agent.yolo))
        return None
    cprint(f"  {C.RED}{C.BOLD}🛡️ Cybersecurity quick menu{C.RESET}")
    rows = [
        ("/cyber scan <target>",        "pentest_scan — assess a target (confirm-gated)"),
        ("/cyber orchestrate <target>", "pentest_orchestrate — full assessment pipeline"),
        ("/cyber subs <domain>",        "subdomain enumeration"),
        ("/cyber dns <domain>",         "DNS reconnaissance"),
        ("/cyber headers <url>",        "HTTP header security check"),
        ("/cyber ssl <domain>",         "TLS/SSL certificate check"),
        ("/cyber cve <keyword>",        "CVE search"),
        ("/cyber secrets [path]",       "scan a tree for committed secrets"),
        ("/cyber sbom [path]",          "dependency/SBOM vulnerability scan"),
        ("/cyber shodan <ip>",          "Shodan host lookup"),
        ("/cyber breach <email>",       "breach lookup"),
        ("/cyber pend",                 "pending confirm-gated cybersecurity approvals"),
    ]
    for cmd, desc in rows:
        cprint(f"    {C.NEON_CYAN}{cmd:30s}{C.RESET} {C.TEXT_DIM}{desc}{C.RESET}")
    cprint(f"  {C.DIM}Offline checks: /scan <path> · /audit [path] · /ports [host] · /pentest checklist{C.RESET}")
    return None


def _cmd_menu(st: "ReplState") -> str | None:
    """/menu — one quick menu for studio, cyber, swarm, memory and session."""
    sections = [
        ("Game dev tooling", ["/studio build <prompt>", "/studio spec <prompt>", "/studio ideas <prompt>", "/studio godot <prompt> <out>", "/studio export <dir>", "/studio playtest <dir>", "/studio tools"]),
        ("Cybersecurity",    ["/cyber", "/cyber scan <target>", "/cyber subs <domain>", "/cyber cve <keyword>", "/cyber secrets", "/scan <path>", "/audit [path]", "/ports [host]"]),
        ("Agents & Swarm",   ["/agent", "/agent new", "/swarm <task> --budget 50k", "/swarm board", "/stop [id]", "/delegate <agent>:<task>"]),
        ("Context & Memory", ["/context", "/compact [focus]", "/remember <fact>", "/memory", "/recall <query>"]),
        ("Session & Tools",  ["/tool call <name> --args '{...}'", "/tool list", "/checkpoint", "/rollback", "/export-md", "/sessions"]),
        ("Workspace",        ["/changes", "/timeline", "/pulse", "/mimpi-recall", "/pendekar", "/pencak-live", "/search"]),
        ("More",             ["/help — full command list", "/status", "/pentest — checklist"]),
    ]
    live = st.status_state.get("live")
    if live:
        if live.reader.busy.get("panel"):
            live.menu = sections
            live.open_view = "menu"
        else:
            from jebat_cli_new.command_palette import pick_from_list
            from jebat_cli_new.inspectors import menu_items
            choices = [(item.value, f"{item.section:19}  {item.label}") for item in menu_items(sections)]
            live.draft = pick_from_list(choices, title="Quick menu") or ""
        return
    cprint(f"  {C.NEON_CYAN}{C.BOLD}Quick menu{C.RESET}")
    for title, rows in sections:
        cprint(f"  {C.NEON_PURPLE}{C.BOLD}{title}{C.RESET}")
        for cmd in rows:
            cprint(f"    {C.NEON_CYAN}{cmd}{C.RESET}")
    return None


def _cmd_pentest(st: "ReplState") -> str | None:
    """/pentest"""
    cprint(f"  {C.RED}🏴 Penetration Testing Checklist:{C.RESET}")
    checklist = [
        "1. RECON — Enumerate subdomains, ports, services",
        "2. SCANNING — Vulnerability scan (nuclei, nikto)",
        "3. ENUMERATION — Directory brute, parameter fuzzing",
        "4. EXPLOITATION — Test for SQLi, XSS, SSRF, RCE",
        "5. PRIVILEGE ESCALATION — Lateral movement",
        "6. POST-EXPLOIT — Data exfil, persistence",
        "7. REPORT — Document findings, CVSS scores",
        "",
        "Tools: nmap, nuclei, nikto, sqlmap, ffuf, gobuster, metasploit",
        "Use /scan for code, /ports for network, /audit for deps",
    ]
    _print_answer("\n".join(checklist))

    return None


def _cmd_export_md(st: "ReplState") -> str | None:
    """/export-md"""
    md_lines = ["# JEBAT Chat Export\n"]
    for m in st.agent.messages:
        if m.role == "user":
            md_lines.append(f"## User\n{m.content}\n")
        elif m.role == "assistant":
            md_lines.append(f"## JEBAT\n{m.content}\n")
    out = _JEBAT_HOME / f"jebat_chat_{int(time.time())}.md"
    out.write_text("\n".join(md_lines), encoding="utf-8")
    cprint(f"  {C.GREEN}Exported:{C.RESET} {out}")

    return None


def _session_panel(agent, skills, model=""):
    from jebat_cli_new import mcp_bridge
    from jebat_cli_new.theme import SessionPanel

    try:
        servers = [
            server["name"] if server["enabled"] else f"(disabled) {server['name']}"
            for server in mcp_bridge.list_servers()
        ]
    except (mcp_bridge.MCPBridgeError, AttributeError, TypeError, ValueError):
        servers = None
    loaded = []
    chars = len(agent._tools_prompt())
    for name, body in skills.context_skills(agent.active_skill_names):
        loaded.append(name)
        chars += len(name) + len(body) + len('<skill name="">\n\n</skill>\n\n')
    if loaded:
        chars += len("## Active skills\n")
    chars += sum(len(item["content"]) for item in agent._prompt_history())
    mcp = agent.console_mcp
    if mcp and servers and mcp.name in servers:
        servers.remove(mcp.name)
        servers.insert(0, mcp.name)
    return SessionPanel(VERSION, servers, loaded, chars // 4, _context_window(model), mcp=mcp)


def _cmd_banner(st: "ReplState") -> str | None:
    """/banner"""
    from jebat_cli_new import jebat as _j

    style = st.arg.strip().lower()
    if style in ("auto", "pixel", "compact", "art", "card", "plain", "none"):
        _j._BANNER_STYLE = style
    elif style:
        cprint(f"  {C.DIM}Usage: /banner [auto|pixel|compact|art|card|plain|none]{C.RESET}")
        return None
    if CHROME_IS_TTY and sys.stdin.isatty() and _j._BANNER_STYLE in ("auto", "pixel"):
        if st.agent.messages:
            size = os.get_terminal_size()
            print(_session_panel(st.agent, st.skills).welcome(size.columns, size.lines, compact=True))
    else:
        _banner_for(registry=st.registry)

    return None


def _cmd_version(st: "ReplState") -> str | None:
    """/version"""
    cprint(f"  JEBAT v{VERSION}")

    return None


def _cmd_skills(st: "ReplState") -> str | None:
    """/skills"""
    skill_list = st.skills.list_skills()
    if not skill_list:
        cprint(f"  {C.DIM}No skills available.{C.RESET}")
        return None
    from jebat_cli_new.command_palette import pick_from_list

    loaded = {name for name, _ in st.skills.context_skills(st.agent.active_skill_names)}
    chosen = pick_from_list(
        [(name, f"{name}  ·  {'loaded' if name in loaded else source}") for name, source in skill_list],
        title="Load a skill",
    )
    if chosen:
        st.arg = chosen
        _cmd_skill(st)

    return None


def _cmd_skin(st: "ReplState") -> str | None:
    """/skin /themes"""
    from jebat_cli_new import theme as _theme

    name = st.arg.strip().lower()
    if not name:
        from jebat_cli_new.command_palette import pick_from_list

        cprint(f"  Active: {C.CYAN}{_theme.active_theme()}{C.RESET}")
        name = pick_from_list([(n, n) for n in _theme.theme_names()],
                              title="Select a theme") or ""
        if not name:
            return None
    if not _theme.set_theme(name):
        cprint(f"  {C.RED}Unknown theme: {st.arg}{C.RESET}")
        cprint(f"  {C.DIM}Available: {', '.join(_theme.theme_names())}{C.RESET}")
        return None
    # Live preview of every role, rendered with the newly active theme.
    t = _theme.theme
    cprint(f"  Theme: {t.accent}{name}{C.RESET}")
    cprint(f"  {t.text}text{C.RESET} {t.muted}muted{C.RESET} {t.faint}faint{C.RESET} "
           f"{t.accent}accent{C.RESET} {t.interactive}interactive{C.RESET}")
    cprint(f"  {t.success}success{C.RESET} {t.warning}warning{C.RESET} "
           f"{t.error}error{C.RESET} {t.info}info{C.RESET} {t.border}border{C.RESET}")
    cprint(f"  {t.diff_add}+added{C.RESET} {t.diff_del}-removed{C.RESET} {t.diff_ctx} context{C.RESET}")

    return None


def _cmd_themes(st: "ReplState") -> str | None:
    """/themes"""
    return _cmd_skin(st)


def _cmd_agents(st: "ReplState") -> None:
    live = st.status_state.get("live")
    key = "-".join(st.arg.lower().split())
    if not live:
        panel("Available agents", "\n".join(f"  {k}  {p['desc']}" for k, p in AGENT_PROFILES.items()))
        cprint("  Open an interactive session to switch or create chat agents.")
        return
    agents = live.chat_agents
    if key == "list":
        for slug, spec in agents.profiles.items():
            marker = " (active)" if slug == agents.current else ""
            cprint(f"  {slug}{marker}  {spec.description}")
        return
    if key in ("", "new", "create"):
        from jebat_cli_new.agent_picker import choose_agent
        key = choose_agent(agents, create=bool(key))
        if not key:
            return
    if key not in agents.profiles:
        cprint("  Unknown agent. Press F4 to choose an agent.")
        return
    agents.select(key)
    live.workspace.record("Agent", agents.label)


def _cmd_details(st: "ReplState") -> str | None:
    """/details"""
    from jebat_cli_new import jebat as _j

    mode = st.arg.strip().lower() or ("preview" if _j._CARD_MODE == "full" else "full")
    if mode not in ("preview", "full", "compact"):
        cprint("  Usage: /details preview | full | compact")
        return
    _j._CARD_MODE = mode
    if live := st.status_state.get("live"):
        live.card_mode = mode
        if warning := live.save_display():
            cprint(warning)
    cprint(f"  New tool cards: {C.CYAN}{mode}{C.RESET}")

    return None


def _cmd_editor(st: "ReplState") -> str | None:
    """/editor"""
    text = _editor_input()
    if not text:
        return None
    # Fall through to regular prompt processing: hand the text back to the
    # REPL loop, which runs it as a prompt.
    st.prompt = text
    return "fallthrough"


def _cmd_fork(st: "ReplState") -> str | None:
    """/fork"""
    if st.agent.messages:
        cfg = st.registry.get_active()
        try:
            fork_path = _fork_session(st.agent.messages, cfg.model if cfg else '')
        except OSError as exc:
            cprint(f"  Could not fork: {exc}")
            return
        st.agent.messages = list(st.agent.messages)
        cprint(f"  {C.GREEN}✓{C.RESET} Fork started. Return to the original with /resume {Path(fork_path).stem}")
        live = st.status_state.get('live')
        if live:
            live.workspace.record('Fork', Path(fork_path).stem)
            live.save()
    else:
        cprint(f"  {C.DIM}No conversation to fork.{C.RESET}")

    return None


def _cmd_continue(st: "ReplState") -> str | None:
    """/continue"""
    sessions = _session_files()
    if st.arg:
        loaded = _load_session_by_id(st.arg)
        if loaded:
            st.agent.messages = loaded
            cprint(f"  {C.GREEN}✓{C.RESET} Loaded {len(loaded)} messages from session matching '{st.arg}'")
        else:
            cprint(f"  {C.RED}✗{C.RESET} No session matching '{st.arg}'")
    elif sessions:
        latest = sessions[0]
        loaded = _load_session_by_id(latest.stem)
        if loaded:
            st.agent.messages = loaded
            cprint(f"  {C.GREEN}✓{C.RESET} Continued from {latest.name} ({len(loaded)} messages)")
        else:
            cprint(f"  {C.DIM}Could not load latest session.{C.RESET}")
    else:
        cprint(f"  {C.DIM}No saved sessions found.{C.RESET}")

    return None


def _cmd_resume(st: "ReplState") -> str | None:
    """/resume"""
    from jebat_cli_new.resume import _age_label, _sessions, load_by_id

    arg = st.arg.strip()
    if not arg:
        sessions = _sessions()
        if not sessions:
            cprint(f"  {C.DIM}No saved sessions found.{C.RESET}")
            return None
        from jebat_cli_new.command_palette import pick_from_list

        arg = pick_from_list(
            [(s["name"], f"{s['scope']} · {_age_label(s['age_s']):>7} · {s['turns']:>3} messages · {s['preview']}")
             for s in sessions],
            title="Resume a session") or ""
        if not arg:
            return None
    picked = load_by_id(arg)
    if picked:
        path, saved = picked
        from jebat_cli_new.resume import model_of

        st.agent.messages = [
            AgentMessage(role=message["role"], content=message.get("content", ""))
            for message in saved
        ]
        # Come back on the model the session ran with, when it recorded one.
        model = model_of(path)
        active = st.registry.get_active()
        if model and active and active.model != model:
            active.model = model
            st.registry.save()
            cprint(f"  {C.DIM}Model restored: {model}{C.RESET}")
        cprint(f"  {C.GREEN}✓{C.RESET} Resumed {path.name} ({len(saved)} messages)")

    return None


def _cmd_checkpoint(st: "ReplState") -> str | None:
    """/checkpoint"""
    sealed = st.checkpointer.commit() if st.checkpointer else None
    current = st.checkpointer.current if st.checkpointer else None
    if sealed:
        if live := st.status_state.get("live"):
            live.workspace.record("Checkpoint", sealed.name)
            live.save(live.recovery.pending)
        cprint(f"  {C.GREEN}✓{C.RESET} Checkpoint sealed: {C.DIM}{sealed.name}{C.RESET}")
    elif current and current.entries:
        cprint(f"  {C.CYAN}Checkpoint in progress:{C.RESET} {len(current.entries)} file(s) captured")
    else:
        cprint(f"  {C.DIM}No file edits since the last checkpoint.{C.RESET}")

    return None


def _cmd_rollback(st: "ReplState") -> str | None:
    """/rollback"""
    if not st.checkpointer:
        cprint(f"  {C.DIM}Rollback is unavailable in this session.{C.RESET}")
    else:
        out = st.checkpointer.rollback(st.arg.strip() or None)
        if out.get("error"):
            cprint(f"  {C.RED}✗{C.RESET} {out['error']}")
            if out.get("available"):
                cprint(f"  {C.DIM}Available: {', '.join(out['available'])}{C.RESET}")
        else:
            cprint(f"  {C.GREEN}✓{C.RESET} Rolled back {out['checkpoint']}: "
                   f"{out['restored']} restored, {out['deleted']} deleted")
            for err in out.get("errors", []):
                cprint(f"  {C.RED}  {err}{C.RESET}")

    return None


def _cmd_ghost(st: "ReplState") -> str | None:
    """/ghost"""
    if st.arg.lower() in ("on", "off"):
        st.agent.ghost_mode = st.arg.lower() == "on"
    else:
        st.agent.ghost_mode = not st.agent.ghost_mode
    state = "ON" if st.agent.ghost_mode else "OFF"
    cprint(f"  Ghost mode: {C.CYAN}{state}{C.RESET} {C.DIM}(silent tool output){C.RESET}")

    return None


def _cmd_thinking(st: "ReplState") -> str | None:
    """/thinking"""
    st.show_thinking = not st.show_thinking
    state = "ON" if st.show_thinking else "OFF"
    cprint(f"  Thinking visibility: {C.CYAN}{state}{C.RESET}")

    return None


def _cmd_cost(st: "ReplState") -> str | None:
    """/cost"""
    if not st.arg:
        live = st.status_state.get('live')
        if live:
            for row in live.usage.rows():
                cprint('  ' + row)
        else:
            cprint('  Usage: /cost <model> <tokens>')
    else:
        parts = st.arg.split()
        model = parts[0] if len(parts) > 0 else "unknown"
        tokens = int(parts[1]) if len(parts) > 1 else 1000
        cost = estimate_cost(model, tokens)
        cprint(f"  {C.GREEN}Estimated cost for {model} ({tokens:,} tokens): {format_cost(cost)}{C.RESET}")

    return None


def _cmd_unknown(st: "ReplState") -> str | None:
    """anything unrecognized"""
    cprint(f"  {C.RED}Unknown command: {st.cmd}{C.RESET}")
    _show_matches(st.cmd)

    return None



_DISPATCH = {
    '/': _cmd_palette,
    '/advisor': _cmd_advisor,
    '/agentdb': _cmd_agentdb,
    '/autoskill': _cmd_live,
    '/timeline': _cmd_live,
    '/sources': _cmd_live,
    '/autofold': _cmd_live,
    '/review': _cmd_live,
    '/shortcuts': _cmd_live,
    '/queue': _cmd_live,
    '/rewind': _cmd_live,
    '/favorites': _cmd_live,
    '/report': _cmd_live,
    '/decision': _cmd_live,
    '/undo-edit': _cmd_live,
    '/focus': _cmd_live,
    '/pin': _cmd_live,
    '/handoff': _cmd_live,
    '/failure': _cmd_live,
    '/retry': _cmd_live,
    '/rounds': _cmd_live,
    '/more': _cmd_live,
    '/recover': _cmd_live,
    '/changes': _cmd_live,
    '/pulse': _cmd_live,
    '/mimpi-recall': _cmd_live,
    '/pendekar': _cmd_live,
    '/pencak-live': _cmd_live,
    '/search': _cmd_live,
    '/autoswarm': _cmd_live,
    '/todo': _cmd_live,
    '/motion': _cmd_live,
    '/onboard': _cmd_live,
    '/unfinished': _cmd_live,
    '/agent': _cmd_agents,
    '/agents': _cmd_agents,
    '/apikey': _cmd_apikey,
    '/audit': _cmd_audit,
    '/auth': _cmd_auth,
    '/banner': _cmd_banner,
    '/brainstorm': _cmd_brainstorm,
    '/checkpoint': _cmd_checkpoint,
    '/clear': _cmd_clear,
    '/commit': _cmd_commit,
    '/compact': _cmd_compact,
    '/continue': _cmd_continue,
    '/cost': _cmd_cost,
    '/context': _cmd_context,
    '/ctx': _cmd_ctx,
    '/db': _cmd_db,
    '/delegate': _cmd_delegate,
    '/details': _cmd_details,
    '/detect': _cmd_detect,
    '/diff': _cmd_diff,
    '/dream': _cmd_dream,
    '/editor': _cmd_editor,
    '/exit': _cmd_exit,
    '/export': _cmd_export,
    '/export-md': _cmd_export_md,
    '/fork': _cmd_fork,
    '/ghost': _cmd_ghost,
    '/health': _cmd_health,
    '/help': _cmd_help,
    '/history': _cmd_history,
    '/load-jebat': _cmd_load_jebat,
    '/update': _cmd_update,
    '/changelog': _cmd_changelog,
    '/mem': _cmd_mem,
    '/mem+': _cmd_mem_plus,
    '/name': _cmd_name,
    '/secret': _cmd_secret,
    '/find': _cmd_find,
    '/memory': _cmd_memory,
    '/memory+': _cmd_memory_plus,
    '/mimpi': _cmd_dream,
    '/mode': _cmd_mode,
    '/model': _cmd_model,
    '/pentest': _cmd_pentest,
    '/studio': _cmd_studio,
    '/cyber': _cmd_cyber,
    '/menu': _cmd_menu,
    '/ping': _cmd_ping,
    '/plan': _cmd_plan,
    '/ports': _cmd_ports,
    '/provider': _cmd_provider,
    '/providers': _cmd_providers,
    '/q': _cmd_exit,
    '/quit': _cmd_exit,
    '/ratelimit': _cmd_ratelimit,
    '/recall': _cmd_recall,
    '/remember': _cmd_remember,
    '/resume': _cmd_resume,
    '/rollback': _cmd_rollback,
    '/undo': _cmd_rollback,
    '/scaffold': _cmd_scaffold,
    '/scan': _cmd_scan,
    '/search': _cmd_search,
    '/session': _cmd_session,
    '/sessions': _cmd_sessions,
    '/skill': _cmd_skill,
    '/skills': _cmd_skills,
    '/unskill': _cmd_unskill,
    '/mcp': _cmd_mcp,
    '/skin': _cmd_skin,
    '/themes': _cmd_themes,
    '/status': _cmd_status,
    '/stop': _cmd_stop,
    '/swarm': _cmd_swarm,
    '/task': _cmd_task,
    '/tasks': _cmd_tasks,
    '/think': _cmd_think,
    '/thinking': _cmd_thinking,
    '/tool': _cmd_tool,
    '/tools': _cmd_tool,
    '/validate': _cmd_validate,
    '/verbose': _cmd_verbose,
    '/version': _cmd_version,
    '/yolo': _cmd_yolo,
}


def _dispatch_command(st: ReplState) -> str | None:
    """Run the handler for st.cmd (unknown commands get _cmd_unknown).

    The chain's first branch is the exit command, so it is tried first:
    the remaining commands are its `elif`s and were never reachable from
    the table alone.
    """
    _bind()  # handlers use the helper names (cprint, C, ...) directly
    if cprint is None or C is None:
        raise RuntimeError(
            "repl_console is not bound: import jebat_cli_new.jebat first "
            "(it seeds the helper names at the end of its import)")
    if st.cmd in ("/exit", "/quit", "/q"):
        return _cmd_exit(st)
    return _DISPATCH.get(st.cmd, _cmd_unknown)(st)


def _context_window(model: str) -> int:
    """The model's context window from the catalog, or 0 when unknown.

    MODEL_CATALOG rows are (id, name, ctx, max_out, in_cost, out_cost, caps).
    Returning 0 rather than a guess keeps the footer honest: no percentage
    is better than a wrong one.
    """
    from jebat_cli_new import jebat as _j

    wanted = (model or "").strip().lower()
    for rows in _j.MODEL_CATALOG.values():
        for row in rows:
            if str(row[0]).lower() == wanted:
                try:
                    return int(row[2])
                except (IndexError, TypeError, ValueError):
                    return 0
    return 0


def _short_model(model: str, width: int = 28) -> str:
    """Shorten a model id for the prompt line.

    `nvidia/nemotron-3-ultra-550b-a55b` is long enough to wrap the prompt on
    a narrow terminal; keep the vendor and the tail of the name, which is
    the part that identifies the model.
    """
    if not model or len(model) <= width:
        return model or "?"
    head, _, tail = model.partition("/")
    if tail and len(head) + 3 + len(tail) > width:
        keep = width - len(head) - 6
        return f"{head}/…{tail[-keep:]}" if keep > 4 else model[-width:]
    return model[-width:]


def _review_plan(agent, prompt: str) -> str | None:
    """Ask for a plan, show it, then approve/edit/cancel.

    Returns the prompt to run (the original task plus the approved plan),
    or None when the user cancels or the edit starts empty.
    """
    cprint(f"  {C.DIM}Planning…{C.RESET}")
    try:
        plan = agent.chat(
            "Write a short numbered implementation plan for this task. "
            "No code, no preamble, only the plan.\n\nTASK:\n" + prompt)
    except Exception as exc:  # noqa: BLE001 - a failed plan is not a failed task
        cprint(f"  {C.YELLOW}Planning failed ({exc}); running the task directly.{C.RESET}")
        return prompt
    cprint(f"\n  {C.NEON_PURPLE}{C.BOLD}Plan:{C.RESET}")
    for line in (plan or "").strip().splitlines():
        cprint(f"    {line}")
    try:
        choice = input(f"  {C.DIM}[Enter] approve · e edit · n cancel:{C.RESET} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if choice in ("n", "no", "cancel"):
        cprint(f"  {C.DIM}Cancelled.{C.RESET}")
        return None
    if choice in ("e", "edit"):
        edited = _editor_input(prefill=plan or "")
        if not edited.strip():
            cprint(f"  {C.DIM}Empty plan: cancelled.{C.RESET}")
            return None
        plan = edited
        cprint(f"\n  {C.NEON_PURPLE}{C.BOLD}Edited plan:{C.RESET}")
        for line in plan.splitlines():
            cprint(f"    {line}")
    return (f"{prompt}\n\nFollow this approved plan:\n{plan}")


def _arg_completers(registry) -> dict:
    """Per-command argument completion for the prompt.

    Only sources that are already in memory: the active provider's models
    (curated, no network) and the agent profiles. Completing `/model` with
    a live fetch would block the keystroke, so it isn't done.
    """
    from jebat_cli_new.load_jebat import changelog_topics

    def models():
        cfg = registry.get_active()
        if not cfg:
            return []
        rows = _get_models_for_provider(cfg.kind)
        return [r[0] for r in rows] + ["list"]

    def themes():
        from jebat_cli_new import theme as _theme

        return _theme.theme_names()

    return {
        "/model": models,
        "/changelog": lambda: ["all", *changelog_topics()],
        "/autoskill": lambda: ["on", "ask", "off"],
        "/autoswarm": lambda: ["ask", "on", "off", "--max", "--budget"],
        "/swarm": lambda: ["board", "results", "stop"],
        "/todo": lambda: ["add", "start", "done", "reopen"],
        "/motion": lambda: ["off", "on"],
        "/autofold": lambda: ["on", "off"],
        "/rounds": lambda: ["60", "120", "200", "500"],
        "/secret": lambda: ["set", "list", "show", "delete"],
        "/name": lambda: ["--clear"],
        "/pin": lambda: ["--remove", "--clear"],
        "/focus": lambda: ["on", "off"],
        "/details": lambda: ["preview", "full", "compact"],
        "/update": lambda: ["check"],
        "/mcp": lambda: ["check", "list"],
        "/delegate": lambda: sorted(AGENT_PROFILES),
        "/themes": themes,
        "/skin": themes,
        "/banner": lambda: ["auto", "pixel", "compact", "art", "card", "plain", "none"],
        "/tool": lambda: ["list", "log", "open"],
        "/tools": lambda: ["list", "log", "open"],
    }


class _TurnReader:
    """Own stdin during inference only. Tool approvals need it back before they run."""

    def __init__(self, busy):
        self.busy = busy
        self.thread = None

    def start(self, msg, topic=""):
        import threading

        self.busy.update(busy=True, preview="")
        if self.busy["activity"].running:
            self.thread = threading.Timer(.12, self._read)
        else:
            self.thread = threading.Thread(target=self._read)
        self.thread.daemon = True
        self.thread.start()

    def run_command(self, name, arguments, invoke):
        from jebat_cli_new.tool_cards import TurnActivity

        activity = self.busy.get("activity")
        direct = not (activity and activity.running)
        if direct:
            panel = self.busy["panel"]
            activity = TurnActivity(panel, panel.live.motion if panel and panel.live else False, self.busy["transcript"])
            activity.begin_batch([{"tool": name, "args": arguments}])
            activity.start(arguments)
            self.busy.update(activity=activity, interrupt=False)
        self.start("Working", topic=name)
        try:
            return invoke()
        finally:
            try:
                self.stop()
            finally:
                if direct:
                    self.busy.pop("activity", None)

    def _read(self):
        from jebat_cli_new.command_palette import prompt_with_autocomplete

        busy = self.busy
        started = time.monotonic()

        def toolbar():
            queued = len(busy["queued"])
            elapsed = int(time.monotonic() - started)
            hint = f"{queued} queued" if queued else "Enter queue"
            return f"{busy['status']} · {elapsed}s · {hint} · Ctrl+C cancel"

        while busy["busy"]:
            try:
                text = prompt_with_autocomplete(
                    _all_commands(), prompt="  ❯ ",
                    status_bar=toolbar,
                    busy_flag=busy, queued_buffer=busy["queued"], panel=busy["panel"],
                    agent_label=busy["agent_label"],
                    initial=busy.get("draft", ""),
                    arg_completers=busy["completions"], transcript=busy["transcript"],
                )
            except (EOFError, KeyboardInterrupt):
                busy["interrupt"] = True
                return
            if busy["interrupt"]:
                if busy["busy"] and busy.get("signal_main") and os.name == "posix":
                    import signal
                    os.kill(os.getpid(), signal.SIGINT)
                return
            if text.strip():
                busy["queued"].append(text.strip())

    def stop(self):
        import threading

        self.busy["busy"] = False
        if isinstance(self.thread, threading.Timer):
            self.thread.cancel()
        self.thread.join()
        if self.busy["interrupt"]:
            raise KeyboardInterrupt


def _drain_queued(busy: dict, queued_prompt) -> Optional[str]:
    """After a turn ends, pull the next typed message back into the loop."""
    queued = busy.get("queued") or []
    if queued:
        return queued.pop(0)
    return queued_prompt


class _Transcript:
    """Mirror normal console output for the alternate screen, not terminal control traffic."""

    def __init__(self, stream, screen=None):
        self.stream = stream
        self.screen = screen
        self.lines = deque(maxlen=1000)
        self.live = None
        self.source_number = 0
        self.pending_hunk = None
        self.partial = ""
        self.paused = None
        self.unread = False

    def add_card(self, card):
        from jebat_cli_new.tool_cards import ToolCard, ToolGroup
        if self.paused is not None:
            self.unread = True
        if card.citations:
            card.citations = tuple(enumerate(card.citations, self.source_number + 1))
            self.source_number += len(card.citations)
        if card.preview and self.live and self.live.autofold and self.paused is None:
            recent = 0
            for previous in reversed(self.lines):
                if isinstance(previous, ToolCard) and previous.preview and previous.expanded:
                    recent += 1
                    if recent >= 4:
                        previous.expanded = previous.preview = previous.has_more = False
                        break
        last = self.lines[-1] if self.lines else None
        if not card.expanded and isinstance(last, (ToolCard, ToolGroup)) and not last.expanded and last.name == card.name:
            if isinstance(last, ToolGroup) and len(last.cards) < 50:
                last.cards.append(card)
                return
            if isinstance(last, ToolCard):
                self.lines[-1] = ToolGroup(card.name, [last, card])
                return
        self.lines.append(card)

    def answer(self, text, panel):
        from jebat_cli_new.chat_render import render_answer
        import shutil
        size = shutil.get_terminal_size()
        width = size.columns - panel.width(size.columns, size.lines)
        self.lines.extend(render_answer(text, width))
        if self.paused is not None:
            self.unread = True

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def write(self, text):
        written = len(text) if self.screen and self.screen.active else self.stream.write(text)
        if not text or "\r" in text or "\x00" in text:
            return written
        if self.paused is not None and text.strip():
            self.unread = True
        parts = (self.partial + text).split("\n")
        self.partial = parts.pop()[-8192:]
        for line in parts:
            self.lines.append(line[:8192])
        return written

    def reset(self, messages=()):
        self.lines.clear()
        self.pending_hunk = None
        self.paused = None
        self.unread = False
        self.partial = ""
        from jebat_cli_new.live_console import clean_reply, speaker
        from jebat_cli_new.preferred_name import read_name

        user_name = read_name() if messages else ""
        for message in messages[-20:]:
            if message.role in ("assistant", "user"):
                self.lines.append(speaker(message.role, user_name))
                text = clean_reply(message.content) if message.role == "assistant" else message.content
                self.lines.extend(text.splitlines())

    def research(self):
        from jebat_cli_new.tool_cards import ToolCard, ToolGroup
        for entry in reversed(self.lines):
            if isinstance(entry, ToolGroup):
                for card in reversed(entry.cards):
                    yield from card.citations
            elif isinstance(entry, ToolCard):
                yield from entry.citations

    def review_rows(self, item, width):
        from jebat_cli_new.work_display import ActionRow
        from jebat_cli_new.theme import _fit_label
        change = item.change_ref()
        if not change or change.accepted or self.live.workspace.changes.get(change.path) is not change:
            return
        for index, (span, _) in enumerate(change.hunks()):
            if item.preview and index == 3:
                item.has_more = True
                yield [('class:placeholder', _fit_label('  … click header for more hunks', width))]
                break
            target = (item, change, span)
            pending = self.pending_hunk == target
            label = f'  Hunk {index+1} · L{span[2]+1}'
            if width < 46:
                label = f' L{span[2]+1}'
            options = [('cancel', 'Cancel'), ('restore', 'Confirm reject')] if pending else [('keep', 'Keep'), ('reject', 'Reject')]
            row = [('class:action underline', label)]
            actions = {0: ('inspect', *target)}
            for op, text in options:
                actions[len(row)] = (op, *target)
                style = 'class:success' if op in ('keep', 'cancel') else 'class:failed'
                row.append((style + ' underline', '  ' + text))
            yield ActionRow(row, actions)

    def rows(self, width, focus=False):
        """Yield wrapped terminal rows so scrolling cannot skip a long paragraph."""
        from prompt_toolkit.formatted_text import ANSI, to_formatted_text
        from jebat_cli_new.tool_cards import ToolCard, ToolGroup

        def visible():
            for item in self.lines:
                if focus and isinstance(item, ToolGroup):
                    yield from (card for card in item.cards if not card.ok)
                    continue
                if focus and isinstance(item, ToolCard) and item.ok:
                    continue
                yield item
                if isinstance(item, ToolGroup) and item.expanded:
                    yield from item.cards

        width = max(1, width)
        for item in visible():
            if isinstance(item, ToolGroup):
                yield [("class:action bold", item.header(width))], item
                continue
            if isinstance(item, ToolCard):
                if item.expanded and self.live and item.narration:
                    from jebat_cli_new.theme import _fit_label
                    caption = (item.batch + ' · ' if item.batch else '') + item.narration
                    yield [('italic class:placeholder', _fit_label('  ' + caption, width))], None
                style = "class:action" if item.ok else "class:failed"
                yield [(style, item.header(width))], item
                if item.expanded:
                    from jebat_cli_new.tool_cards import detail_rows
                    for row in detail_rows(item, width):
                        yield row, None
                    if item.change_ref and self.live:
                        for row in self.review_rows(item, width):
                            yield row, None
                continue
            # Replay only SGR. Tool output is data, never terminal instructions.
            line = re.sub(r"\x1b(?!\[[0-9;]*m)|[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f-\x9f]", "", item).expandtabs(4)
            if "\x1b" in line:
                from itertools import groupby
                fragments = ((style, "".join(t for _, t in group))
                             for style, group in groupby(to_formatted_text(ANSI(line)), key=lambda pair: pair[0]))
            else:
                fragments = [("", line)]
            yield from _wrap_fragments(fragments, width)


def _wrap_fragments(fragments, width):
    from prompt_toolkit.utils import get_cwidth
    row, cells = [], 0
    for style, text in fragments:
        start = 0
        for i, char in enumerate(text):
            size = 1 if char.isascii() else get_cwidth(char)
            if cells and cells + size > width:
                if i > start:
                    row.append((style, text[start:i]))
                yield row, None
                row, cells, start = [], 0, i
            cells += size
        if start < len(text):
            row.append((style, text[start:]))
    yield row, None


def repl(*args, **kwargs):
    """Keep the local MCP connection alive for this console only."""
    _bind()
    if not (CHROME_IS_TTY and sys.stdin.isatty()):
        return _repl(*args, **kwargs)
    from jebat_cli_new.load_jebat import Startup
    from jebat_cli_new.mcp_bridge import ConsoleMCP

    from prompt_toolkit.application.current import get_app_session

    from jebat_cli_new.session_screen import ConsoleScreen, current_screen
    screen = ConsoleScreen(get_app_session().output)
    transcript = _Transcript(sys.stdout, screen)
    token = current_screen.set(screen)
    try:
        with ConsoleMCP() as mcp, redirect_stdout(transcript):
            return _repl(*args, **kwargs, startup=Startup(mcp), transcript=transcript)
    finally:
        current_screen.reset(token)
        screen.release()


def _repl(registry, taskdb, skills, agent=None, persist_session=True, startup=None, transcript=None):
    """Interactive REPL, preserving an existing agent's conversation when supplied."""
    from jebat_cli_new import jebat as _j

    cfg = registry.get_active()
    interactive = CHROME_IS_TTY and sys.stdin.isatty()
    if agent is None and not (interactive and _j._BANNER_STYLE in ("auto", "pixel")):
        _banner_for(cfg)
    if agent is None:
        agent = Agent(registry, taskdb, skills, verbose=False, plan_first=False)
    if startup:
        agent.console_mcp = startup.mcp
    # Checkpoints for this session: every file the agent writes is
    # snapshotted first, and /rollback restores it.
    try:
        from jebat_cli_new.checkpoints import CheckpointManager

        _j._CHECKPOINTER = CheckpointManager(
            CHECKPOINTS_DIR, time.strftime("%Y%m%d-%H%M%S"))
    except Exception:
        _j._CHECKPOINTER = None
    _CHECKPOINTER = _j._CHECKPOINTER
    show_thinking = False  # CQ-11: thinking block visibility

    dream_id = _auto_mimpi_check(taskdb)

    # Extensions may want to run once the agent exists.
    try:
        from jebat_cli_new import extensions as _ext

        _ext.start(agent)
    except Exception:
        pass

    # The learning advisor used to run (and print a panel) on every start.
    # It is slow, noisy and not what you need to begin: keep it behind
    # /advisor and /status. The shortcuts hint now rides in the prompt's
    # toolbar (status_line.HINT_SEGMENTS), so startup ends at the prompt.
    print()

    messages = []
    queued_prompt = None
    # Status line state, carried between turns (see status_line.py).
    status_state = {"model": "", "mode": "", "cwd": str(Path.cwd()),
                    "tokens": 0, "ctx_max": 0, "cost_usd": 0.0}
    if interactive:
        transcript.reset(agent.messages)
    if dream_id:
        from jebat_cli_new import jobs

        status_state["dream_job"] = jobs.get(dream_id)
        cprint(f"  {C.DIM}Auto-Mimpi running in the background · /status{C.RESET}")
    busy = {"busy": False, "interrupt": False, "queued": []}
    live = None
    if interactive:
        from jebat_cli_new.live_console import Action, LiveConsole, clean_reply, confirm, speaker
        from jebat_cli_new.preferred_name import read_name

        import threading

        live = LiveConsole(taskdb, status_state)
        live.attach(agent, skills, persist_session)
        _j._CARD_MODE = live.card_mode
        transcript.live = live
        busy["signal_main"] = threading.current_thread() is threading.main_thread()
        status_state["live"] = live
        if not agent.messages and _j._BANNER_STYLE in ("auto", "pixel") and live.first_run(registry):
            live.onboard(registry)
        busy["transcript"] = transcript
        from functools import cache

        @cache
        def skill_names():
            return [name for name, _ in skills.list_skills()]

        turn_reader = live.reader = _TurnReader(busy)
        if transcript.screen:
            transcript.screen.reader = turn_reader
        agent.live_console = live

    while True:
        try:
            cfg = registry.get_active()
            model_str = cfg.model if cfg else "none"
            # Mode-aware prompt. The mode chip only appears off the default
            # mode: a permanent icon is noise, a changing one is signal.
            # The prompt glyph itself carries the mode color, so state is
            # visible even when the chip is absent.
            mode_info = MODES.get(agent.mode, {})
            mode_icon = mode_info.get("icon", "💻")
            mode_color = mode_info.get("color", C.CYAN)
            mode_chip = ("" if agent.mode == "code"
                         else f"{mode_color}{mode_icon}{C.RESET} ")
            if queued_prompt is not None:
                prompt, queued_prompt = queued_prompt, None
            else:
                status_state.update(model=_short_model(model_str), mode=agent.mode)
                try:
                    from jebat_cli_new import jebat as _j_mod

                    if getattr(_j_mod, "TURN_STATUS", None):
                        status_state.update({
                            k: v for k, v in _j_mod.TURN_STATUS.items()
                            if k in ("tool", "tool_total", "tool_done")
                        })
                except Exception:
                    pass
                prompt_text = f"  {mode_chip}{mode_color}❯{C.RESET} "
                # prompt_toolkit renders raw ANSI escapes literally, so the
                # interactive prompt gets plain text; the input() fallback
                # keeps the colours.
                if interactive:
                    plain_prompt = f"  ◉ {read_name() or 'You'}  "
                    # Inline /command and @file suggestions while typing.
                    from jebat_cli_new.command_palette import prompt_with_autocomplete
                    from jebat_cli_new.tool_cards import browse as _browse_cards
                    from jebat_cli_new.status_line import render as _render_status

                    panel = None
                    if _j._BANNER_STYLE in ("auto", "pixel"):
                        panel = _session_panel(agent, skills, model_str)
                        panel.live = live
                        live.set_model(model_str)
                        panel.hidden = live.sidebar_hidden
                        status_state.update(tokens=panel.context_tokens, ctx_max=panel.context_limit)
                    status_state["provider"] = cfg.name if cfg else ""
                    segments = ["model", "provider", "git", "cost"]
                    if not panel or not panel.width(*os.get_terminal_size()):
                        segments.append("ctx")
                    status = _render_status(status_state, segments, sep="·").strip()
                    skill_names.cache_clear()

                    def save_draft(text):
                        live.draft = text

                    commands = _all_commands()
                    if cfg:
                        for i, (name, _) in enumerate(commands):
                            if name == "/model":
                                commands[i] = (name, f"Switch model · {model_str}")
                                break
                    completions = _arg_completers(registry)
                    completions["/skill"] = skill_names
                    completions["/unskill"] = lambda: agent.active_skill_names
                    completions["/agent"] = lambda: ["new", *live.chat_agents.profiles]
                    busy.update(panel=panel, completions=completions, status=status, agent_label=live.chat_agents.label)
                    if transcript.screen:
                        transcript.screen.status = f"{live.chat_agents.label} · {status}"
                    draft, live.draft = live.draft or busy.pop("draft", ""), ""
                    if not draft and live.composer.drafts:
                        draft = live.composer.drafts.pop()
                    prompt = prompt_with_autocomplete(
                        commands, prompt=plain_prompt, panel=panel, initial=draft,
                        show_home=not agent.messages, transcript=transcript, startup=startup,
                        actions=live.suggestions(not agent.messages, bool(cfg)),
                        history=[m.content for m in agent.messages[-20:] if m.role == "user"],
                        on_viewer=lambda: _browse_cards(_j._TOOL_LOG),
                        status_bar=lambda: status, agent_label=live.chat_agents.label,
                        on_switch=save_draft,
                        arg_completers=completions,
                    ).strip()
                else:
                    from jebat_cli_new.status_line import print_status

                    print_status(status_state, use_color=CHROME_IS_TTY)
                    if not agent.messages:
                        from jebat_cli_new.status_line import render_hint

                        cprint(f"  {render_hint(use_color=CHROME_IS_TTY)}")
                    prompt = input(prompt_text).strip()
        except (EOFError, KeyboardInterrupt):
            if transcript and transcript.screen:
                transcript.screen.release()
            # Ctrl+C at the prompt exits (Ctrl+D does too); during a run it
            # only cancels the turn -- that handler lives around step().
            # Save session on exit
            if agent.messages and persist_session:
                _save_session_history(agent.messages, taskdb,
                                      model=(registry.get_active().model if registry.get_active() else ""))
                cprint(f"\n  {C.DIM}Session saved.{C.RESET}")
            cprint(f"\n  {C.DIM}Goodbye. 👋{C.RESET}\n")
            break

        if not prompt:
            continue
        command = prompt.split(maxsplit=1)[0].lower()
        selecting = command in ("/agent", "/agents")
        if transcript and transcript.screen and (
            (prompt.startswith("/") and command not in ("/secret", "/name", "/find", "/todo", "/undo-edit",
                                                       "/focus", "/pin", "/handoff", "/failure", "/retry", "/rounds", "/more",
                                                       "/details", "/diff", "/commit", "/motion", "/autofold", "/timeline", "/sources",
                                                       "/update", "/mcp", "/cost", "/context", "/report", "/rewind", "/review",
                                                       "/queue", "/favorites", "/shortcuts", "/fork", "/pencak-live", "/pendekar")
             and not prompt.startswith(("/tool call ", "/tools call ")))
            or prompt == '"""' or (agent.plan_first and not prompt.startswith(("/", "!")))
        ):
            transcript.screen.release()
        if live and not selecting:
            live.actions = []
            live.foreground.clear()
        if interactive and busy["panel"] and not selecting:
            if not agent.messages and transcript.paused is None:
                transcript.reset()
            display = command + " [hidden]" if command in ("/apikey", "/secret", "/pin") else prompt
            if prompt.startswith(("/tool call ", "/tools call ")):
                display = " ".join(prompt.split()[:3])
            elif prompt.startswith(("!", "/commit ")):
                from jebat_cli_new.tool_cards import display_text
                display = display_text(prompt)
            cprint(f"{speaker('user', read_name())}  {display}")

        # CQ-4: ! shell prefix — run inline, show output, inject into context
        if prompt.startswith("!"):
            shell_cmd = prompt[1:].strip()
            if shell_cmd:
                from jebat_cli_new.tool_cards import record_work, tool_failed
                started = time.monotonic()
                args = {"command": shell_cmd}
                if live and transcript and transcript.screen and transcript.screen.active:
                    from jebat_cli_new.commit_review import ReviewStopped, review_shell
                    try:
                        shell_cmd, _ = review_shell(transcript.screen, shell_cmd)
                        args['command'] = shell_cmd
                    except ReviewStopped as error:
                        from jebat_cli_new.workspace import safe_text
                        cprint('  ' + safe_text(error))
                        continue
                    output = turn_reader.run_command('terminal', args, lambda: _run_shell_inline(
                        shell_cmd, workspace=live.workspace, activity=busy['activity']))
                else:
                    output = _run_shell_inline(shell_cmd, workspace=live.workspace) if live else _run_shell_inline(shell_cmd)
                if not record_work("terminal", args, output, started, not tool_failed("terminal", output)):
                    cprint(f"  {C.DIM}$ {shell_cmd}{C.RESET}")
                    cprint(f"  {C.DIM}{output}{C.RESET}")
                # Inject into agent context for follow-up questions
                agent.messages.append(AgentMessage(role="user", content=f"Shell output of `{shell_cmd}`:\n{output}"))
            continue

        # CQ-5: Triple-quote multi-line mode
        if prompt.strip() == '"""':
            prompt = _multiline_input()
            if not prompt:
                continue

        if prompt.casefold() in ("load jebat", "/load jebat", "/skill jebat", "/skill:jebat"):
            prompt = "/load-jebat"

        # Slash commands
        if prompt.startswith("/"):
            if prompt.startswith(("/skill:", "/unskill:")):
                prompt = prompt.replace(":", " ", 1)
            parts = prompt.split(maxsplit=1)
            cmd = parts[0].lower()
            arg = parts[1] if len(parts) > 1 else ""

            # Extension commands take precedence over the built-in chain, so a
            # loaded extension can override a built-in and an unknown /cmd is
            # never forwarded to the LLM as a prompt.
            from jebat_cli_new import extensions as _ext

            if _ext.has_command(cmd):
                result = _ext.run_command(cmd, arg, agent)
                if result:
                    cprint(f"  {result}")
                continue

            st = ReplState(
                agent=agent, registry=registry, taskdb=taskdb, skills=skills,
                arg=arg, cmd=cmd, prompt=prompt, queued_prompt=queued_prompt,
                show_thinking=show_thinking, persist_session=persist_session,
                checkpointer=_CHECKPOINTER, status_state=status_state, startup=startup,
            )
            previous = agent.messages
            switching = live and cmd in ("/model", "/provider")
            if switching:
                original = registry.get_active()
                origin = (original.id, original.model) if original else None
                summary = live.handoff_summary()
            outcome = _dispatch_command(st)
            if switching and summary:
                target = registry.get_active()
                if target and (target.id, target.model) != origin:
                    live.handoff = summary
                    cprint(f"  {C.CYAN}Handoff · {target.model}{C.RESET}\n{summary}")
            if live and cmd in ("/mem+", "/remember", "/memory+", "/dream", "/mimpi", "/session", "/clear", "/fork"):
                live.refresh()
            if live and cmd in ("/delegate", "/swarm"):
                st.queued_prompt = _drain_queued(busy, st.queued_prompt)
            if live and cmd in ("/swarm", "/stop") and not live.foreground:
                live.actions = [Action("Results", "/swarm results"), Action("Board", "/swarm board")]
            if transcript and cmd == "/clear" and not agent.messages:
                live.reset_turn()
                transcript.reset()
                live.workspace.events.clear()
                live.recovery.pending = ""
                live.recovery.close()
            elif transcript and cmd in ("/resume", "/continue", "/recover") and agent.messages is not previous:
                live.reset_turn()
                transcript.reset(agent.messages)
                if cmd != "/recover":
                    live.workspace.events.clear()
                    for message in agent.messages:
                        live.workspace.record(message.role.title(), message.content)
                    live.save()
            # Handlers may change session state; carry it back to the loop.
            show_thinking = st.show_thinking
            queued_prompt = st.queued_prompt
            prompt = st.prompt
            if outcome == "exit":
                break
            if outcome != "fallthrough":
                continue

        # A handler asked to fall through (/editor): run the prompt it set.

        continuing = live and live.is_continuation(prompt)
        if live:
            if not continuing:
                live.last_prompt = prompt
            launched = not continuing and live.team.offer(prompt, agent, confirm)
            if launched:
                cprint("  " + launched)
                live.actions = [Action("Board", "/swarm board"), Action("Results", "/swarm results")]
                continue
            matched = [] if continuing else live.skills.apply(prompt, agent, skills, confirm)
            for name, reason in matched:
                _skill_card(skills, name, reason)
            if busy["panel"]:
                busy["panel"].skills = [n for n, _ in skills.context_skills(agent.active_skill_names)]
            live.workspace.record("Prompt", prompt)
            live.workspace.phase = "Plan" if agent.plan_first else "Thinking"
            if agent.plan_first:
                live.workspace.record("Plan", prompt)
            live.save(prompt)
        original = prompt
        prompt = _expand_file_refs(prompt)
        if live:
            live.file_chars = max(0, len(prompt) - len(original))
            prompt = live.composer.expand(prompt)
            live.report = []

        # Regular prompt — run agent
        cfg = registry.get_active()
        model_str = cfg.model if cfg else "none"

        if agent.plan_first and not continuing:
            # Real plan review: get the plan, show it, let the user edit,
            # approve or cancel before anything executes. It used to only
            # append a "make a plan" hint and run anyway.
            approved = _review_plan(agent, prompt)
            if approved is None:
                if live:
                    live.workspace.phase = "Cancelled"
                    live.workspace.record("Cancelled", "Plan declined")
                    live.save()
                continue
            prompt = approved

        start_time = time.time()
        agent._turn_started = start_time
        busy["interrupt"] = False
        try:
            if _maybe_auto_compact(agent):
                cprint(f"  {C.DIM}Context compacted automatically ({len(agent.messages)} messages kept).{C.RESET}")
            if interactive:
                def on_token(chunk: str) -> None:
                    if busy["interrupt"]:
                        raise KeyboardInterrupt
                    busy["preview"] = (busy["preview"] + chunk)[-480:]
                    busy["activity"].last_activity = time.monotonic()
                    if transcript and transcript.paused is not None:
                        transcript.unread = True

                from jebat_cli_new.tool_cards import TurnActivity

                busy["activity"] = live.activity = TurnActivity(busy["panel"], live.motion, transcript)
                spinner = agent.spinner
                agent.spinner = turn_reader
                try:
                    step = agent.step(prompt, on_token=None if agent.ghost_mode else on_token,
                                      activity=busy["activity"])
                finally:
                    agent.spinner = spinner
            else:
                step = agent.step(prompt, on_token=None)
        except _j.ProviderError as exc:
            if not live:
                raise
            from jebat.repl.redact import redact
            live.activity = None
            live.workspace.phase = "Failed"
            live.workspace.record("Failed", str(exc))
            live.save(live.last_prompt)
            hint = live.provider_failure(str(exc))
            live.report = [('Blocked', live.failure)]
            cprint(f"  {C.RED}Request failed:{C.RESET} {redact(str(exc))[:320]}\n  {hint}")
            continue
        except KeyboardInterrupt:
            if live:
                live.activity = None
                live.workspace.phase = "Cancelled"
                live.workspace.record("Cancelled", live.last_prompt)
                live.save(live.last_prompt)
                live.failure_actions()
            # Ctrl+C during a run cancels the turn, not the session.
            cprint(f"\n  {C.YELLOW}Cancelled.{C.RESET} {C.DIM}The turn was interrupted; your session is intact.{C.RESET}")
            continue
        finally:
            agent._turn_started = None
            queued_prompt = _drain_queued(busy, queued_prompt)
        elapsed = time.time() - start_time

        # CQ-11: Show thinking blocks if enabled
        if show_thinking and step.response.text:
            import re as _re
            thinking_match = _re.search(r'<think(?:ing)?>(.*?)</think(?:ing)?>', step.response.text, _re.DOTALL)
            if thinking_match:
                thought_text = thinking_match.group(1).strip()
                cprint(f"\n  {C.BORDER}╭── {C.YELLOW}💭 Thinking ({elapsed:.1f}s){C.RESET}{C.BORDER} {'─' * 50}╮{C.RESET}")
                for tl in thought_text.splitlines()[:15]:
                    cprint(f"  {C.BORDER}│{C.RESET}  {C.ITALIC}{C.DIM}{tl}{C.RESET}")
                if len(thought_text.splitlines()) > 15:
                    cprint(f"  {C.BORDER}│{C.RESET}  {C.DIM}... {len(thought_text.splitlines()) - 15} more lines{C.RESET}")
                cprint(f"  {C.BORDER}╰{'─' * 72}╯{C.RESET}")

        cost = estimate_cost(model_str, step.tokens)
        context_used = agent._estimate_context_tokens(agent.messages)
        status_state.update(tokens=context_used, cost_usd=cost, ctx_max=_context_window(model_str))
        cprint()
        if live:
            cprint(speaker("assistant"))
            if busy["panel"]:
                transcript.answer(clean_reply(step.response.text), busy["panel"])
            else:
                _print_answer(clean_reply(step.response.text))
            warning = live.complete(step, elapsed, agent.truncated)
            mark = f"{C.YELLOW}!" if warning else f"{C.GREEN}✓"
            cprint(f"  {mark}{C.RESET} {C.DIM}{live.summary}{C.RESET}")
            if step.tool_actions or warning:
                for (title, detail), color in zip(live.report, (C.CYAN, C.GREEN, C.YELLOW, C.RED)):
                    if detail == 'none observed':
                        continue
                    if detail.startswith('no successful'):
                        color = C.DIM
                    cprint(f'  {color}{title}{C.RESET}  {detail[:160]}')
        else:
            _print_answer(step.response.text)
        if not interactive or not busy["panel"]:
            bottom_bar(cfg.kind if cfg else "unknown", model_str, tokens=context_used,
                       tool_count=len(step.tool_actions), elapsed_s=elapsed, cost_usd=cost)

    if live:
        live.recovery.close()
