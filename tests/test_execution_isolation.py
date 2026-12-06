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


def test_a_subagent_with_a_tenant_runs_scoped(base, monkeypatch) -> None:
    import jebat.core.delegation as delegation

    seen = {}

    async def fake_loop(self, **kwargs):
        seen["cwd"] = os.getcwd()
        seen["home"] = os.environ.get("HOME")
        seen["tenant"] = os.environ.get("JEBAT_TENANT")
        return {"response": "done", "tool_calls": [], "tokens": {}, "iterations": 1, "success": True}

    monkeypatch.setattr(delegation.DelegationManager, "_run_isolated_loop", fake_loop)
    monkeypatch.setattr(delegation.DelegationManager, "_create_isolated_toolset", lambda self, names: {})
    monkeypatch.setattr(delegation.DelegationManager, "_build_subagent_system_prompt", lambda self, **kw: "sys")
    monkeypatch.setattr(delegation.execution_scope if hasattr(delegation, "execution_scope") else object, "__doc__", None, raising=False) if False else None
    import jebat.core.execution_isolation as iso

    real_scope = iso.execution_scope
    monkeypatch.setattr(iso, "execution_scope", lambda user_id, base_dir=None: real_scope(user_id, base))

    async def run():
        manager = delegation.DelegationManager()
        return await manager.spawn_subagent(delegation.SubagentConfig(goal="g", tenant="alice", timeout=10))

    result = asyncio.run(run())
    assert result.success
    assert Path(seen["cwd"]) == (base / "alice").resolve()
    assert seen["home"] == str((base / "alice").resolve())
    assert seen["tenant"] == "alice"


def test_a_subagent_without_a_tenant_keeps_the_process_scope(monkeypatch) -> None:
    import jebat.core.delegation as delegation

    seen = {}

    async def fake_loop(self, **kwargs):
        seen["tenant"] = os.environ.get("JEBAT_TENANT")
        return {"response": "done", "tool_calls": [], "tokens": {}, "iterations": 1, "success": True}

    monkeypatch.setattr(delegation.DelegationManager, "_run_isolated_loop", fake_loop)
    monkeypatch.setattr(delegation.DelegationManager, "_create_isolated_toolset", lambda self, names: {})
    monkeypatch.setattr(delegation.DelegationManager, "_build_subagent_system_prompt", lambda self, **kw: "sys")
    asyncio.run(delegation.DelegationManager().spawn_subagent(delegation.SubagentConfig(goal="g", timeout=10)))
    assert seen["tenant"] is None


def test_the_terminal_tool_runs_as_a_tenant(base, monkeypatch) -> None:
    import jebat.features.terminal.terminal_exec as term

    monkeypatch.setattr(term, "prompt_confirm", lambda *a, **k: True)
    monkeypatch.setattr(term, "classify_command", lambda command: "auto")
    monkeypatch.setattr(term, "is_sandbox", lambda: False)
    import jebat.core.execution_isolation as iso

    real_scope = iso.execution_scope
    monkeypatch.setattr(iso, "execution_scope", lambda user_id, base_dir=None: real_scope(user_id, base))

    out = asyncio.run(term.terminal("pwd; echo HOME=$HOME; echo KEY=${OPENAI_API_KEY:-none}", tenant="alice"))
    assert out["exit_code"] == 0
    assert str((base / "alice").resolve()) in out["output"]
    assert f"HOME={(base / 'alice').resolve()}" in out["output"]
    assert "KEY=none" in out["output"]


def test_the_terminal_tool_refuses_an_id_with_no_tenant(base) -> None:
    import jebat.features.terminal.terminal_exec as term

    with pytest.raises(IsolationError):
        asyncio.run(term.terminal("echo hi", tenant="*"))


def test_the_agent_loop_hands_its_tenant_to_tenant_aware_tools(base, monkeypatch) -> None:
    from jebat.core.agent_loop import AgentLoop, TENANT_AWARE_TOOLS
    import jebat.core.agent_loop as loop_mod

    seen = {}

    async def fake_call_tool(name, **params):
        seen[name] = params
        return "ok"

    monkeypatch.setattr(loop_mod, "call_tool", fake_call_tool)
    monkeypatch.setattr(loop_mod, "_should_approve_tool", lambda *a, **k: True)
    monkeypatch.setattr(loop_mod, "classify_tool_call", lambda *a, **k: "auto")

    loop = AgentLoop(tenant="alice")
    assert TENANT_AWARE_TOOLS >= {"terminal", "delegate_task"}
    asyncio.run(loop._execute_tool_call("terminal", {"command": "pwd"}))
    assert seen["terminal"]["tenant"] == "alice"
    # a tool that does not take a tenant is called unchanged
    from jebat.tools import TOOL_REGISTRY

    plain = next(n for n in TOOL_REGISTRY if n not in TENANT_AWARE_TOOLS)
    asyncio.run(loop._execute_tool_call(plain, {}))
    assert "tenant" not in seen[plain]
    # and no tenant, no injection
    asyncio.run(AgentLoop()._execute_tool_call("terminal", {"command": "pwd"}))
    assert "tenant" not in seen["terminal"]


def test_the_swarm_hands_its_tenant_to_the_agent_loop(base, monkeypatch) -> None:
    import jebat.core.agents.swarm as swarm
    import jebat.core.agent_loop as loop_mod

    built = {}

    class FakeLoop:
        def __init__(self, **kwargs):
            built.update(kwargs)

        async def run(self, prompt):
            class R:
                final_response = "ok"
                iterations = 1
                tool_calls = []
            return R()

    monkeypatch.setattr(loop_mod, "AgentLoop", FakeLoop)
    asyncio.run(swarm.dispatch_single("hulubalang", "do it", execute=True, tenant="alice"))
    assert built["tenant"] == "alice"
    built.clear()
    asyncio.run(swarm.dispatch_single("hulubalang", "do it", execute=True))
    assert built["tenant"] == ""
