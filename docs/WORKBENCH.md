# Workbench

Parallel worktrees, orchestration, shared sessions and bots -- the four
surfaces the desktop app, the CLI, the MCP server and mobile all drive
through one implementation in `jebat/workbench/`.

```
desktop (Tauri)  --RPC-->  jebat --mode rpc  -->  RPCServer
                                                    |  session / worktree /
                                                    |  orchestrate / bot
CLI              --------->  jebat workbench ...  --+
MCP client       --------->  mcp__..._worktree_manage / orchestrate_run /
                             session_manage / bot_manage
```

State lives under the JEBAT home (override `JEBAT_WORKBENCH_HOME`):

```
~/.jebat/workbench/
├── worktrees/<id>.json     one record per worktree
├── runs/<run_id>.json      one record per orchestration run
├── sessions.db             SQLite (WAL): sessions + messages
└── bots/<slug>/
    ├── SOUL.md             identity (hand edited)
    ├── MEMORY.md           append-only lessons
    ├── bot.json            schedule, triggers, channel, model
    └── queue/*.json        inbound Slack/Linear/GitHub work items
```

## Worktrees -- `jebat/workbench/worktrees.py`

Each task gets its own git worktree on a `jebat/<id>` branch at
`<repo>/.jebat/worktrees/<id>`, so several agents edit one repo without
colliding on the index or the working tree.

```bash
jebat workbench worktree create --repo . --task "fix the parser"
jebat workbench worktree list
jebat workbench worktree diff <id>
jebat workbench worktree merge <id> --into main
jebat workbench worktree remove <id> --delete-branch
```

`diff` marks untracked files intent-to-add first, so a worker's new files
show up in the patch and the stat.

## Orchestration -- `jebat/workbench/orchestrator.py`

Coordinator -> workers, in four phases:

1. **plan**   the active provider splits the objective into N independent
   slices (`decompose`, strict JSON validated).
2. **run**    each slice executes in its own worktree through the real agent
   loop (`run_with_agent_loop`), in parallel threads.
3. **collect** worker answers, diffs and statuses land in the run record;
   one failing worker never kills the run (`status` becomes `partial`).
4. **merge**  finished worktrees can be merged back (`collect --merge`).

```bash
jebat workbench orchestrate plan --objective "ship the parser" --workers 3
jebat workbench orchestrate run  --objective "ship the parser" --workers 3
jebat workbench orchestrate status <run_id>
jebat workbench orchestrate collect <run_id> --merge
```

## Sessions -- `jebat/workbench/sessions.py`

One conversation store for every surface. The CLI resumes what the desktop
started, the desktop resumes what the CLI started, a phone client picks up
the same thread. Sessions are titled from their first user message.

```bash
jebat workbench session create --surface cli
jebat workbench session list
jebat workbench session resume <id> --surface desktop
jebat workbench session export <id>
```

## Bots -- `jebat/workbench/bots.py`

A bot is a directory: `SOUL.md` (who it is), `MEMORY.md` (what it learned),
`bot.json` (schedule, triggers, channel). `system_prompt(slug)` assembles
SOUL + the last 80 memory lines + task context.

```bash
jebat workbench bot create --name "Review Bot"
jebat workbench bot remember review-bot "check migration order first"
jebat workbench bot schedule review-bot --every 15m --prompt "check open PRs"
jebat workbench bot trigger  review-bot --source slack --event app_mention --prompt "answer it"
jebat workbench bot due
jebat workbench bot ran review-bot
```

`intake` matches inbound Slack/Linear/GitHub events to triggers and queues the
work; a runtime drains the queue (`bot drain`).

## Merge queue -- `jebat/workbench/merge_queue.py`

Finished worktrees land one at a time, in order, each rebased onto the
current tip before merging -- so a later merge never silently reverts an
earlier one. A conflict or a failing check blocks the queue at that entry
(main stays green); fix it, mark it skipped, and `process` resumes.

```bash
jebat workbench merge enqueue <worktree-id> --checks "pytest -q"
jebat workbench merge process
jebat workbench merge list
jebat workbench merge clear
```

Per-entry `--checks` is a shell command that must exit 0 in the rebased
worktree; `process` also takes a `checks(path) -> (ok, output)` callable
from Python. Queue state: `~/.jebat/workbench/queue/<repo-hash>.json`.

## MCP tools

| tool | tier | actions |
|---|---|---|
| `worktree_manage` | confirm | create, list, get, diff, commit, merge, remove |
| `orchestrate_run` | confirm | plan, run, status, list, collect, merge_enqueue, merge_process, merge_list, merge_clear |
| `session_manage` | auto | create, list, get, resume, rename, delete, export, history |
| `bot_manage` | confirm | create, list, get, prompt, remember, schedule, trigger, intake, drain, due, ran |

## Desktop

`desktop/ui/src/Workbench.tsx` -- four tabs (Worktrees, Orchestrate, Sessions,
Bots) in the left rail overlay, each calling `workbench(method, params)` from
`bridge.ts`, which the Rust shell forwards to the same RPC methods.

## Tests

`tests/workbench/` -- worktrees against real git repos, orchestrator planning
and failure isolation, session round-trips, bot files/schedules/intake.
