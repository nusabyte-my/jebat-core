"""
JEBAT — tool definitions for the agent loop.
Native tools: read_file, write_file, search_files, terminal, list_dir.
"""

from __future__ import annotations

import json, os, subprocess, time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from pydantic import BaseModel, Field, ValidationError


# ─── Atomic Agents Pydantic Schemas ──────────────────────────────

class ReadFileInput(BaseModel):
    path: str = Field(..., description="Absolute or relative file path")
    offset: int = Field(default=1, ge=1, description="Start line (1-indexed)")
    limit: int = Field(default=200, ge=1, le=2000, description="Max lines to return")


class WriteFileInput(BaseModel):
    path: str = Field(..., description="File path to write")
    content: str = Field(..., description="Full file content")


class SearchFilesInput(BaseModel):
    pattern: str = Field(..., description="Glob or regex pattern")
    path: str = Field(default=".", description="Directory to search in")
    target: str = Field(default="files", description="Target: 'files' or 'content'")
    file_glob: str = Field(default="", description="Filter files by extension")
    limit: int = Field(default=50, ge=1, le=500, description="Max results")


class TerminalInput(BaseModel):
    command: str = Field(..., description="Shell command to execute")
    timeout: int = Field(default=120, ge=1, le=600, description="Max seconds")
    workdir: Optional[str] = Field(default=None, description="Working directory")


class ListDirInput(BaseModel):
    path: str = Field(default=".", description="Directory path")
    pattern: str = Field(default="*", description="Glob filter pattern")


class MCPDescribeInput(BaseModel):
    server: str = Field(..., description="MCP server name from ~/.jebat/config.yaml")


class MCPCallInput(BaseModel):
    server: str = Field(..., description="MCP server name from ~/.jebat/config.yaml")
    tool: str = Field(..., description="Tool name on that server (see mcp_describe)")
    arguments: Dict[str, Any] = Field(default_factory=dict, description="Tool arguments")


TOOL_SCHEMAS: Dict[str, type[BaseModel]] = {
    "read_file": ReadFileInput,
    "write_file": WriteFileInput,
    "search_files": SearchFilesInput,
    "terminal": TerminalInput,
    "list_dir": ListDirInput,
    "mcp_describe": MCPDescribeInput,
    "mcp_call": MCPCallInput,
}


@dataclass
class ToolDef:
    name: str
    description: str
    parameters: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], str]


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "read_file",
        "description": "Read a file from disk. Returns content with line numbers.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute or relative file path"},
                "offset": {"type": "integer", "description": "Start line (1-indexed)", "default": 1},
                "limit": {"type": "integer", "description": "Max lines to return", "default": 200},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "Write content to a file, creating parent dirs if needed. Overwrites existing content.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path to write"},
                "content": {"type": "string", "description": "Full file content"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "search_files",
        "description": "Search for files by glob pattern or grep inside file contents.",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Glob or regex pattern"},
                "path": {"type": "string", "description": "Directory to search in", "default": "."},
                "target": {"type": "string", "enum": ["files", "content"], "default": "files"},
                "file_glob": {"type": "string", "description": "Filter files by extension"},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "terminal",
        "description": "Execute a shell command. Returns stdout, stderr, and exit code.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to execute"},
                "timeout": {"type": "integer", "description": "Max seconds", "default": 120},
                "workdir": {"type": "string", "description": "Working directory"},
                "pty": {"type": "boolean", "description": "Run under a pty for interactive programs"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "list_dir",
        "description": "List directory contents with file sizes and modification times.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory path", "default": "."},
                "pattern": {"type": "string", "description": "Glob filter pattern"},
            },
        },
    },
]


def handle_read_file(args: Dict[str, Any]) -> str:
    path = args.get("path", "")
    offset = args.get("offset", 1)
    limit = args.get("limit", 200)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        total = len(lines)
        start = max(0, offset - 1)
        end = min(total, start + limit)
        out = []
        for i, line in enumerate(lines[start:end], start=start + 1):
            out.append(f"{i:6d} | {line.rstrip()}")
        result = "\n".join(out)
        if end < total:
            result += f"\n... ({total - end} more lines)"
        return result
    except Exception as e:
        return f"Error reading {path}: {e}"


def handle_write_file(args: Dict[str, Any]) -> str:
    path = args.get("path") or args.get("filename") or ""
    content = args.get("content", "")
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return f"Written {len(content)} bytes to {path}"
    except Exception as e:
        return f"Error writing {path}: {e}"


def handle_search_files(args: Dict[str, Any]) -> str:
    import fnmatch
    pattern = args.get("pattern", "")
    search_path = args.get("path", ".")
    target = args.get("target", "files")
    file_glob = args.get("file_glob", "")
    limit = args.get("limit", 50)

    if target == "files":
        matches = []
        for root, dirs, files in os.walk(search_path):
            for f in files:
                if file_glob and not fnmatch.fnmatch(f, file_glob):
                    continue
                if fnmatch.fnmatch(f, pattern) or pattern in f:
                    matches.append(os.path.join(root, f))
                if len(matches) >= limit:
                    return "\n".join(matches)
        return "\n".join(matches) if matches else "No files found"
    else:
        # content search (grep-like)
        import re
        matches = []
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error:
            regex = re.compile(re.escape(pattern), re.IGNORECASE)

        for root, dirs, files in os.walk(search_path):
            for f in files:
                if file_glob and not fnmatch.fnmatch(f, file_glob):
                    continue
                fp = os.path.join(root, f)
                try:
                    with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                        for i, line in enumerate(fh, 1):
                            if regex.search(line):
                                matches.append(f"{fp}:{i}: {line.rstrip()}")
                                if len(matches) >= limit:
                                    return "\n".join(matches)
                except Exception:
                    continue
        return "\n".join(matches) if matches else "No matches found"


def handle_terminal(args: Dict[str, Any]) -> str:
    cmd = args.get("command", "")
    timeout = args.get("timeout", 120)
    workdir = args.get("workdir") or None
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True,
            timeout=timeout, cwd=workdir,
        )
        out = ""
        if result.stdout:
            out += result.stdout
        if result.stderr:
            out += f"\nSTDERR:\n{result.stderr}" if out else result.stderr
        out += f"\n[exit {result.returncode}]"
        return out.strip()
    except subprocess.TimeoutExpired:
        return f"Timeout after {timeout}s"
    except Exception as e:
        return f"Error: {e}"


def handle_list_dir(args: Dict[str, Any]) -> str:
    import fnmatch
    path = args.get("path", ".")
    pattern = args.get("pattern", "*")
    try:
        entries = []
        for entry in sorted(os.listdir(path)):
            if not fnmatch.fnmatch(entry, pattern):
                continue
            full = os.path.join(path, entry)
            is_dir = os.path.isdir(full)
            try:
                size = os.path.getsize(full) if not is_dir else 0
                mt = os.path.getmtime(full)
            except Exception:
                size = 0
                mt = 0
            kind = "d" if is_dir else "f"
            size_str = f"{size:>10,}" if not is_dir else "       dir"
            entries.append(f"  {kind} {size_str}  {entry}")
        return "\n".join(entries) if entries else "Empty directory"
    except Exception as e:
        return f"Error listing {path}: {e}"


def _lsp_path(args):
    from pathlib import Path as _P
    raw = args.get("path") or ""
    return _P(raw).expanduser() if raw else None


def handle_lsp_definition(args):
    from jebat_cli_new import lsp
    path = _lsp_path(args)
    if not path or not path.exists():
        return f"Error: file not found: {args.get('path')}"
    client, err = lsp.get_client(path)
    if not client:
        return f"Error: {err}"
    res = client.definition(path, int(args.get("line", 1)), int(args.get("column", 1)))
    return lsp.format_locations(res)


def handle_lsp_references(args):
    from jebat_cli_new import lsp
    path = _lsp_path(args)
    if not path or not path.exists():
        return f"Error: file not found: {args.get('path')}"
    client, err = lsp.get_client(path)
    if not client:
        return f"Error: {err}"
    res = client.references(path, int(args.get("line", 1)), int(args.get("column", 1)))
    return lsp.format_locations(res)


def handle_lsp_hover(args):
    from jebat_cli_new import lsp
    path = _lsp_path(args)
    if not path or not path.exists():
        return f"Error: file not found: {args.get('path')}"
    client, err = lsp.get_client(path)
    if not client:
        return f"Error: {err}"
    res = client.hover(path, int(args.get("line", 1)), int(args.get("column", 1)))
    if not res or not res.get("contents"):
        return "no result"
    contents = res["contents"]
    return contents if isinstance(contents, str) else contents.get("value", str(contents))


def handle_lsp_diagnostics(args):
    from jebat_cli_new import lsp
    path = _lsp_path(args)
    if not path or not path.exists():
        return f"Error: file not found: {args.get('path')}"
    client, err = lsp.get_client(path)
    if not client:
        return f"Error: {err}"
    diags = client.diagnostics(path)
    if not diags:
        return "no diagnostics"
    sev = {1: "error", 2: "warning", 3: "info", 4: "hint"}
    out = []
    for d in diags[:40]:
        rng = (d.get("range") or {}).get("start", {})
        out.append(f"  {sev.get(d.get('severity'), '?')} "
                   f"{rng.get('line', 0) + 1}:{rng.get('character', 0) + 1} "
                   f"{d.get('message', '')}")
    return "\n".join(out)


HANDLERS: Dict[str, Callable[[Dict[str, Any]], str]] = {
    "read_file": handle_read_file,
    "write_file": handle_write_file,
    "search_files": handle_search_files,
    "terminal": handle_terminal,
    "list_dir": handle_list_dir,
    "lsp_definition": handle_lsp_definition,
    "lsp_references": handle_lsp_references,
    "lsp_hover": handle_lsp_hover,
    "lsp_diagnostics": handle_lsp_diagnostics,
}


_LSP_PARAMS = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "File path"},
        "line": {"type": "integer", "description": "1-indexed line", "default": 1},
        "column": {"type": "integer", "description": "1-indexed column", "default": 1},
    },
    "required": ["path"],
}

TOOL_DEFINITIONS.extend([
    {
        "name": "lsp_definition",
        "description": "Find where the symbol at a position is defined (language server).",
        "parameters": _LSP_PARAMS,
    },
    {
        "name": "lsp_references",
        "description": "Find all references to the symbol at a position (language server).",
        "parameters": _LSP_PARAMS,
    },
    {
        "name": "lsp_hover",
        "description": "Get type/documentation info for the symbol at a position.",
        "parameters": _LSP_PARAMS,
    },
    {
        "name": "lsp_diagnostics",
        "description": "Report errors and warnings for a file from its language server.",
        "parameters": {"type": "object", "properties": {"path": _LSP_PARAMS["properties"]["path"]},
                       "required": ["path"]},
    },
])


def _add_shared_registry_tools() -> None:
    """Expose shared registry definitions without replacing native CLI tools."""
    from jebat_cli_new.tool_bridge import shared_tool_definitions

    existing = {definition["name"] for definition in TOOL_DEFINITIONS}
    for definition in shared_tool_definitions():
        name = definition["name"]
        if name not in existing:
            TOOL_DEFINITIONS.append(definition)


_add_shared_registry_tools()


# ── MCP bridge tools (configured servers from ~/.jebat/config.yaml) ─────────

def handle_mcp_describe(args: Dict[str, Any]) -> str:
    from jebat_cli_new import mcp_bridge

    return mcp_bridge.handle_mcp_describe(args)


def handle_mcp_call(args: Dict[str, Any]) -> str:
    from jebat_cli_new import mcp_bridge

    return mcp_bridge.handle_mcp_call(args)


HANDLERS["mcp_describe"] = handle_mcp_describe
HANDLERS["mcp_call"] = handle_mcp_call


# ── Background jobs ────────────────────────────────────────────────────────

def handle_job_start(args: Dict[str, Any]) -> str:
    from jebat_cli_new import jobs

    command = str(args.get("command", "")).strip()
    if not command:
        return "Error: job_start needs a command."
    job_id = jobs.start(command, workdir=args.get("workdir") or None, pty=bool(args.get("pty")))
    mode = " (pty)" if args.get("pty") else ""
    return f"Started {job_id}{mode}: {command[:80]}\nUse job_output('{job_id}') to read it, job_stop('{job_id}') to stop it."


def handle_job_output(args: Dict[str, Any]) -> str:
    from jebat_cli_new import jobs

    return jobs.output(str(args.get("id", "")))


def handle_job_stop(args: Dict[str, Any]) -> str:
    from jebat_cli_new import jobs

    return jobs.stop(str(args.get("id", "")))


def handle_job_list(args: Dict[str, Any]) -> str:
    from jebat_cli_new import jobs

    return jobs.list_jobs()


def handle_job_write(args: Dict[str, Any]) -> str:
    """Send text to a pty job's stdin (interactive REPLs, prompts)."""
    from jebat_cli_new import jobs

    return jobs.write_stdin(str(args.get("id", "")), str(args.get("text", "")))


HANDLERS.update({
    "job_start": handle_job_start,
    "job_output": handle_job_output,
    "job_stop": handle_job_stop,
    "job_list": handle_job_list,
    "job_write": handle_job_write,
})


# ── Computer use (DeskDive over MCP, governed) ─────────────────────────────

def _desktop_handler(name: str):
    def handle(args: Dict[str, Any]) -> str:
        from jebat_cli_new import desktop_bridge

        return desktop_bridge.handle_desktop_tool(name, args)

    return handle


for _tool in ("desktop_observe", "desktop_act", "desktop_annotate", "desktop_status"):
    HANDLERS[_tool] = _desktop_handler(_tool)

_JOB_ID_PARAMS = {
    "type": "object",
    "properties": {"id": {"type": "string", "description": "Job id from job_start"}},
    "required": ["id"],
}

TOOL_DEFINITIONS.extend([
    {
        "name": "job_start",
        "description": (
            "Run a long shell command in the background and return a job id. Use it "
            "for builds, test suites or servers that would otherwise block the turn."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to run"},
                "workdir": {"type": "string", "description": "Working directory"},
                "pty": {"type": "boolean", "description": "Run under a pty for interactive programs"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "job_output",
        "description": "Read the captured output of a background job (and its status).",
        "parameters": _JOB_ID_PARAMS,
    },
    {
        "name": "job_stop",
        "description": "Stop a running background job and its child processes.",
        "parameters": _JOB_ID_PARAMS,
    },
    {
        "name": "job_write",
        "description": "Type into a pty background job's stdin (append \\n yourself).",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Job id from job_start"},
                "text": {"type": "string", "description": "Text to send"},
            },
            "required": ["id", "text"],
        },
    },
    {
        "name": "job_list",
        "description": "List this session's background jobs with their status.",
        "parameters": {"type": "object", "properties": {}},
    },
])


# Computer use: only offered when DeskDive is installed, so the tool list
# never advertises a capability this machine does not have.
def _add_desktop_tools():
    from jebat_cli_new import desktop_bridge

    if not desktop_bridge.available():
        return
    existing = {d["name"] for d in TOOL_DEFINITIONS}
    for schema in desktop_bridge.tool_schemas():
        if schema["name"] not in existing:
            TOOL_DEFINITIONS.append(schema)


_add_desktop_tools()


TOOL_DEFINITIONS.extend([
    {
        "name": "mcp_describe",
        "description": (
            "List the tools exposed by a configured MCP server (name, description, "
            "required parameters, read-only hint). Use before mcp_call when a tool's "
            "arguments are unclear."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "server": {
                    "type": "string",
                    "description": "MCP server name from ~/.jebat/config.yaml",
                },
            },
            "required": ["server"],
        },
    },
    {
        "name": "mcp_call",
        "description": (
            "Call a tool on a configured MCP server: mcp_call(server, tool, arguments). "
            "Prefer the server's tools over ad-hoc shell when the task matches them; "
            "never invent tool names (see mcp_describe)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "server": {"type": "string", "description": "MCP server name"},
                "tool": {
                    "type": "string",
                    "description": "Tool name on that server (see mcp_describe)",
                },
                "arguments": {
                    "type": "object",
                    "description": "Tool arguments as a JSON object",
                    "default": {},
                },
            },
            "required": ["server", "tool"],
        },
    },
])


def _preview_write_card(path: str, content: str, width: int = 78) -> str:
    """Build a preview card for an impending file write."""
    from jebat_cli_new.theme import C, render_diff

    p = Path(path)
    if p.exists():
        try:
            old = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            old = ""
        card = render_diff(old, content, path, width=width)
        verb = "OVERWRITE"
    else:
        lines = content.splitlines()
        shown = "\n".join(lines[:14])
        more = f"\n… +{len(lines) - 14} more lines" if len(lines) > 14 else ""
        card = f"{C.CYAN}new file{C.RESET} {path}\n{C.DIM}{'─' * 60}{C.RESET}\n{shown}{more}"
        verb = "CREATE"
    return f"{C.BOLD}[{verb}]{C.RESET} {card}"


_ALWAYS_APPROVED: set = set()


def prompt_tool_approval(tool: str, preview: str, command: str = "") -> str:
    """Ask once / always-for-tool / always-for-command / no. Returns
    'yes' | 'always' | 'always_command' | 'no'.

    The command-level choice (kilocode-style) is the useful middle ground:
    "always run git status" without allowing every terminal command.
    """
    from jebat_cli_new.safety import CONFIRM_HOOK

    if CONFIRM_HOOK is not None:
        # Non-interactive host (RPC/desktop): never read the transport stream.
        return "yes" if CONFIRM_HOOK(f"Run tool '{tool}'", preview) else "no"

    from jebat_cli_new.theme import cprint, C

    from jebat_cli_new.session_screen import current_screen
    screen = current_screen.get()
    if screen and screen.active:
        return screen.question(f"Run tool '{tool}'", preview)

    choices = "y = once, a = always this tool, c = always this command, n = no"
    if not command:
        choices = "y = once, a = always this tool, n = no"
    cprint(f"\n╭─ ⚒ {tool} wants to act {C.DIM}({choices}){C.RESET}", C.YELLOW)
    print(preview)
    try:
        ans = input("╰─ allow? [y/a/c/n]: " if command else "╰─ allow? [y/a/n]: ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print()
        return "no"
    if ans in ("a", "always"):
        _ALWAYS_APPROVED.add(tool)
        return "always"
    if ans in ("c", "cmd") and command:
        _remember_command(command)
        return "always_command"
    return "yes" if ans in ("y", "yes", "") else "no"


def _remember_command(command: str) -> None:
    """Allow this exact command for the rest of the session."""
    _ALLOWED_COMMANDS.add(command.strip())


def command_allowed(command: str) -> bool:
    """True when this exact command was approved for the session."""
    return command.strip() in _ALLOWED_COMMANDS


_ALLOWED_COMMANDS: set = set()


def execute_tool(name: str, arguments: Dict[str, Any], yolo: bool = False) -> str:
    """Execute a tool with optional safety checks.
    
    Args:
        name: Tool name
        arguments: Tool arguments
        yolo: If True, skip safety confirmations
    """
    if name not in HANDLERS:
        from jebat_cli_new import extensions as ext

        if ext.has_tool(name):
            # The module-level executor in jebat.py already wraps this call in
            # before/after hooks; wrapping again here would run them twice.
            return ext.run_tool(name, arguments)
        from jebat_cli_new.tool_bridge import execute_shared_tool

        return execute_shared_tool(name, arguments, yolo=yolo)

    handler = HANDLERS.get(name)
    if not handler:
        return f"Unknown tool: {name}"

    from jebat_cli_new import extensions as _ext

    arguments = _ext.before_tool(name, arguments)

    # Atomic Agents-style schema validation
    if name in TOOL_SCHEMAS:
        schema_cls = TOOL_SCHEMAS[name]
        try:
            validated = schema_cls(**arguments)
            arguments = validated.model_dump(exclude_unset=False)
        except ValidationError as err:
            err_msgs = [f"{e['loc'][0]}: {e['msg']}" for e in err.errors()]
            return f"[TOOL_SCHEMA_ERROR for {name}]: Invalid parameters ({'; '.join(err_msgs)}). Please fix arguments to match schema and retry."
    
    # Safety checks for dangerous operations
    if not yolo:
        from jebat_cli_new.safety import (
            _remember_stage,
            _stage_approved,
            classify_command_action,
            confirm_action,
            is_dangerous_command,
            is_dangerous_file,
        )

        from jebat_cli_new.safety import CONFIRM_HOOK
        from jebat_cli_new.session_screen import current_screen
        screen = current_screen.get() if CONFIRM_HOOK is None else None
        fullscreen = screen and screen.active

        def approve(preview, **kwargs):
            if fullscreen:
                return 'yes' if screen.approve(name, arguments, preview) else 'no'
            return prompt_tool_approval(name, preview, **kwargs)

        if name == "terminal":
            cmd = arguments.get("command", "")
            dangerous, reason = is_dangerous_command(cmd)
            if dangerous:
                if not confirm_action(f"Dangerous command detected: {reason}", f"Command: {cmd}"):
                    return f"Command blocked by safety: {reason}"
            # Staged approval (claude-code style): read-only commands run free;
            # write/execute commands confirm once per stage per session. A
            # command approved with "always this command" skips the stage gate.
            stage = classify_command_action(cmd)
            if fullscreen and stage and stage != 'read':
                if not screen.approve(name, arguments, cmd):
                    return 'Command blocked by user.'
            elif not fullscreen and stage and not _stage_approved(stage) and not command_allowed(cmd):
                if not confirm_action(
                    f"[staged:{stage}] first {stage} command this session", f"Command: {cmd}"
                ):
                    return f"Command blocked by safety: staged approval denied for '{stage}'"
            if not fullscreen:
                _remember_stage(stage, cmd)

        if name.startswith("desktop_"):
            # Governed computer use: observing is a read; acting is a write.
            # DeskDive keeps its own Confirm dialog as the last line of
            # defense, so this is the first gate, not the only one.
            from jebat_cli_new import desktop_bridge

            if (desktop_bridge.is_acting(name)
                    and name not in _ALWAYS_APPROVED
                    and not command_allowed(f"{name} {json.dumps(arguments, sort_keys=True)}")):
                preview = json.dumps(arguments, ensure_ascii=False)[:400]
                verdict = approve(preview, command=json.dumps(arguments, sort_keys=True))
                if verdict == "no":
                    return f"Desktop action blocked by user ({name})"
                if verdict == "always":
                    _ALWAYS_APPROVED.add(name)

        if name == "write_file":
            path = arguments.get("path", "")
            dangerous, reason = is_dangerous_file(path)
            if dangerous:
                if not confirm_action(f"Dangerous file modification: {reason}", f"File: {path}"):
                    return f"File write blocked by safety: {reason}"
            # Preview card + always-allow (kilocode style). yolo or a prior
            # 'always' for this tool skips the prompt entirely.
            if "write_file" not in _ALWAYS_APPROVED:
                preview = _preview_write_card(path, arguments.get("content", ""))
                verdict = approve(preview)
                if verdict == "no":
                    return "File write blocked by user (preview declined)"
                if verdict == "always":
                    _ALWAYS_APPROVED.add("write_file")

        if name == "mcp_call":
            # Servers opt into a per-call gate with `require_approval: true` in
            # their ~/.jebat/config.yaml entry; read-only servers run free.
            from jebat_cli_new import mcp_bridge

            if (
                mcp_bridge.server_requires_approval(str(arguments.get("server", "")))
                and "mcp_call" not in _ALWAYS_APPROVED
            ):
                preview = json.dumps(
                    {
                        "server": arguments.get("server"),
                        "tool": arguments.get("tool"),
                        "arguments": arguments.get("arguments", {}),
                    },
                    ensure_ascii=False,
                )[:400]
                verdict = approve(preview)
                if verdict == "no":
                    return "MCP call blocked by user (server requires approval)"
                if verdict == "always":
                    # Honor the verdict whoever answered: a host-supplied
                    # prompt returning "always" must stick for the session.
                    _ALWAYS_APPROVED.add("mcp_call")

    return _ext.after_tool(name, arguments, handler(arguments))
