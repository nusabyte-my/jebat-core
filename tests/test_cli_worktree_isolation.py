"""Delegated sub-agents can run in isolated git worktrees.

/delegate and /swarm used to share the caller's cwd, so two agents could
clobber each other's edits. IsolatedWorktree gives one agent a detached
worktree and returns its diff as a patch.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new.worktree_isolation import IsolatedWorktree  # noqa: E402


def _git_repo():
    root = Path(tempfile.mkdtemp(prefix="wt-test-"))
    run = lambda *a: subprocess.run(a, cwd=root, check=True, capture_output=True)
    run("git", "init", "-q")
    run("git", "config", "user.email", "t@t")
    run("git", "config", "user.name", "t")
    (root / "a.txt").write_text("original\n")
    run("git", "add", ".")
    run("git", "commit", "-qm", "init")
    return root


def test_non_repo_degrades_to_cwd():
    plain = Path(tempfile.mkdtemp(prefix="wt-plain-"))
    with IsolatedWorktree(plain) as workspace:
        assert workspace == plain.resolve()
    # Nothing to collect outside a repo, and no crash.
    assert IsolatedWorktree(plain).patch == ""


def test_repo_gets_detached_worktree():
    root = _git_repo()
    wt = IsolatedWorktree(root)
    with wt as workspace:
        assert wt.isolated
        assert workspace != root
        assert (workspace / "a.txt").read_text() == "original\n"
        (workspace / "a.txt").write_text("changed by sub-agent\n")


def test_patch_collected_and_caller_tree_clean():
    root = _git_repo()
    wt = IsolatedWorktree(root)
    with wt as workspace:
        (workspace / "a.txt").write_text("changed\n")
        (workspace / "new.txt").write_text("added\n")
    assert "changed" in wt.patch and "new.txt" in wt.patch
    # The caller's checkout must be untouched.
    assert (root / "a.txt").read_text() == "original\n"
    assert not (root / "new.txt").exists()
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root,
                            capture_output=True, text=True).stdout
    assert status.strip() == "", f"caller tree was dirtied: {status!r}"


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    sys.exit(1 if failures else 0)
