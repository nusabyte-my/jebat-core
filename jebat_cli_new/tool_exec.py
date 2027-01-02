"""Built-in tool execution and the dangerous-path guards.

Extracted from jebat.py. The checkpoint manager lives on the jebat
module (the REPL installs it), so it is read at call time rather than
captured at import -- a checkpointed write must follow the live session.
"""
from __future__ import annotations

import json
import os
import time
from contextvars import ContextVar
from typing import Any, Dict

live_activity = ContextVar("live_activity", default=None)


def _checkpointer():
    from jebat_cli_new import jebat as _j

    return getattr(_j, "_CHECKPOINTER", None)


def _memory_store(key, value):
    from jebat_cli_new.jebat import memory_store as _f

    return _f(key, value)


def _memory_recall(key):
    from jebat_cli_new.jebat import memory_recall as _f

    return _f(key)


def _memory_list():
    from jebat_cli_new.jebat import memory_list as _f

    return _f()


def _cprint(*a, **k):
    from jebat_cli_new.jebat import cprint as _f

    return _f(*a, **k)


def _color(name, default=""):
    from jebat_cli_new.jebat import C as _C

    return getattr(_C, name, default)


# Lazy late-bound helpers: their implementations stay in jebat.py for now.
def _codebase_inspect(path="."):
    from jebat_cli_new.jebat import _codebase_inspect as _f

    return _f(path)


def _read_project_context(path="."):
    from jebat_cli_new.jebat import _read_project_context as _f

    return _f(path)


def _detect_ide_environment():
    from jebat_cli_new.jebat import _detect_ide_environment as _f

    return _f()


def tool_provider_health():
    from jebat_cli_new.jebat import tool_provider_health as _f

    return _f()


def tool_diff_preview(path=None):
    from jebat_cli_new.jebat import tool_diff_preview as _f

    return _f(path)


def tool_export_backup(output=None):
    from jebat_cli_new.jebat import tool_export_backup as _f

    return _f(output)


DANGEROUS_CMDS = ["rm -rf", "rm -r /", "del /s", "format", "mkfs", "> /dev/"]
DANGEROUS_FILES = ["/etc/passwd", "/etc/shadow", "~/.ssh/"]


def is_dangerous(cmd: str) -> bool:
    return any(d in cmd.lower() for d in DANGEROUS_CMDS)


def is_dangerous_file(path: str) -> bool:
    return any(d in path.lower() for d in DANGEROUS_FILES)


def execute_tool(name: str, args: Dict[str, Any], yolo: bool = False) -> str:
    # Extension hooks wrap EVERY tool call, built-ins included. Before this,
    # hooks only saw tools routed through the shared registry, so an extension
    # could not intercept write_file or terminal in the main agent loop.
    from jebat_cli_new import extensions as _ext

    args = _ext.before_tool(name, dict(args))
    if name == 'terminal' and live_activity.get() is not None:
        from jebat_cli_new.session_screen import current_screen
        from jebat_cli_new.safety import CONFIRM_HOOK, classify_command_action
        screen = current_screen.get()
        if screen and screen.active and screen.reader:
            from jebat_cli_new.commit_review import ReviewStopped, review_shell
            command = args.get('command', '')
            try:
                reviewed, approved = review_shell(screen, command, args.get('workdir'))
            except ReviewStopped as error:
                return _ext.after_tool(name, args, 'Tool call cancelled: ' + str(error))
            if reviewed != command:
                args['command'] = reviewed
                from jebat_cli_new.tool_cards import display_text
                live_activity.get().source = display_text(reviewed)
            if not approved and not yolo and CONFIRM_HOOK is None and not is_dangerous(command) and classify_command_action(command) != 'read':
                if not screen.approve(name, args, command):
                    return _ext.after_tool(name, args, 'Command blocked by user.')
            result = screen.reader.run_command(name, args, lambda: _execute_tool_inner(name, args, yolo=yolo))
            return _ext.after_tool(name, args, result)
    result = _execute_tool_inner(name, args, yolo=yolo)
    return _ext.after_tool(name, args, result)


def _execute_tool_inner(name: str, args: Dict[str, Any], yolo: bool = False) -> str:
    try:
        if name == "read_file":
            path = args.get("path", "")
            offset = max(1, args.get("offset", 1))
            limit = args.get("limit", 200)
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            out = []
            for i, line in enumerate(lines[offset - 1:offset + limit - 1], start=offset):
                out.append(f"{i:6d} | {line.rstrip()}")
            return "\n".join(out)

        elif name == "write_file":
            path = args.get("path") or args.get("filename") or ""
            content = args.get("content", "")
            if not yolo and is_dangerous_file(path):
                return f"BLOCKED: dangerous file {path}"
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            # Snapshot the pre-edit content first: overwriting in place with
            # no backup made a bad edit unrecoverable (/rollback restores it).
            if _checkpointer() is not None:
                try:
                    _checkpointer().capture(path)
                except Exception:
                    pass  # a checkpoint failure must never block the write
            if not yolo and os.path.isfile(path):
                import difflib
                from jebat_cli_new.safety import confirm_action
                from jebat_cli_new.workspace import safe_text

                with open(path, "r", encoding="utf-8", newline="") as f:
                    original = f.read()
                if original != content:
                    diff = list(difflib.unified_diff(
                        original.splitlines(keepends=True), content.splitlines(keepends=True),
                        fromfile="before", tofile="after", lineterm=""))
                    added = sum(line.startswith("+") for line in diff[2:])
                    removed = sum(line.startswith("-") for line in diff[2:])
                    summary = f"+{added} -{removed}"
                    checkpoint = _checkpointer()
                    if checkpoint and checkpoint.current:
                        summary += f" · checkpoint {checkpoint.current.dir.name} (/undo restores)"
                    preview = "\n".join(line.rstrip("\r\n") for line in diff[:100])
                    if len(diff) > 100:
                        preview += f"\n… {len(diff) - 100} more lines"
                    from jebat_cli_new.safety import CONFIRM_HOOK
                    from jebat_cli_new.session_screen import current_screen
                    screen = current_screen.get()
                    title = f'Apply changes to {safe_text(path)}'
                    detail = summary + '\n' + safe_text(preview)
                    if screen and screen.active and CONFIRM_HOOK is None:
                        allowed = screen.approve(name, args, detail, title=title, baseline=original)
                    else:
                        allowed = confirm_action(title, detail)
                    if not allowed:
                        return f"REJECTED: write to {path} cancelled by user"
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            return f"Written {len(content)} bytes to {path}"

        elif name == "terminal":
            cmd = args.get("command", "")
            timeout = args.get("timeout", 120)
            workdir = args.get("workdir", None)
            if not yolo and is_dangerous(cmd):
                return "BLOCKED: dangerous command"
            import subprocess
            import sys
            # Stream output live on a terminal: a build or test run that
            # takes minutes shouldn't be a blank screen until it finishes.
            # The full output is still captured for the tool result.
            live = (hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
                    and not os.environ.get("JEBAT_NO_STREAM"))
            if live:
                started = time.time()
                activity = live_activity.get()
                if not activity:
                    _cprint(f"  {_color('BORDER')}╭─ {cmd[:70]}{_color('RESET')}")
                proc = subprocess.Popen(
                    cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, cwd=workdir, encoding="utf-8", errors="replace",
                    bufsize=1, stdin=subprocess.DEVNULL if activity else None,
                )
                lines = []
                try:
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        lines.append(line)
                        if time.time() - started > timeout:
                            proc.kill()
                            lines.append(f"[timed out after {timeout}s]\n")
                            break
                        if activity:
                            activity.stream_line(line)
                        else:
                            _cprint(f"  {_color('BORDER')}│{_color('RESET')} {line.rstrip()[:110]}")
                    proc.wait()
                finally:
                    if proc.poll() is None:
                        proc.kill()
                output = "".join(lines)
                if not activity:
                    _cprint(f"  {_color('BORDER')}╰─ exit {proc.returncode}{_color('RESET')}")
            else:
                result = subprocess.run(
                    cmd, shell=True, capture_output=True, text=True,
                    timeout=timeout, cwd=workdir, encoding="utf-8", errors="replace",
                )
                output = result.stdout + result.stderr
            if not live_activity.get() and len(output) > 2000:
                output = output[:2000] + "... (truncated)"
            code = proc.returncode if live else result.returncode
            if code:
                return f"{output.rstrip()}\n[exit {code}]".lstrip("\n")
            return output or "(no output)"

        elif name == "search_files":
            pattern = args.get("pattern", "")
            path = args.get("path", ".")
            limit = args.get("limit", 50)
            import fnmatch
            matches = []
            for root, dirs, files in os.walk(path):
                for f in files:
                    if fnmatch.fnmatch(f, pattern) or fnmatch.fnmatch(f.lower(), pattern.lower()):
                        matches.append(os.path.join(root, f))
                        if len(matches) >= limit:
                            return "\n".join(matches)
            return "\n".join(matches) if matches else "No matches"

        elif name == "list_dir":
            path = args.get("path", ".")
            pattern = args.get("pattern", "*")
            import fnmatch
            entries = []
            try:
                for entry in sorted(os.listdir(path)):
                    if fnmatch.fnmatch(entry, pattern):
                        full = os.path.join(path, entry)
                        size = os.path.getsize(full) if os.path.isfile(full) else 0
                        kind = "file" if os.path.isfile(full) else "dir"
                        entries.append(f"{kind:4s} {size:8d} {entry}")
            except Exception as e:
                return f"Error: {e}"
            return "\n".join(entries) if entries else "(empty)"

        elif name == "memory_store":
            key = args.get("key", "")
            value = args.get("value", "")
            return _memory_store(key, value)

        elif name == "memory_recall":
            key = args.get("key", "")
            return _memory_recall(key)

        elif name == "memory_list":
            mem = _memory_list()
            return json.dumps(mem, indent=2, ensure_ascii=False) if mem else "No memory entries."

        elif name == "codebase_inspect":
            path = args.get("path", ".")
            return _codebase_inspect(path)

        elif name == "read_project_context":
            path = args.get("path", ".")
            return _read_project_context(path)

        elif name == "detect_ide_environment":
            return _detect_ide_environment()

        elif name == "provider_health":
            return tool_provider_health()

        elif name == "diff_preview":
            return tool_diff_preview(args.get("path"))

        elif name == "export_backup":
            return tool_export_backup(args.get("output"))

        # Not one of the built-ins above: it may live in the shared registry
        # (feature tools such as agent_sandbox), which the module-level
        # executor knows how to reach.
        from jebat_cli_new.tools import execute_tool as _execute_shared

        out = _execute_shared(name, args, yolo=yolo)
        if out.startswith("Unknown shared tool") and name in ("shell", "bash", "terminal", "run_command", "exec"):
            return (
                f"There is no `{name}` tool. To run a command, call agent_sandbox with "
                'agent_id="<your agent id>" and shell="<the command>".'
            )
        return out

    except Exception as e:
        return f"Error: {e}"
