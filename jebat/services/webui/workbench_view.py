"""Read-only workbench and background-job views for the WebUI.

Nothing here spawns work: the dashboard reads the records the CLI's own
workbench (``jebat workbench worktree``) and job runner (``jebat_cli_new.jobs``)
already keep, so the WebUI cannot drift into a second process manager.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

MAX_JOBS = 50
MAX_LINES = 200


def workbench_state() -> Dict[str, Any]:
    """Worktrees, runs and the merge queue as the CLI left them on disk."""
    try:
        from jebat.workbench import worktrees as wt
    except Exception as exc:  # noqa: BLE001
        return {"worktrees": [], "runs": [], "queue": [], "error": str(exc)}
    try:
        trees = wt.list_worktrees(include_removed=False)
    except Exception:  # noqa: BLE001
        trees = []
    home = Path(os.environ.get("JEBAT_WORKBENCH_HOME") or Path.home() / ".jebat" / "workbench")
    runs: List[Dict[str, Any]] = []
    runs_dir = home / "runs"
    if runs_dir.is_dir():
        for path in sorted(runs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:10]:
            try:
                runs.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    queue: List[Dict[str, Any]] = []
    try:
        from jebat.workbench import merge_queue
        queue = merge_queue.list_queue(".")
    except Exception:  # noqa: BLE001
        queue = []
    return {"worktrees": trees, "runs": runs, "queue": queue}


def jobs_state(tail: int = 2000) -> Dict[str, Any]:
    """Every job in this process plus logs left by earlier sessions."""
    try:
        from jebat_cli_new import jobs
    except Exception as exc:  # noqa: BLE001
        return {"jobs": [], "error": str(exc)}
    items: List[Dict[str, Any]] = []
    for job in list(jobs._JOBS.values())[:MAX_JOBS]:
        items.append({
            "id": job.id,
            "command": job.command,
            "status": job.status(),
            "started": job.started,
            "output": _tail(job.out_path, tail),
        })
    try:
        jobs_dir = jobs._jobs_dir()
    except Exception:  # noqa: BLE001
        jobs_dir = None
    if jobs_dir is not None and jobs_dir.is_dir():
        known = {j["id"] for j in items}
        for log in sorted(jobs_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:MAX_JOBS]:
            job_id = log.stem
            if job_id in known:
                continue
            items.append({
                "id": job_id,
                "command": "(previous session)",
                "status": "unknown (previous session)",
                "started": log.stat().st_mtime,
                "output": _tail(log, tail),
            })
    return {"jobs": items[:MAX_JOBS]}


def _tail(path: Path, limit: int) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-max(0, min(limit, 20000)):]
