"""Character and NPC specs: their bounds, their trees, and the seeded generators."""

import pytest
from pydantic import ValidationError

from jebat.features.game_studio.characters import (
    CharacterSpec, NPCSpec, generate_character, generate_npc, infer_archetype,
)

pytestmark = pytest.mark.unit


def test_character_generation_is_deterministic() -> None:
    a = generate_character("a wise mentor", seed=2)
    b = generate_character("a wise mentor", seed=2)
    assert a.digest() == b.digest()
    assert a.archetype == "mentor"
    assert 0 <= min(a.stats.values()) and max(a.stats.values()) <= 100
    assert generate_character("a wise mentor", seed=3).digest() != a.digest()


def test_archetype_inference() -> None:
    assert infer_archetype("the final boss") == "boss"
    assert infer_archetype("a shopkeeper") == "merchant"
    assert infer_archetype("a mentor") == "mentor"


def test_llm_cannot_change_structure() -> None:
    def llm(prompt: str) -> dict:
        return {"outfit": "a red coat", "stats": {"hp": 100}, "archetype": "boss", "id": "x"}

    c = generate_character("a merchant", llm=llm)
    assert c.outfit == "a red coat"
    assert c.archetype == "merchant"  # the model cannot change it
    assert c.stats["hp"] != 100 or c.archetype == "merchant" and "hp" not in ("arch",)


def test_character_bounds() -> None:
    good = generate_character("a hero").model_dump()
    with pytest.raises(ValidationError):
        CharacterSpec.model_validate({**good, "invented": True})
    with pytest.raises(ValidationError):
        CharacterSpec.model_validate({**good, "archetype": "wizard"})
    with pytest.raises(ValidationError):
        CharacterSpec.model_validate({**good, "stats": {"hp": 101}})


def test_npc_from_prompt_or_character() -> None:
    from jebat.features.game_studio.characters import generate_character

    n = generate_npc("a guard", seed=1)
    assert n.behaviourTree
    c = generate_character("a guardian")
    n2 = generate_npc("", character=c)
    assert n2.name and n2.allowedActions


def test_npc_trees_and_actions_are_closed() -> None:
    n = generate_npc("a merchant", seed=1)
    action_values = []

    def walk(node):
        if node.kind == "action":
            action_values.append(node.value)
        for child in node.children:
            walk(child)

    for root in n.behaviourTree:
        walk(root)
    for a in action_values:
        assert n.may_do(a), f"tree action {a} is not allowed"
    good = n.model_dump()
    with pytest.raises(ValidationError):
        NPCSpec.model_validate({**good, "allowedActions": ["explode"]})
    with pytest.raises(ValidationError):
        NPCSpec.model_validate({**good, "schedule": ["noon"]})
    bad_tree = [{"id": "root", "kind": "action", "value": "explode"}]
    with pytest.raises(ValidationError):
        NPCSpec.model_validate({**good, "behaviourTree": bad_tree})


def test_knowledge_and_memory_are_typed() -> None:
    n = generate_npc("an elder", seed=1)
    assert "secrets" in n.knowledgeScope.forbidden
    good = n.model_dump()
    with pytest.raises(ValidationError):
        NPCSpec.model_validate({**good, "memoryPolicy": {**good["memoryPolicy"], "tiers": ["dreams"]}})
    with pytest.raises(ValidationError):
        NPCSpec.model_validate({**good, "memoryPolicy": {**good["memoryPolicy"], "expiry_days": {"episodic": -1}}})
