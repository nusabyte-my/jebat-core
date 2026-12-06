"""Tenant-isolated execution: own cwd, own env, restored afterwards, never escaped."""

import asyncio
import os
from pathlib import Path

import pytest

from jebat.core.execution_isolation import (
    IsolationError, execution_scope, run_scoped, scoped_process,
)

pytestmark = pytest.mark.unit


@pytest.fixture()
def base(tmp_path):
    return tmp_path / "tenants"


def test_scope_refuses_missing_and_wildcard_ids(base) -> None:
    for bad in (None, "", "*", "all", "has space", "a/b"):
        with pytest.raises(IsolationError):
            execution_scope(bad, base)
    scope = execution_scope("alice", base)
    assert scope.tenant == "alice" and scope.root == (base / "alice").resolve()
    assert oct(scope.root.stat().st_mode & 0o777) == "0o700"


def test_path_escape_is_refused(base) -> None:
    scope = execution_scope("alice", base)
    assert scope.path("notes/a.txt") == scope.root / "notes" / "a.txt"
    with pytest.raises(IsolationError):
        scope.path("../../bob/secrets.txt")
    with pytest.raises(IsolationError):
        scope.path("/etc/passwd")


def test_env_is_an_allowlist_not_the_daemon_environment(base, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-live-should-not-leak")
    monkeypatch.setenv("JEBAT_SESSION", "daemon-session")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    scope = execution_scope("alice", base)
    env = scope.env()
    assert "OPENAI_API_KEY" not in env and "JEBAT_SESSION" not in env
    assert env["LANG"] == "en_US.UTF-8"
    assert env["HOME"] == str(scope.root) and env["JEBAT_TENANT"] == "alice"
    assert Path(env["TMPDIR"]).is_dir()


def test_scoped_process_runs_in_the_tenant_and_restores(base) -> None:
    scope = execution_scope("alice", base)
    before = (os.getcwd(), dict(os.environ))
    os.environ["LEAKY_TEST_VAR"] = "present"
    with scoped_process(scope) as inside:
        assert Path.cwd() == scope.root
        assert "LEAKY_TEST_VAR" not in os.environ  # the daemon's env is gone inside
        (Path("work.txt")).write_text("mine")
        assert inside.path("work.txt").exists()
    assert os.getcwd() == before[0]
    assert os.environ.get("LEAKY_TEST_VAR") == "present"  # restored
    os.environ.pop("LEAKY_TEST_VAR")


def test_run_scoped_sync_and_async(base) -> None:
    alice, bob = execution_scope("alice", base), execution_scope("bob", base)

    def write(name: str) -> str:
        Path(name).write_text("x")
        return os.getcwd()

    where = asyncio.run(run_scoped(alice, write, "a.txt"))
    assert Path(where) == alice.root and (alice.root / "a.txt").exists()
    assert not (bob.root / "a.txt").exists()

    async def read_home() -> str:
        return os.environ["HOME"]

    assert asyncio.run(run_scoped(bob, read_home)) == str(bob.root)
    # two tenants' runs never see each other's cwd or env afterwards
    assert os.environ.get("JEBAT_TENANT") is None


def test_a_failing_call_still_restores(base) -> None:
    scope = execution_scope("alice", base)
    before = os.getcwd()

    def boom() -> None:
        raise RuntimeError("tool failed")

    with pytest.raises(RuntimeError):
        asyncio.run(run_scoped(scope, boom))
    assert os.getcwd() == before
