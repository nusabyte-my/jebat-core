"""Worktree manager: real git repos, isolated checkouts, clean removal."""

import subprocess
import pytest

pytestmark = pytest.mark.unit


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("JEBAT_WORKBENCH_HOME", str(tmp_path / "wb"))
    repo = tmp_path / "repo"
    repo.mkdir()
    git = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True)
    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (repo / "a.txt").write_text("hi\n")
    git("add", "-A")
    git("commit", "-qm", "init")
    return repo


def test_create_list_diff_commit_merge_remove(env):
    from jebat.workbench import worktrees

    record = worktrees.create(env, task="write b")
    assert record["state"] == "active"
    assert worktrees.list_worktrees(env)[0]["id"] == record["id"]
    assert worktrees.get(record["id"])["task"] == "write b"

    (env / ".jebat" / "worktrees" / record["id"] / "b.txt").write_text("worker\n")
    stat = worktrees.diff(record["id"], stat_only=True)
    assert "b.txt" in stat

    commit = worktrees.commit(record["id"])
    assert len(commit) == 40
    merged = worktrees.merge(record["id"])
    assert merged["branch"] == record["branch"]
    assert worktrees.get(record["id"])["state"] == "merged"

    worktrees.remove(record["id"])
    assert worktrees.get(record["id"])["state"] == "removed"
    assert worktrees.list_worktrees(env) == []


def test_rejects_duplicate_and_bad_ids(env):
    from jebat.workbench import worktrees

    record = worktrees.create(env, worktree_id="fixed-id")
    with pytest.raises(worktrees.WorktreeError):
        worktrees.create(env, worktree_id="fixed-id")
    with pytest.raises(worktrees.WorktreeError):
        worktrees.get("../escape")


def test_not_a_repo(tmp_path):
    from jebat.workbench import worktrees

    with pytest.raises(worktrees.WorktreeError):
        worktrees.create(tmp_path / "plain")


def test_merges_are_serialized_across_threads(env):
    """Two worktrees merging at once: the lock makes each merge see a clean tree."""
    import threading

    from jebat.workbench import worktrees

    records = []
    for i in range(2):
        record = worktrees.create(env, task=f"slice {i}")
        (env / ".jebat" / "worktrees" / record["id"] / f"slice-{i}.txt").write_text(f"{i}\n")
        worktrees.commit(record["id"])
        records.append(record)

    results, errors = [], []
    def do_merge(record):
        try:
            results.append(worktrees.merge(record["id"]))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=do_merge, args=(r,)) for r in records]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert sorted(m["id"] for m in results) == sorted(r["id"] for r in records)
    assert (env / "slice-0.txt").is_file() and (env / "slice-1.txt").is_file()
