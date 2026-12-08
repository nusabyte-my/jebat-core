"""The REPL's /agents command: see and create subagents.

    /agents              the subagents running in this session, if any
    /agents <goal>       create one: a subagent runs the goal in isolation and
                         its summary comes back here

Creation goes through the same ``delegate_task`` tool the agent uses, so the
REPL and the model create agents one way -- never a second path. The tool is
confirm-tier, so the REPL asks before it spends tokens.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from .ui import command

if TYPE_CHECKING:  # pragma: no cover
    from .repl_loop import ReplLoop

# The REPL's own bounds on delegation: a goal gets ten iterations and two minutes,
# at most three subagents run together, and one command asks for at most three.
SUBAGENT_MAX_ITERATIONS = 10
SUBAGENT_TIMEOUT_S = 120
MAX_CONCURRENT = 3
MAX_PARALLEL_AGENTS = 3


@command("agents", "List or create subagents: /agents [goal]")
def cmd_agents(repl: "ReplLoop", arg: str) -> None:
    import jebat.core.delegation  # noqa: F401 -- registers delegate_task on first use
    from ..tools import get_tool
    tool = get_tool("delegate_task")
    if tool is None:
        repl.say("  delegate_task is not available in this build.", style="yellow")
        return
    if not arg:
        repl.say("  /agents <goal> creates a subagent that runs the goal in isolation.", style="dim")
        repl.say("  It can read, run tools and report back; parallel goals: /agents a; b", style="dim")
        return
    goals = [g.strip() for g in arg.split(";") if g.strip()]
    if len(goals) > MAX_PARALLEL_AGENTS:
        repl.say(f"  at most {MAX_PARALLEL_AGENTS} subagents at once ({len(goals)} asked).", style="yellow")
        return
    if not repl._confirm(f"create {len(goals)} subagent(s)?"):
        repl.say("  cancelled.", style="yellow")
        return
    # Every subagent is bounded: its own iterations and wall clock, and at most
    # MAX_CONCURRENT running together -- delegation fans out, it never forks free.
    limits: dict = {"max_iterations": SUBAGENT_MAX_ITERATIONS, "timeout": SUBAGENT_TIMEOUT_S}
    args: dict = {"goal": goals[0], **limits}
    if len(goals) > 1:
        args = {
            "goal": goals[0],
            "parallel_tasks": [{"goal": g} for g in goals],
            "max_concurrent": MAX_CONCURRENT,
            **limits,
        }
    try:
        result = asyncio.run(tool["handler"](**args))
    except Exception as e:  # a subagent failure is reported, never fatal
        repl.say(f"  subagent failed: {e}", style="red")
        return
    repl.say(f"  {result}", style="dim")
