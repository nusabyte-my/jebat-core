"""Tenant-aware memory scoping: one user's memories are never another's."""

import asyncio

import pytest

from jebat.core.memory.manager import MemoryManager
from jebat.core.memory.scoping import MemoryScope, ScopeError, assert_scoped, scope_for

pytestmark = pytest.mark.unit


@pytest.fixture()
def manager(tmp_path):
    return MemoryManager({"storage_path": str(tmp_path / "memory")})


def test_scope_refuses_missing_and_wildcard_ids() -> None:
    for bad in (None, "", "  ", "*", "all", "any", "%", "has space", "a/b"):
        with pytest.raises(ScopeError):
            scope_for(bad)
    assert scope_for("alice").user_id == "alice"
    assert scope_for("alice@example.com").user_id == "alice@example.com"


def test_memories_are_isolated_between_tenants(manager) -> None:
    async def run():
        await manager.store("alice's deploy key lives in the vault", user_id="alice")
        await manager.store("bob's salary review", user_id="bob")
        for who, mine, theirs in (("alice", "deploy key", "salary"), ("bob", "salary", "deploy key")):
            scope = scope_for(who)
            hits = manager.search(mine, user_id=scope.user_id)
            assert hits
            assert_scoped(hits, scope)
            assert manager.search(theirs, user_id=scope.user_id) == []

    asyncio.run(run())


def test_assert_scoped_catches_a_leak() -> None:
    from jebat.core.memory.layers import HeatScore, Memory, MemoryLayer, MemoryMetadata

    alice = Memory(memory_id="m1", content="x", layer=MemoryLayer.M1_EPISODIC,
                   metadata=MemoryMetadata(user_id="alice"), heat=HeatScore())
    bob = Memory(memory_id="m2", content="y", layer=MemoryLayer.M1_EPISODIC,
                 metadata=MemoryMetadata(user_id="bob"), heat=HeatScore())
    assert_scoped([alice], scope_for("alice"))
    with pytest.raises(ScopeError, match="bob"):
        assert_scoped([alice, bob], scope_for("alice"))


def test_shared_traces_have_no_owner_and_stay_visible() -> None:
    from jebat.core.memory.layers import HeatScore, Memory, MemoryLayer, MemoryMetadata

    shared = Memory(memory_id="s1", content="project convention", layer=MemoryLayer.M2_SEMANTIC,
                    metadata=MemoryMetadata(user_id=None), heat=HeatScore())
    owned = Memory(memory_id="s2", content="private note", layer=MemoryLayer.M2_SEMANTIC,
                   metadata=MemoryMetadata(user_id="bob"), heat=HeatScore())
    scope = scope_for("alice")
    assert scope.owns(shared)          # written for everyone signed in
    assert not scope.owns(owned)       # another tenant's


def test_the_orchestrator_hands_each_task_its_tenant(monkeypatch) -> None:
    import asyncio

    from jebat.core.agents.orchestrator import AgentOrchestrator, AgentTask

    orch = AgentOrchestrator()
    seen = {}

    def handler(task, agent_info, extras):
        seen["tenant"] = extras.get("tenant")
        return {"success": True, "result": "ok"}

    orch.handlers["default"] = handler

    async def run():
        task = AgentTask(description="work", user_id="alice")
        return await orch._run_task(None, task, 0.0)

    asyncio.run(run())
    assert seen["tenant"] == "alice"
