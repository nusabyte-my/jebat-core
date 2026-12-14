"""Merge queue -- land finished worktrees one at a time, in order.

Parallel workers finish at unpredictable moments; merging them as they
finish races the index and can land a broken main. The queue serializes it:

    enqueue -> process -> (rebase onto main) -> (run checks) -> merge -> next

Each entry is retried against the *current* main: a worktree enqueued
earlier is rebased on the tip before merging, so a later merge never
silently reverts an earlier one. A conflict or a failing check blocks the
queue at that entry (main stays green) instead of merging garbage; the
entry keeps its state so the owner can fix it and resume.

State: ~/.jebat/workbench/queue/<repo-hash>.json  (one queue per repo)
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from jebat.workbench import worktrees

Check = Callable[[Path], "tuple[bool, str]"]

STATES = ("queued", "merging", "merged", "conflict", "check_failed", "skipped")


class MergeQueueError(RuntimeError):
    pass


def _queue_path(repo: Path) -> Path:
    root = worktrees._repo_root(repo)
    return worktrees.workbench_home() / "queue" / f"{worktrees.repo_key(root)}.json"


def _load(repo: Path) -> Dict[str, Any]:
    path = _queue_path(repo)
    if not path.is_file():
        return {"repo": str(worktrees._repo_root(repo)), "entries": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _save(repo: Path, queue: Dict[str, Any]) -> None:
    path = _queue_path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(queue, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def enqueue(repo: str | Path, worktree_id: str, into: str = "", checks: str = "") -> Dict[str, Any]:
    """Append a worktree to the repo's queue (idempotent per worktree)."""
    worktrees.get(worktree_id)  # existence + id validation
    queue = _load(Path(repo))
    if any(e["worktree"] == worktree_id and e["state"] in ("queued", "merging", "conflict", "check_failed")
           for e in queue["entries"]):
        raise MergeQueueError(f"{worktree_id} is already queued")
    entry = {"worktree": worktree_id, "into": into, "checks": checks,
             "state": "queued", "reason": "", "enqueued_at": time.time(), "merged_at": None}
    queue["entries"].append(entry)
    _save(Path(repo), queue)
    return entry


def list_queue(repo: str | Path = ".") -> List[Dict[str, Any]]:
    return _load(Path(repo))["entries"]


def _shell_checks(command: str) -> Check:
    def check(path: Path) -> "tuple[bool, str]":
        if not command.strip():
            return True, ""
        result = subprocess.run(command, shell=True, cwd=path, capture_output=True, text=True, timeout=1800)
        output = (result.stdout + result.stderr).strip()
        return result.returncode == 0, output[-2000:]
    return check


def process(repo: str | Path, checks: Optional[Check] = None, limit: int = 20) -> Dict[str, Any]:
    """Merge queued entries in order until one blocks or the queue is empty.

    `checks(path) -> (ok, output)` runs in the candidate worktree after the
    rebase; a per-entry `checks` shell command from `enqueue` takes
    precedence. Returns per-entry outcomes plus whether the queue stopped.
    """
    root = Path(worktrees._repo_root(Path(repo)))
    outcomes: List[Dict[str, Any]] = []
    stopped = False
    with worktrees._merge_lock(root):
        queue = _load(root)
        for entry in queue["entries"]:
            if len(outcomes) >= limit:
                break
            if entry["state"] != "queued":
                continue
            entry["state"] = "merging"
            _save(root, queue)
            target = entry.get("into") or _current_branch(root)
            worktree = worktrees.get(entry["worktree"])
            path = Path(worktree["path"])
            try:
                # 1. rebase the worktree onto the current target tip
                rebase = subprocess.run(["git", "rebase", target], cwd=path,
                                        capture_output=True, text=True, timeout=600)
                if rebase.returncode:
                    subprocess.run(["git", "rebase", "--abort"], cwd=path, capture_output=True)
                    entry.update(state="conflict", reason=(rebase.stderr or rebase.stdout).strip()[-1500:])
                    stopped = True
                    outcomes.append(dict(entry))
                    _save(root, queue)
                    break
                # 2. checks run in the rebased worktree
                check = _shell_checks(entry.get("checks") or "") if entry.get("checks") else checks
                if check is not None:
                    ok, output = check(path)
                    if not ok:
                        entry.update(state="check_failed", reason=output[-1500:])
                        stopped = True
                        outcomes.append(dict(entry))
                        _save(root, queue)
                        break
                # 3. merge on the target branch
                if _current_branch(root) != target:
                    subprocess.run(["git", "checkout", target], cwd=root, check=True, capture_output=True)
                result = subprocess.run(["git", "merge", "--no-ff", worktree["branch"],
                                         "-m", f"merge {worktree['branch']}"],
                                        cwd=root, capture_output=True, text=True, timeout=600)
                if result.returncode:
                    subprocess.run(["git", "merge", "--abort"], cwd=root, capture_output=True)
                    entry.update(state="conflict", reason=(result.stderr or result.stdout).strip()[-1500:])
                    stopped = True
                    outcomes.append(dict(entry))
                    _save(root, queue)
                    break
                worktrees.update(entry["worktree"], state="merged", merged_into=target, merged_at=time.time())
                entry.update(state="merged", merged_at=time.time(), reason="")
                outcomes.append(dict(entry))
                _save(root, queue)
            except Exception as exc:  # noqa: BLE001 -- one bad entry must not lose the queue
                entry.update(state="check_failed", reason=f"{type(exc).__name__}: {exc}")
                outcomes.append(dict(entry))
                _save(root, queue)
                stopped = True
                break
    return {"processed": outcomes, "stopped": stopped,
            "remaining": sum(1 for e in _load(root)["entries"] if e["state"] == "queued")}


def _current_branch(root: Path) -> str:
    branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root,
                            capture_output=True, text=True).stdout.strip()
    if not branch or branch == "HEAD":
        raise MergeQueueError("repo is on a detached HEAD; check out a branch first")
    return branch


def clear(repo: str | Path = ".", only_finished: bool = True) -> Dict[str, Any]:
    """Drop merged/skipped entries (or the whole queue with only_finished=False)."""
    root = Path(repo)
    queue = _load(root)
    before = len(queue["entries"])
    if only_finished:
        queue["entries"] = [e for e in queue["entries"] if e["state"] not in ("merged", "skipped")]
    else:
        queue["entries"] = []
    _save(root, queue)
    return {"removed": before - len(queue["entries"]), "remaining": len(queue["entries"])}
