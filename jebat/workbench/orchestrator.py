"""Orchestrator -- a coordinator splits a task, workers run in parallel worktrees.

A run is a JSON record on disk (`~/.jebat/workbench/runs/<run_id>.json`) plus
one worktree per worker:

1. PLAN      the coordinator asks a provider to split the objective into N
             independent slices (or takes slices from the caller).
2. EXEC      each worker runs its slice inside its own worktree, through a
             `runner` callable the caller supplies (the CLI wires it to the
             agent loop; tests pass a fake).
3. COLLECT   worker answers, diffs and status land back in the run record.
4. MERGE     a worker's worktree can be merged into the base branch afterwards.

The module never imports a provider itself, so it stays testable and the
orchestration policy lives in one place.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from jebat.workbench import worktrees

MAX_WORKERS = 8
Runner = Callable[[str, Dict[str, Any]], str]


class OrchestratorError(RuntimeError):
    pass


def _runs_dir() -> Path:
    path = worktrees.workbench_home() / "runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _run_path(run_id: str) -> Path:
    if not run_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in run_id):
        raise OrchestratorError(f"invalid run id: {run_id!r}")
    return _runs_dir() / f"{run_id}.json"


def _save(run: Dict[str, Any]) -> None:
    _run_path(run["run_id"]).write_text(json.dumps(run, indent=2), encoding="utf-8")


def _load(run_id: str) -> Dict[str, Any]:
    path = _run_path(run_id)
    if not path.is_file():
        raise OrchestratorError(f"unknown run: {run_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def decompose(objective: str, workers: int, *, complete: Callable[[str], str]) -> List[str]:
    """Ask the coordinator model for N independent slices; strict JSON back.

    `complete(prompt) -> text` is the caller's provider call, so this module
    owns the prompt and the validation but not the model.
    """
    if workers < 2 or workers > MAX_WORKERS:
        raise OrchestratorError(f"workers must be 2..{MAX_WORKERS}")
    prompt = (
        f"Split the objective into exactly {workers} independent, self-contained slices. "
        "Each slice must have a distinct scope and must not need another slice's output. "
        "Do not assign two workers to edit the same file. Preserve the whole objective. "
        'Return only JSON: {"tasks": ["..."]}.\n\n'
        f"OBJECTIVE:\n{objective}"
    )
    text = complete(prompt)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise OrchestratorError("coordinator did not return JSON")
    try:
        tasks = json.loads(text[start:end + 1]).get("tasks")
    except json.JSONDecodeError as exc:
        raise OrchestratorError(f"coordinator JSON is invalid: {exc}") from exc
    if not isinstance(tasks, list) or len(tasks) != workers:
        raise OrchestratorError(f"expected {workers} slices, got {tasks!r}")
    cleaned = [str(t).strip() for t in tasks]
    if any(not t for t in cleaned):
        raise OrchestratorError("coordinator returned an empty slice")
    return cleaned


def start(
    repo: str | Path,
    objective: str,
    *,
    runner: Runner,
    tasks: Optional[List[str]] = None,
    workers: int = 3,
    base: str = "HEAD",
    deadline_seconds: Optional[float] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Run the whole loop and return the final run record.

    `tasks` skips planning (useful for tests and for a caller that already
    decomposed the objective). `runner(slice, context) -> answer` executes one
    slice; context carries the worktree record, the run id and the slice index.
    """
    if workers < 2 or workers > MAX_WORKERS:
        raise OrchestratorError(f"workers must be 2..{MAX_WORKERS}")
    if tasks is None:
        raise OrchestratorError("tasks are required here: call decompose() with the coordinator first")
    if len(tasks) != workers:
        raise OrchestratorError(f"expected {workers} tasks, got {len(tasks)}")
    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    started = time.monotonic()
    deadline = started + deadline_seconds if deadline_seconds else None
    run: Dict[str, Any] = {
        "run_id": run_id,
        "objective": objective,
        "repo": str(repo),
        "status": "running",
        "workers": [
            {"index": i, "task": task, "status": "queued", "worktree": None,
             "answer": None, "diff_stat": "", "error": None}
            for i, task in enumerate(tasks)
        ],
        "started_at": time.time(),
    }
    _save(run)
    lock = threading.Lock()

    def _save_locked() -> None:
        with lock:
            _save(run)

    def work(index: int, task: str) -> None:
        if cancel_event and cancel_event.is_set():
            run["workers"][index]["status"] = "cancelled"
            _save_locked()
            return
        if deadline is not None and time.monotonic() > deadline:
            run["workers"][index].update(status="failed", error="deadline exceeded")
            _save_locked()
            return
        record = None
        try:
            record = worktrees.create(repo, task=task, base=base)
            run["workers"][index].update(worktree=record["id"], status="running")
            _save_locked()
            answer = runner(task, {"run_id": run_id, "worktree": record, "index": index, "workers": workers})
            diff_stat = ""
            try:
                diff_stat = worktrees.diff(record["id"], stat_only=True).strip().splitlines()[-1] if worktrees.diff(record["id"], stat_only=True).strip() else ""
            except worktrees.WorktreeError:
                pass
            run["workers"][index].update(status="completed", answer=answer, diff_stat=diff_stat)
        except Exception as exc:  # noqa: BLE001 -- a worker failure must not kill the run
            run["workers"][index].update(status="failed", error=f"{type(exc).__name__}: {exc}")
        finally:
            _save_locked()

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(work, i, t) for i, t in enumerate(tasks)]
        for future in concurrent.futures.as_completed(futures):
            future.result()

    statuses = {w["status"] for w in run["workers"]}
    run["status"] = "cancelled" if "cancelled" in statuses else ("failed" if statuses == {"failed"} else ("partial" if "failed" in statuses else "completed"))
    run["finished_at"] = time.time()
    run["elapsed_seconds"] = round(time.monotonic() - started, 2)
    _save_locked()
    return run


def status(run_id: str) -> Dict[str, Any]:
    return _load(run_id)


def list_runs(limit: int = 20) -> List[Dict[str, Any]]:
    runs: List[Dict[str, Any]] = []
    for path in _runs_dir().glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        runs.append({"run_id": data.get("run_id"), "objective": data.get("objective"), "status": data.get("status"),
                     "workers": len(data.get("workers") or []), "started_at": data.get("started_at")})
    runs.sort(key=lambda r: r.get("started_at") or 0, reverse=True)
    return runs[:limit]


def collect(run_id: str, merge: bool = False) -> Dict[str, Any]:
    """Final answers per worker; optionally merge each completed worktree."""
    run = _load(run_id)
    merged: List[Dict[str, Any]] = []
    if merge:
        for worker in run["workers"]:
            if worker.get("status") == "completed" and worker.get("worktree"):
                try:
                    merged.append(worktrees.merge(worker["worktree"]))
                except worktrees.WorktreeError as exc:
                    merged.append({"id": worker["worktree"], "error": str(exc)})
    return {
        "run_id": run_id,
        "status": run.get("status"),
        "workers": [
            {"index": w["index"], "task": w["task"], "status": w["status"], "worktree": w.get("worktree"),
             "answer": w.get("answer"), "diff_stat": w.get("diff_stat"), "error": w.get("error")}
            for w in run["workers"]
        ],
        "merged": merged,
    }
