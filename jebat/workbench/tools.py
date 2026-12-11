"""Workbench tools -- parallel worktrees, orchestration, sessions and bots over MCP.

The same four surfaces the desktop drives through RPC, exposed to any MCP
client (Claude Code, Cursor, VS Code, jebat itself):

- worktree_manage  -> create/list/get/diff/commit/merge/remove isolated worktrees
- orchestrate_run  -> plan/run/status/list/collect a coordinator -> workers run
- session_manage   -> create/list/resume/rename/export shared conversations
- bot_manage       -> SOUL/MEMORY bots, schedules, triggers, Slack/Linear intake

Reads stay auto; anything that writes files, runs an agent or merges code is
confirm tier.
"""

from __future__ import annotations

from typing import Any, Dict

from jebat.tools import register_tool


@register_tool(
    "worktree_manage",
    schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["create", "list", "get", "diff", "commit", "merge", "remove"]},
            "repo": {"type": "string", "description": "Repository path (default: cwd)"},
            "id": {"type": "string", "description": "Worktree id, for get/diff/commit/merge/remove"},
            "task": {"type": "string", "description": "What the agent will do in this worktree"},
            "base": {"type": "string", "description": "Commit-ish to branch from (default HEAD)"},
            "stat_only": {"type": "boolean", "description": "diff: summary instead of the patch"},
            "message": {"type": "string", "description": "commit message"},
            "into": {"type": "string", "description": "merge target branch (default: current)"},
            "delete_branch": {"type": "boolean", "description": "remove: also delete the branch"},
        },
        "required": ["action"],
    },
    safety_tier="confirm",
    timeout=120,
    description="Manage parallel git worktrees: each task gets its own isolated "
                "checkout and branch so several agents work one repo without conflicts. "
                "Actions: create, list, get, diff, commit, merge, remove.",
)
async def worktree_manage(**kwargs: Any) -> Dict[str, Any]:
    from jebat.workbench import worktrees

    action = kwargs.get("action") or "list"
    wid = str(kwargs.get("id") or "")
    if action == "create":
        return worktrees.create(str(kwargs.get("repo") or "."), task=str(kwargs.get("task") or ""),
                                base=str(kwargs.get("base") or "HEAD"))
    if action == "list":
        return {"worktrees": worktrees.list_worktrees(kwargs.get("repo") or None)}
    if action == "get":
        return worktrees.get(wid)
    if action == "diff":
        return {"diff": worktrees.diff(wid, stat_only=bool(kwargs.get("stat_only")))}
    if action == "commit":
        return {"commit": worktrees.commit(wid, kwargs.get("message") or None)}
    if action == "merge":
        return worktrees.merge(wid, str(kwargs.get("into") or ""))
    if action == "remove":
        return worktrees.remove(wid, delete_branch=bool(kwargs.get("delete_branch")))
    raise ValueError(f"unknown worktree action: {action}")


@register_tool(
    "orchestrate_run",
    schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["plan", "run", "status", "list", "collect",
                                                  "merge_enqueue", "merge_process", "merge_list", "merge_clear"]},
            "objective": {"type": "string", "description": "The whole task, for plan/run"},
            "repo": {"type": "string", "description": "Repository path (default: cwd)"},
            "workers": {"type": "integer", "minimum": 2, "maximum": 8},
            "tasks": {"type": "array", "items": {"type": "string"}, "description": "Skip planning: exact slices"},
            "run_id": {"type": "string"},
            "merge": {"type": "boolean", "description": "collect: merge finished worktrees"},
            "worktree": {"type": "string", "description": "merge_enqueue: worktree id"},
            "into": {"type": "string", "description": "merge_enqueue: target branch (default: current)"},
            "checks": {"type": "string", "description": "merge_enqueue: shell command that must exit 0 before merging"},
        },
        "required": ["action"],
    },
    safety_tier="confirm",
    timeout=300,
    description="Coordinator -> workers orchestration: plan splits an objective into "
                "independent slices, run executes each in its own worktree in parallel, "
                "status/list/collect return the results (optionally merging them). "
                "merge_* land worktrees one at a time in order: enqueue, process, list, clear.",
)
async def orchestrate_run(**kwargs: Any) -> Dict[str, Any]:
    from jebat_cli_new.rpc import RPCServer
    from jebat.workbench import orchestrator

    action = kwargs.get("action") or "list"
    if action in ("list", "status", "collect"):
        if action == "list":
            return {"runs": orchestrator.list_runs()}
        if action == "status":
            return orchestrator.status(str(kwargs.get("run_id") or ""))
        return orchestrator.collect(str(kwargs.get("run_id") or ""), merge=bool(kwargs.get("merge")))
    # plan/run/merge_* need the provider registry or the merge lock: reuse the
    # RPC implementation so both surfaces share one code path.
    class _NS:
        yolo = False
        plan = False

    server = RPCServer(_NS())
    params = {"action": action, "objective": kwargs.get("objective") or "",
              "workers": kwargs.get("workers") or 3, "tasks": kwargs.get("tasks"),
              "repo": kwargs.get("repo") or ".", "worktree": kwargs.get("worktree") or "",
              "into": kwargs.get("into") or "", "checks": kwargs.get("checks") or ""}
    return server.orchestrate(params)


@register_tool(
    "session_manage",
    schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["create", "list", "get", "resume", "rename", "delete", "export", "history"]},
            "id": {"type": "string"},
            "title": {"type": "string"},
            "surface": {"type": "string", "enum": ["cli", "desktop", "mobile", "mcp", "bot"]},
            "limit": {"type": "integer"},
        },
        "required": ["action"],
    },
    safety_tier="auto",
    timeout=30,
    description="Shared conversation sessions: create, list, get, resume (open a "
                "session started on another surface), rename, delete, export, history. "
                "The same store backs the CLI, the desktop and mobile.",
)
async def session_manage(**kwargs: Any) -> Dict[str, Any]:
    from jebat.workbench.sessions import SessionStore

    store = SessionStore()
    action = kwargs.get("action") or "list"
    sid = str(kwargs.get("id") or "")
    if action == "create":
        return store.create(title=str(kwargs.get("title") or ""), surface=str(kwargs.get("surface") or "mcp"))
    if action == "list":
        return {"sessions": store.list(limit=int(kwargs.get("limit") or 20))}
    if action == "get":
        return store.get(sid) or {}
    if action == "resume":
        return store.resume(sid, str(kwargs.get("surface") or "mcp"))
    if action == "rename":
        return store.rename(sid, str(kwargs.get("title") or ""))
    if action == "delete":
        return {"deleted": store.delete(sid)}
    if action == "export":
        return store.export(sid)
    if action == "history":
        return {"messages": store.history(sid, limit=int(kwargs.get("limit") or 40))}
    raise ValueError(f"unknown session action: {action}")


@register_tool(
    "bot_manage",
    schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["create", "list", "get", "prompt", "remember", "schedule", "trigger", "intake", "drain", "due", "ran"]},
            "slug": {"type": "string"},
            "name": {"type": "string"},
            "note": {"type": "string", "description": "remember: the durable lesson"},
            "every": {"type": "string", "enum": ["15m", "1h", "6h", "24h"], "description": "schedule interval (omit to stop)"},
            "prompt": {"type": "string"},
            "source": {"type": "string", "enum": ["slack", "linear", "github", "webhook"]},
            "event": {"type": "string"},
            "payload": {"type": "object"},
            "extra": {"type": "string", "description": "prompt: extra task context"},
        },
        "required": ["action"],
    },
    safety_tier="confirm",
    timeout=60,
    description="Long-lived SOUL.md/MEMORY.md bots: create, list, get, prompt "
                "(assembled system prompt), remember, schedule, trigger, intake "
                "(Slack/Linear/GitHub events), drain, due, ran.",
)
async def bot_manage(**kwargs: Any) -> Dict[str, Any]:
    from jebat.workbench import bots

    action = kwargs.get("action") or "list"
    slug = str(kwargs.get("slug") or "")
    if action == "create":
        return bots.create(str(kwargs.get("name") or "Bot"), slug=slug or None)
    if action == "list":
        return {"bots": bots.list_bots()}
    if action == "get":
        return bots.load(slug)
    if action == "prompt":
        return {"system": bots.system_prompt(slug, str(kwargs.get("extra") or ""))}
    if action == "remember":
        return bots.remember(slug, str(kwargs.get("note") or ""))
    if action == "schedule":
        return bots.set_schedule(slug, kwargs.get("every") or None, str(kwargs.get("prompt") or ""))
    if action == "trigger":
        return bots.add_trigger(slug, str(kwargs.get("source") or ""), str(kwargs.get("event") or ""),
                                str(kwargs.get("prompt") or ""))
    if action == "intake":
        return bots.intake(slug, str(kwargs.get("source") or ""), str(kwargs.get("event") or ""),
                           kwargs.get("payload") or {})
    if action == "drain":
        return {"items": bots.drain(slug)}
    if action == "due":
        return {"bots": bots.due_scheduled()}
    if action == "ran":
        return bots.mark_ran(slug)
    raise ValueError(f"unknown bot action: {action}")
