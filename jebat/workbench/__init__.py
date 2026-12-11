"""JEBAT Workbench -- parallel worktrees, orchestration, sessions and bots.

The four pieces that make the desktop and the MCP server behave like one
agent IDE:

- worktrees   one isolated git worktree per task, with its own agent
- orchestrator a coordinator splits a task, workers run in parallel, results merge
- sessions    one conversation store shared by the CLI, the desktop and mobile
- bots        long-lived agents defined by SOUL.md/MEMORY.md, with schedules,
              triggers and Slack/Linear intake

Everything is filesystem-first (JSON/Markdown/SQLite under the JEBAT home) so
the desktop shell, the CLI and MCP clients all see the same state.
"""
