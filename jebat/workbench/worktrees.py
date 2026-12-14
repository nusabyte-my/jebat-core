"""Parallel worktrees -- one isolated git worktree per task, with its own agent.

A workspace is a git worktree on a dedicated branch plus a JSON record:

    ~/.jebat/workbench/worktrees/<id>.json   metadata (repo, path, branch, task)
    <repo>/.jebat/worktrees/<id>/            the worktree itself

Agents run inside their own worktree, so two agents editing the same repo never
fight over the index or the working tree. The record is the single source of
truth: the desktop lists it, the MCP tools act on it, and removal goes through
git so the repo's worktree bookkeeping stays clean.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_STATES = ("active", "merged", "removed")


class WorktreeError(RuntimeError):
    pass


def workbench_home() -> Path:
    home = Path(os.environ.get("JEBAT_WORKBENCH_HOME") or Path.home() / ".jebat" / "workbench")
    home.mkdir(parents=True, exist_ok=True)
    return home


def _records_dir() -> Path:
    path = workbench_home() / "worktrees"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _record_path(worktree_id: str) -> Path:
    if not _ID_RE.match(worktree_id):
        raise WorktreeError(f"invalid worktree id: {worktree_id!r}")
    return _records_dir() / f"{worktree_id}.json"


def _git(args: List[str], cwd: Path, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)


def _repo_root(repo: Path) -> Path:
    if not repo.is_dir():
        raise WorktreeError(f"not a git repository: {repo}")
    result = _git(["rev-parse", "--show-toplevel"], repo)
    if result.returncode:
        raise WorktreeError(f"not a git repository: {repo}")
    return Path(result.stdout.strip())


def _load(worktree_id: str) -> Dict[str, Any]:
    path = _record_path(worktree_id)
    if not path.is_file():
        raise WorktreeError(f"unknown worktree: {worktree_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save(record: Dict[str, Any]) -> None:
    _record_path(record["id"]).write_text(json.dumps(record, indent=2), encoding="utf-8")


def create(repo: str | Path, task: str = "", base: str = "HEAD", worktree_id: Optional[str] = None) -> Dict[str, Any]:
    """Create a worktree on a new branch `jebat/<id>` and record it."""
    root = _repo_root(Path(repo))
    worktree_id = worktree_id or f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    if not _ID_RE.match(worktree_id):
        raise WorktreeError(f"invalid worktree id: {worktree_id!r}")
    if _record_path(worktree_id).exists():
        raise WorktreeError(f"worktree {worktree_id} already exists")
    path = root / ".jebat" / "worktrees" / worktree_id
    path.parent.mkdir(parents=True, exist_ok=True)
    branch = f"jebat/{worktree_id}"
    result = _git(["worktree", "add", "-b", branch, str(path), base], root)
    if result.returncode:
        raise WorktreeError(f"git worktree add failed: {result.stderr.strip() or result.stdout.strip()}")
    record = {
        "id": worktree_id,
        "repo": str(root),
        "path": str(path),
        "branch": branch,
        "base": base,
        "task": task,
        "state": "active",
        "created_at": time.time(),
        "agent": {"status": "idle", "run_id": None, "answer": None},
    }
    _save(record)
    return record


def list_worktrees(repo: Optional[str | Path] = None, include_removed: bool = False) -> List[Dict[str, Any]]:
    """Every recorded worktree, newest first; filter by repo when given."""
    records: List[Dict[str, Any]] = []
    root = str(_repo_root(Path(repo))) if repo else None
    for path in _records_dir().glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not include_removed and record.get("state") == "removed":
            continue
        if root and record.get("repo") != root:
            continue
        records.append(record)
    records.sort(key=lambda r: r.get("created_at", 0), reverse=True)
    return records


def get(worktree_id: str) -> Dict[str, Any]:
    return _load(worktree_id)


def update(worktree_id: str, **fields: Any) -> Dict[str, Any]:
    """Patch top-level fields (task, state, agent...) and save."""
    record = _load(worktree_id)
    for key, value in fields.items():
        if key == "id":
            continue
        record[key] = value
    _save(record)
    return record


def diff(worktree_id: str, stat_only: bool = False) -> str:
    """The worktree's changes against its base commit."""
    record = _load(worktree_id)
    path = Path(record["path"])
    if not path.is_dir():
        raise WorktreeError(f"worktree path is gone: {path}")
    # Intent-to-add so new (untracked) files show up in the diff too; it
    # records the paths without staging content.
    _git(["add", "-A", "-N"], path)
    args = ["diff", record["base"]]
    if stat_only:
        args.append("--stat")
    result = _git(args, path)
    if result.returncode:
        raise WorktreeError(f"git diff failed: {result.stderr.strip()}")
    return result.stdout


def commit(worktree_id: str, message: Optional[str] = None) -> str:
    """Commit everything in the worktree; returns the commit hash."""
    record = _load(worktree_id)
    path = Path(record["path"])
    _git(["add", "-A"], path)
    message = message or f"jebat worktree {record['id']}: {record.get('task') or 'agent work'}"
    result = _git(["commit", "-m", message], path)
    if result.returncode:
        raise WorktreeError(f"git commit failed: {result.stderr.strip() or result.stdout.strip()}")
    rev = _git(["rev-parse", "HEAD"], path)
    return rev.stdout.strip()


def repo_key(repo: Any) -> str:
    """Stable per-repo file key. Python's hash() is salted per process
    (PYTHONHASHSEED), so it cannot name files or locks shared across processes."""
    return hashlib.sha256(str(repo).encode("utf-8")).hexdigest()[:16]


@contextmanager
def _merge_lock(repo: Path):
    """One merge at a time per repo, across processes.

    Two parallel workers finishing together would otherwise race the same
    index: the second `git merge` sees the first's half-written state and
    aborts, or worse, commits a mixed tree. The lock file is separate from
    anything git replaces, and it lives in the workbench home so the repo
    itself stays clean.
    """
    lock_path = workbench_home() / f"merge-{repo_key(repo)}.lock"
    fh = open(lock_path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


def merge(worktree_id: str, into: str = "") -> Dict[str, Any]:
    """Merge the worktree branch into `into` (default: the repo's current branch)."""
    record = _load(worktree_id)
    root = Path(record["repo"])
    target = into or _git(["rev-parse", "--abbrev-ref", "HEAD"], root).stdout.strip()
    if not target or target == "HEAD":
        raise WorktreeError("cannot merge into a detached HEAD; pass `into`")
    with _merge_lock(root):
        result = _git(["merge", "--no-ff", record["branch"], "-m", f"merge {record['branch']}"], root)
        if result.returncode:
            _git(["merge", "--abort"], root)
            raise WorktreeError(f"merge failed: {result.stderr.strip() or result.stdout.strip()}")
    update(worktree_id, state="merged", merged_into=target, merged_at=time.time())
    return {"id": worktree_id, "merged_into": target, "branch": record["branch"]}

def remove(worktree_id: str, delete_branch: bool = False) -> Dict[str, Any]:
    """Remove the worktree (git bookkeeping included) and mark the record."""
    record = _load(worktree_id)
    root = Path(record["repo"])
    path = Path(record["path"])
    if path.is_dir():
        result = _git(["worktree", "remove", "--force", str(path)], root)
        if result.returncode and path.exists():
            shutil.rmtree(path, ignore_errors=True)
    _git(["worktree", "prune"], root)
    if delete_branch:
        _git(["branch", "-D", record["branch"]], root)
    return update(worktree_id, state="removed", removed_at=time.time())
