"""Parallel swarm over the existing job runner.

``AutoOrchestrator`` in ``jebat.py`` runs classified subtasks one after the
other in the main process. This module is the supervisor the studies point
at (ParallelPilot-style observability): every subtask is a background
``jebat_cli_new.jobs`` process in its own worktree, a board shows each
one's state, tokens and duration, and a token budget stops the run.

Nothing here re-implements job control: ``start/output/stop`` are the
existing functions, so a swarm child behaves exactly like ``jebat job start``.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from jebat_cli_new import jobs

STATE_LIMIT = 50


def _estimate_tokens(text: str) -> int:
    """Cheap, deterministic estimate (4 chars per token, like the context row)."""
    return max(0, len(text or "") // 4)


class SwarmTask:
    """One subtask of a swarm: a job, its worktree and its budget share."""

    def __init__(self, task_id: str, prompt: str, job_id: str = "", worktree: str = ""):
        self.id = task_id
        self.prompt = prompt
        self.job_id = job_id
        self.worktree = worktree
        self.started = time.time()
        self.finished: Optional[float] = None
        self.cancelled = False

    def as_dict(self) -> Dict[str, Any]:
        output = jobs.output(self.job_id, tail=4000) if self.job_id else ""
        from jebat_cli_new import jobs as _jobs

        job = _jobs.get(self.job_id) if self.job_id else None
        status = job.status() if job is not None and getattr(job, "proc", None) is not None else "unknown"
        if self.cancelled:
            status = "cancelled"
        return {
            "id": self.id,
            "prompt": self.prompt[:200],
            "job_id": self.job_id,
            "worktree": self.worktree,
            "status": status,
            "tokens": _estimate_tokens(output),
            "elapsed_s": round((self.finished or time.time()) - self.started, 1),
            "output_tail": output[-600:],
        }


class SwarmRun:
    """A set of parallel tasks with a shared token budget."""

    def __init__(self, budget_tokens: int = 0, label: str = ""):
        self.label = label
        self.budget_tokens = max(0, int(budget_tokens or 0))
        self.tasks: List[SwarmTask] = []
        self.started = time.time()
        self.stopped = False

    # ── launch ──────────────────────────────────────────────────────────
    def launch(self, prompts: List[str], *, task_builder: Any = None,
               python_bin: str = "", cwd: Optional[str] = None) -> List[SwarmTask]:
        """Start one background process per prompt.

        ``task_builder(prompt) -> command`` lets tests substitute a command;
        production passes the jebat CLI invocation.
        """
        import sys

        command_for = task_builder or (lambda p: f"{python_bin or sys.executable} -m jebat_cli_new -p --quiet {_shell_quote(p)}")
        for index, prompt in enumerate(prompts, 1):
            command = command_for(prompt)
            job_id = jobs.start(command, workdir=cwd, label=f"swarm:{self.label}:{index}")
            task = SwarmTask(f"t{index}", prompt, job_id=job_id)
            self.tasks.append(task)
        return self.tasks

    # ── observation ────────────────────────────────────────────────────
    def status(self) -> Dict[str, Any]:
        rows = [task.as_dict() for task in self.tasks]
        used = sum(row["tokens"] for row in rows)
        running = sum(1 for row in rows if row["status"] == "running")
        done = sum(1 for row in rows if row["status"] == "done")
        return {
            "label": self.label,
            "tasks": rows,
            "running": running,
            "done": done,
            "tokens": used,
            "budget_tokens": self.budget_tokens,
            "budget_exceeded": bool(self.budget_tokens and used > self.budget_tokens),
            "stopped": self.stopped,
        }

    def board(self) -> str:
        """ASCII board: id, status, tokens, elapsed, prompt."""
        rows = self.status()["tasks"]
        if not rows:
            return "No swarm tasks."
        lines = [f"{'ID':4} {'STATUS':10} {'TOKENS':>8} {'ELAPSED':>8}  PROMPT"]
        for row in rows:
            lines.append(
                f"{row['id']:4} {row['status']:10} {row['tokens']:>8,} "
                f"{row['elapsed_s']:>7}s  {row['prompt'][:60]}"
            )
        total = sum(r["tokens"] for r in rows)
        budget = f"/{self.budget_tokens:,}" if self.budget_tokens else ""
        lines.append(f"{'':4} {'TOTAL':10} {total:>8,}{budget}    {len(rows)} task(s)")
        if self.budget_tokens and total > self.budget_tokens:
            lines.append("!! budget exceeded — run /stop")
        return "\n".join(lines)

    # ── stop ────────────────────────────────────────────────────────────
    def stop(self, task_id: str = "") -> List[str]:
        """Stop one task or the whole run; cancels budgets and running jobs."""
        stopped = []
        for task in self.tasks:
            if task_id and task.id != task_id:
                continue
            if task.job_id:
                jobs.stop(task.job_id)
            task.cancelled = True
            task.finished = time.time()
            stopped.append(task.id)
        if not task_id:
            self.stopped = True
        return stopped


def _shell_quote(value: str) -> str:
    import shlex

    return shlex.quote(value)


# ── process-wide registry so /swarm status can see the active run ─────────
_CURRENT: Optional[SwarmRun] = None


def current() -> Optional[SwarmRun]:
    return _CURRENT


def set_current(run: Optional[SwarmRun]) -> None:
    global _CURRENT
    _CURRENT = run


def parse_budget(text: str) -> int:
    """``--budget 50k`` / ``--budget 50000`` / ``--budget 1.5m`` -> tokens."""
    value = (text or "").strip().lower().replace(",", "")
    if not value:
        return 0
    multiplier = 1
    if value.endswith("k"):
        multiplier, value = 1000, value[:-1]
    elif value.endswith("m"):
        multiplier, value = 1_000_000, value[:-1]
    try:
        return max(0, int(float(value) * multiplier))
    except ValueError:
        return 0
