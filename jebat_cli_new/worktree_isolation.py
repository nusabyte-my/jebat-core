"""Worktree isolation for delegated sub-agents.

Agentix parallel already runs each worker in its own git worktree, but the
CLI's /delegate and /swarm ran sub-agents in the caller's cwd: two agents
editing the same tree at once could clobber each other. IsolatedWorktree
gives one sub-agent a detached worktree of HEAD, collects its diff as a
patch on exit, and removes the worktree again.

Outside a git repository (or without git) it degrades to the original
directory, so delegation keeps working in non-repo folders.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


class IsolatedWorktree:
    def __init__(self, root: Path | str | None = None):
        self.root = Path(root or Path.cwd()).resolve()
        self.path: Path | None = None
        self.patch = ""
        self.isolated = False

    def __enter__(self) -> Path:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], cwd=self.root,
            capture_output=True, text=True, check=False,
        )
        if top.returncode:
            return self.root  # not a repo: no isolation possible, stay put
        self.path = Path(tempfile.mkdtemp(prefix="jebat-subagent-worktree-"))
        self.path.rmdir()
        result = subprocess.run(
            ["git", "worktree", "add", "--detach", str(self.path), "HEAD"],
            cwd=top.stdout.strip(), capture_output=True, text=True, check=False,
        )
        if result.returncode:
            self.path = None
            return self.root
        self.isolated = True
        return self.path

    def __exit__(self, *exc):
        if self.path is None:
            return False
        # Intent-to-add first: plain `git diff` misses untracked files, and an
        # agent creating a new file is exactly what we must capture.
        subprocess.run(["git", "add", "-N", "."], cwd=self.path,
                       capture_output=True, check=False)
        diff = subprocess.run(
            ["git", "diff", "--binary", "HEAD"], cwd=self.path,
            capture_output=True, check=False,
        )
        self.patch = diff.stdout.decode("utf-8", errors="replace")
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(self.path)],
            cwd=self.root, capture_output=True, check=False,
        )
        if self.path.exists():
            shutil.rmtree(self.path, ignore_errors=True)
        return False
