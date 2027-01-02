"""Merge queue: ordered landing, conflict blocking, check failures, recovery."""

import subprocess
import pytest

pytestmark = pytest.mark.unit


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("JEBAT_WORKBENCH_HOME", str(tmp_path / "wb"))
    path = tmp_path / "repo"
    path.mkdir()
    git = lambda *a: subprocess.run(["git", *a], cwd=path, check=True, capture_output=True, text=True)
    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (path / "shared.txt").write_text("base\n")
    git("add", "-A")
    git("commit", "-qm", "init")
    return path


def _worker(repo, filename, content, task="slice"):
    from jebat.workbench import worktrees

    record = worktrees.create(repo, task=task)
    (repo / ".jebat" / "worktrees" / record["id"] / filename).write_text(content)
    worktrees.commit(record["id"])
    return record


def test_ordered_merges_all_land(repo):
    from jebat.workbench import merge_queue

    w1 = _worker(repo, "a.txt", "a\n")
    w2 = _worker(repo, "b.txt", "b\n")
    merge_queue.enqueue(repo, w1["id"])
    merge_queue.enqueue(repo, w2["id"])
    out = merge_queue.process(repo)
    assert [e["state"] for e in out["processed"]] == ["merged", "merged"]
    assert out["stopped"] is False and out["remaining"] == 0
    assert (repo / "a.txt").is_file() and (repo / "b.txt").is_file()


def test_enqueue_is_idempotent_while_pending(repo):
    from jebat.workbench import merge_queue

    w1 = _worker(repo, "a.txt", "a\n")
    merge_queue.enqueue(repo, w1["id"])
    with pytest.raises(merge_queue.MergeQueueError):
        merge_queue.enqueue(repo, w1["id"])


def test_conflict_blocks_and_leaves_main_untouched(repo):
    from jebat.workbench import merge_queue

    w1 = _worker(repo, "shared.txt", "worker version\n")
    (repo / "shared.txt").write_text("main version\n")
    subprocess.run(["git", "commit", "-qam", "main edits"], cwd=repo, check=True)
    merge_queue.enqueue(repo, w1["id"])
    out = merge_queue.process(repo)
    assert out["processed"][0]["state"] == "conflict"
    assert out["stopped"] is True
    assert (repo / "shared.txt").read_text() == "main version\n"
    # the entry keeps its state so the owner can fix it and resume
    assert merge_queue.list_queue(repo)[0]["state"] == "conflict"


def test_failed_check_blocks_then_next_entry_continues(repo):
    from jebat.workbench import merge_queue

    bad = _worker(repo, "d.txt", "d\n")
    good = _worker(repo, "c.txt", "c\n")
    merge_queue.enqueue(repo, bad["id"], checks="false")
    merge_queue.enqueue(repo, good["id"])
    out = merge_queue.process(repo)
    assert out["processed"][0]["state"] == "check_failed"
    assert not (repo / "d.txt").exists()
    assert out["remaining"] == 1

    # skip the blocked entry; the next one lands on its own
    queue = merge_queue.list_queue(repo)
    queue[0]["state"] = "skipped"
    merge_queue._save(repo, {"repo": str(repo), "entries": queue})
    out = merge_queue.process(repo)
    assert out["processed"][0]["state"] == "merged"
    assert (repo / "c.txt").is_file()


def test_checks_callable_runs_in_the_worktree(repo):
    from jebat.workbench import merge_queue

    w1 = _worker(repo, "e.txt", "e\n")
    merge_queue.enqueue(repo, w1["id"])
    seen = []
    out = merge_queue.process(repo, checks=lambda path: (seen.append(path.name), (True, ""))[1])
    import time
    assert seen and seen[0].startswith(time.strftime("%Y"))  # the candidate worktree, not main
    assert out["processed"][0]["state"] == "merged"


def test_clear_only_finished(repo):
    from jebat.workbench import merge_queue

    w1 = _worker(repo, "a.txt", "a\n")
    merge_queue.enqueue(repo, w1["id"])
    merge_queue.process(repo)
    assert merge_queue.clear(repo)["removed"] == 1
    assert merge_queue.list_queue(repo) == []


def test_queue_file_is_stable_across_processes(repo):
    """enqueue and process often run in different processes (two CLI calls)."""
    import os, sys

    code = "from jebat.workbench import merge_queue as m; print(m._queue_path(__import__(\"pathlib\").Path(sys.argv[1])))"
    code = "import sys; " + code
    paths = {subprocess.run([sys.executable, "-c", code, str(repo)], capture_output=True, text=True,
                            env={**os.environ, "PYTHONHASHSEED": seed}, check=True).stdout.strip()
             for seed in ("1", "2")}
    assert len(paths) == 1
