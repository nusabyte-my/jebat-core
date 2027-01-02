"""Bridge the canonical CLI agent to JEBAT's shared async tool registry."""

from __future__ import annotations

import json
from functools import partial
from typing import Any

import anyio


def _load_registry() -> dict[str, Any]:
    """Load feature modules so the shared registry contains every available tool."""
    from jebat.core.agent_loop import AgentLoop
    from jebat.tools import TOOL_REGISTRY

    loader = AgentLoop.__new__(AgentLoop)
    loader._tools_imported = False
    loader._ensure_tools_imported()
    return TOOL_REGISTRY


PROMPT_DESC_MAX = 100


def _prompt_description(text: str, name: str) -> str:
    """One line, capped: the prompt inventory lists every tool, so a long
    description multiplies across the registry and can push the task itself
    out of the context budget. Full descriptions stay available via
    shared_tool_definitions() and the tool schema."""
    desc = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    if not desc:
        return f"Execute the {name} tool."
    if len(desc) > PROMPT_DESC_MAX:
        return desc[: PROMPT_DESC_MAX - 1].rstrip() + "…"
    return desc


def shared_tool_definitions() -> list[dict[str, Any]]:
    """Return shared registry tools in the CLI agent's definition format."""
    from jebat_cli_new import code_search, preferred_name
    definitions = [code_search.DEFINITION, preferred_name.DEFINITION]
    for name, tool in sorted(_load_registry().items()):
        if tool.handler is None:
            continue
        definitions.append(
            {
                "name": name,
                "description": tool.description.strip().splitlines()[0]
                if tool.description.strip()
                else f"Execute the {name} tool.",
                "parameters": ({"type": "object", "properties": tool.schema, "required": ["command"]}
                               if name == "shell_exec" and "command" in tool.schema else tool.schema),
            }
        )
    return definitions


def shared_tool_prompt() -> str:
    """Build a compact, model-readable inventory of shared tools."""
    lines = [
        "",
        "Additional JEBAT tools are available by registered name:",
    ]
    for definition in shared_tool_definitions():
        lines.append(f"- {definition['name']}: {_prompt_description(definition['description'], definition['name'])}")
    return "\n".join(lines)


def execute_shared_tool(name: str, arguments: dict[str, Any], *, yolo: bool) -> str:
    """Execute one shared tool from the synchronous CLI agent boundary."""
    if name == "shell_exec" and (not isinstance(arguments.get("command"), str) or not arguments["command"].strip()):
        return "Error: shell_exec requires a nonempty command. No command ran."
    if name == "find_code":
        from jebat_cli_new.code_search import search
        return search(arguments.get("query"))
    if name == "preferred_name":
        from jebat_cli_new.preferred_name import preference
        return preference(arguments.get("action", "get"), arguments.get("name"))

    from jebat.tools import call_tool, classify_tool_call

    registry = _load_registry()
    tool = registry.get(name)
    if tool is None or tool.handler is None:
        return f"Unknown shared tool: {name}"

    from jebat_cli_new.safety import CONFIRM_HOOK, confirm_action
    from jebat_cli_new.session_screen import current_screen
    from jebat_cli_new.commit_review import ReviewStopped, review, review_shell
    screen = current_screen.get()
    reviewed = False
    if screen and screen.active:
        try:
            if name == 'git_commit':
                message = review(screen, arguments.get('message') or '', amend=arguments.get('amend', False))
                arguments = dict(arguments, message=message)
                reviewed = True
            elif name == 'shell_exec':
                command, reviewed = review_shell(screen, arguments['command'], arguments.get('workdir'))
                if reviewed:
                    arguments = dict(arguments, command=command)
            if reviewed and screen.reader:
                from jebat_cli_new.tool_cards import display_text
                activity = screen.reader.busy.get('activity')
                if activity and activity.running:
                    activity.source = display_text(arguments.get('message') or arguments.get('command'))
        except ReviewStopped as exc:
            return f'Tool call cancelled: {exc}'

    if not yolo and (not reviewed or CONFIRM_HOOK is not None) and classify_tool_call(name, arguments) != "auto":

        detail = json.dumps(arguments, ensure_ascii=False)
        if name in ("shell_exec", "execute_code"):
            field = "command" if name == "shell_exec" else "code"
            other = {key: value for key, value in arguments.items() if key != field}
            detail = str(arguments.get(field, "")) + ("\n" + json.dumps(other, ensure_ascii=False) if other else "")
        screen = current_screen.get()
        if CONFIRM_HOOK is None and screen and screen.active:
            allowed = screen.approve(name, arguments, detail)
        else:
            allowed = confirm_action(f"Run tool '{name}'", detail)
        if not allowed:
            return "Tool call cancelled by user."

    async def invoke() -> Any:
        if name == 'shell_exec' and screen and screen.active and screen.reader:
            from jebat.features.shell.shell_tools import terminal_output
            token = terminal_output.set(screen.reader.busy['activity'].stream_line)
            try:
                return await call_tool(name, **arguments)
            finally:
                terminal_output.reset(token)
        return await call_tool(name, **arguments)

    try:
        if (name in ("shell_exec", "execute_code", "search_web", "web_search", "web_extract", "web_fetch",
                     "browser_navigate", "browser_snapshot", "git_commit", "git_push", "git_diff", "file_read")
                and screen and screen.active and screen.reader):
            result = screen.reader.run_command(name, arguments, partial(anyio.run, invoke))
        else:
            result = anyio.run(invoke)
    except (KeyError, RuntimeError, TypeError, ValueError, OSError) as exc:
        return f"Tool error ({name}): {exc}"
    if name == "shell_exec":
        from jebat.features.shell.shell_tools import TerminalResult
        if isinstance(result, TerminalResult):
            return f"{result.stdout}{result.stderr}\n[exit {result.exit_code}]"
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False, default=str)
