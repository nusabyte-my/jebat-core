"""Orchestrator: planning validation, parallel workers, failure isolation."""

import subprocess
import pytest

pytestmark = pytest.mark.unit


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("JEBAT_WORKBENCH_HOME", str(tmp_path / "wb"))
    path = tmp_path / "repo"
    path.mkdir()
    git = lambda *a: subprocess.run(["git", *a], cwd=path, check=True, capture_output=True)
    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (path / "a.txt").write_text("hi\n")
    git("add", "-A")
    git("commit", "-qm", "init")
    return path


def test_decompose_validates_shape():
    from jebat.workbench import orchestrator

    tasks = orchestrator.decompose("build x", 2, complete=lambda p: '{"tasks": ["one", "two"]}')
    assert tasks == ["one", "two"]
    with pytest.raises(orchestrator.OrchestratorError):
        orchestrator.decompose("build x", 2, complete=lambda p: '{"tasks": ["only-one"]}')
    with pytest.raises(orchestrator.OrchestratorError):
        orchestrator.decompose("build x", 2, complete=lambda p: "no json here")


def test_start_collect_and_failure_isolation(repo):
    from jebat.workbench import orchestrator

    def runner(task, ctx):
        assert ctx["worktree"]["path"]
        if task == "boom":
            raise RuntimeError("worker died")
        return f"did: {task}"

    run = orchestrator.start(repo, "obj", runner=runner, tasks=["ok", "boom"], workers=2)
    assert run["status"] == "partial"
    statuses = [w["status"] for w in run["workers"]]
    assert sorted(statuses) == ["completed", "failed"]
    collected = orchestrator.collect(run["run_id"])
    answers = [w["answer"] for w in collected["workers"] if w["answer"]]
    assert answers == ["did: ok"]
    assert orchestrator.list_runs()[0]["run_id"] == run["run_id"]


def test_worker_count_bounds(repo):
    from jebat.workbench import orchestrator

    with pytest.raises(orchestrator.OrchestratorError):
        orchestrator.start(repo, "obj", runner=lambda t, c: "", tasks=["a"], workers=1)
    with pytest.raises(orchestrator.OrchestratorError):
        orchestrator.start(repo, "obj", runner=lambda t, c: "", tasks=["a", "b"], workers=3)
