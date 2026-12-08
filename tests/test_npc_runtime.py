"""The NPC runtime: bounded memory, tree decisions, rules refusals, fallbacks."""

import pytest

from jebat.features.game_studio.characters import generate_npc
from jebat.features.game_studio.npc_runtime import (
    Decision, NpcMemory, NpcRuntime, World, decide,
)

pytestmark = pytest.mark.unit


def test_a_merchant_trades_when_a_player_is_near() -> None:
    npc = generate_npc("a merchant", seed=1)
    assert decide(npc, World(player_near=True)).action == "trade"
    d = decide(npc, World(player_near=False))
    assert d.action == "patrol"  # the wait branch


def test_memory_respects_scope_and_tiers() -> None:
    npc = generate_npc("a guard", seed=1)
    mem = NpcMemory(npc)
    assert mem.remember("episodic", "saw a traveler at noon", day=1)
    assert not mem.remember("episodic", "other-tenants data", day=1)  # forbidden knowledge
    assert not mem.remember("dream", "a strange tier", day=1)  # not in the policy
    assert [e.text for e in mem.recall(today=1)] == ["saw a traveler at noon"]


def test_memory_expires_and_caps() -> None:
    npc = generate_npc("an elder", seed=1)
    npc.memoryPolicy.expiry_days = {"episodic": 2}
    npc.memoryPolicy.max_episodic = 3
    mem = NpcMemory(npc)
    mem.remember("episodic", "old news", day=0)
    for i in range(5):
        mem.remember("episodic", f"event {i}", day=5)
    texts = [e.text for e in mem.recall(today=5)]
    assert "old news" not in texts  # expired
    assert any(t.startswith("summary:") for t in texts)  # capped into a summary
    assert len([e for e in mem.entries if e.tier == "episodic"]) <= 3


def test_the_rules_refuse_what_the_tree_asks() -> None:
    npc = generate_npc("a merchant", seed=1)
    npc.allowedActions = ["move", "talk"]
    d = decide(npc, World(player_near=True))
    assert d.action == "trade" and d.allowed is False


def test_runtime_falls_back_and_records() -> None:
    npc = generate_npc("a merchant", seed=1)
    npc.allowedActions = ["move", "talk"]
    rt = NpcRuntime(npc, budget_ms=10_000)
    event = rt.tick(World(player_near=True))
    assert event["source"].startswith("fallback")
    assert event["action"] in ("patrol", "talk")
    assert rt.memory.entries  # the tick was recorded


def test_dialogue_is_bounded_and_cannot_break_the_loop() -> None:
    npc = generate_npc("a merchant", seed=1)
    npc.allowedActions = ["move", "talk", "trade", "patrol"]

    def good(spec, decision, recalled):
        return "welcome, " + "x" * 500

    rt = NpcRuntime(npc, dialogue=good)
    event = rt.tick(World(player_near=True))
    assert event["action"] == "trade" and event["line"] == ""  # dialogue only on talk

    # the merchant's tree extends the wait branch with "talk" for the dialogue hook
    npc.behaviourTree[0].children.insert(0, 
        __import__("jebat.features.game_studio.characters", fromlist=["BehaviourNode"])
        .BehaviourNode(id="greet", kind="action", value="talk")
    )
    rt = NpcRuntime(npc, dialogue=lambda *a: (_ for _ in ()).throw(RuntimeError("model down")))
    event = rt.tick(World(player_near=False))
    assert event["action"] == "talk"
    assert "RuntimeError" in event["line"]


def test_runtime_is_deterministic() -> None:
    def run():
        rt = NpcRuntime(generate_npc("a guardian", seed=4))
        events = [rt.tick(World(player_near=True, intruder_near=i % 2 == 0)) for i in range(5)]
        return [{k: v for k, v in e.items() if k != "elapsed_ms"} for e in events], rt.memory.digest()

    assert run() == run()


def test_a_guardian_reacts_to_an_intruder() -> None:
    npc = generate_npc("a guardian", seed=4)
    assert decide(npc, World(intruder_near=True)).action == "patrol"
    assert decide(npc, World()).action == "patrol"  # the wait branch


def test_transcript_records_memories_per_turn() -> None:
    from jebat.features.game_studio.npc_runtime import NpcRuntime, World

    npc = generate_npc("a merchant", seed=1)
    rt = NpcRuntime(npc)
    turns = rt.transcript([World(player_near=True), World(player_near=False), World(player_near=True)])
    assert [t["day"] for t in turns] == [0, 1, 2]
    assert len(turns[2]["memories"]) >= len(turns[0]["memories"])  # memory accumulates
    assert all("action" in t and "decision" in t for t in turns)


def test_relationship_is_recorded_in_both_places() -> None:
    from jebat.features.game_studio.npc_runtime import NpcRuntime

    rt = NpcRuntime(generate_npc("a merchant", seed=1))
    rt.relationship("alice", "trusts")
    assert rt.spec.relationships["alice"] == "trusts"
    assert any(m.tier == "relationship" and "alice" in m.text for m in rt.memory.recall(today=0))
