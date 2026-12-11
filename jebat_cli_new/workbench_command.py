"""`jebat workbench ...` -- the desktop surfaces from the terminal.

    jebat workbench worktree create --repo . --task "fix the parser"
    jebat workbench worktree list
    jebat workbench orchestrate run --objective "..." --workers 3
    jebat workbench session list
    jebat workbench session resume <id> --surface cli
    jebat workbench bot create --name "Review Bot"
    jebat workbench bot remember <slug> "lesson"
    jebat workbench bot schedule <slug> --every 15m --prompt "check PRs"

Each verb maps 1:1 onto the RPC methods (`session`, `worktree`, `orchestrate`,
`bot`), so the CLI, the desktop and MCP share one implementation.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List


def _print(payload: Any) -> None:
    print(json.dumps(payload, indent=2, default=str))


def _server():
    from jebat_cli_new.rpc import RPCServer

    class _NS:
        yolo = False
        plan = False

    return RPCServer(_NS())


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jebat workbench", description="Worktrees, orchestration, sessions and bots.")
    groups = parser.add_subparsers(dest="group", required=True)

    wt = groups.add_parser("worktree", help="parallel git worktrees")
    wt.add_argument("action", choices=["create", "list", "get", "diff", "commit", "merge", "remove"])
    wt.add_argument("id", nargs="?", default="")
    wt.add_argument("--repo", default=".")
    wt.add_argument("--task", default="")
    wt.add_argument("--base", default="HEAD")
    wt.add_argument("--into", default="")
    wt.add_argument("--message", default="")
    wt.add_argument("--delete-branch", action="store_true")

    orch = groups.add_parser("orchestrate", help="coordinator -> parallel workers")
    orch.add_argument("action", choices=["plan", "run", "status", "list", "collect"])
    orch.add_argument("--objective", default="")
    orch.add_argument("--repo", default=".")
    orch.add_argument("--workers", type=int, default=3)
    orch.add_argument("--run-id", default="")
    orch.add_argument("--merge", action="store_true")

    mq = groups.add_parser("merge", help="land worktrees one at a time, in order")
    mq.add_argument("action", choices=["enqueue", "process", "list", "clear"])
    mq.add_argument("worktree", nargs="?", default="")
    mq.add_argument("--repo", default=".")
    mq.add_argument("--into", default="")
    mq.add_argument("--checks", default="", help="shell command that must exit 0 before merging")
    mq.add_argument("--limit", type=int, default=20)

    sess = groups.add_parser("session", help="shared conversations across surfaces")
    sess.add_argument("action", choices=["create", "list", "get", "resume", "rename", "delete", "export", "history"])
    sess.add_argument("id", nargs="?", default="")
    sess.add_argument("--title", default="")
    sess.add_argument("--surface", default="cli")
    sess.add_argument("--limit", type=int, default=20)

    bot = groups.add_parser("bot", help="SOUL/MEMORY bots")
    bot.add_argument("action", choices=["create", "list", "get", "prompt", "remember", "schedule", "trigger", "intake", "drain", "due", "ran"])
    bot.add_argument("slug", nargs="?", default="")
    bot.add_argument("note", nargs="?", default="")
    bot.add_argument("--name", default="Bot")
    bot.add_argument("--every", default=None, choices=["15m", "1h", "6h", "24h"])
    bot.add_argument("--prompt", default="")
    bot.add_argument("--source", default="")
    bot.add_argument("--event", default="")
    return parser


def run_workbench_command(argv: List[str]) -> int:
    args = _parser().parse_args(argv)
    server = _server()
    try:
        if args.group == "worktree":
            _print(server.worktree({
                "action": args.action, "id": args.id, "repo": args.repo, "task": args.task,
                "base": args.base, "into": args.into, "message": args.message,
                "delete_branch": args.delete_branch,
            }))
        elif args.group == "orchestrate":
            _print(server.orchestrate({
                "action": args.action, "objective": args.objective, "repo": args.repo,
                "workers": args.workers, "run_id": args.run_id, "merge": args.merge,
            }))
        elif args.group == "merge":
            _print(server.orchestrate({
                "action": f"merge_{args.action}", "repo": args.repo, "worktree": args.worktree,
                "into": args.into, "checks": args.checks, "limit": args.limit,
            }))
        elif args.group == "session":
            _print(server.session({
                "action": args.action, "id": args.id, "title": args.title,
                "surface": args.surface, "limit": args.limit,
            }))
        else:
            _print(server.bot({
                "action": args.action, "slug": args.slug, "note": args.note, "name": args.name,
                "every": args.every, "prompt": args.prompt, "source": args.source, "event": args.event,
            }))
    except Exception as exc:  # noqa: BLE001 -- CLI: one clean error line
        print(f"workbench: {exc}", file=sys.stderr)
        return 1
    return 0
