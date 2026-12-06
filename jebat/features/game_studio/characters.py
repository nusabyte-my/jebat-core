"""CharacterSpec and NPCSpec: who is in the game, and how they behave.

Sections 7 and 8 of JEBAT-Game-Studio-Research-Plan.md. Two strict, bounded
contracts:

  CharacterSpec  id, archetype, silhouette, palette, outfit, rig, animations,
                 stats, skills, faction, voice, assets
  NPCSpec        id, persona, goals, schedule, knowledgeScope, relationships,
                 memoryPolicy, allowedActions, behaviourTree

and deterministic generators for both, in the same spirit as the GameSpec
compiler: a seeded draw from fixed tables, so the same prompt always gives
the same character, and an LLM may only fill free text -- never ids, stats or
the behaviour tree.

The NPC runtime the plan describes (observation -> permitted memories ->
intent -> rules validation -> deterministic action) is represented here as
data: [knowledgeScope] bounds what an NPC may retrieve, [allowedActions] is
the closed set it may take, and [behaviourTree] is a small, validated tree of
the decisions it may make. The runtime that walks it comes later.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from typing import Any, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ARCHETYPES = ("hero", "rival", "mentor", "trickster", "guardian", "merchant", "wanderer", "boss")
FACTIONS = ("village", "guild", "court", "wilds", "market", "independent")
VOICES = ("warm", "clipped", "sing-song", "dry", "booming", "whispering")
ANIMATIONS = ("idle", "walk", "run", "attack", "hurt", "talk", "wave", "death")
ACTIONS = ("move", "talk", "trade", "fight", "flee", "patrol", "give-quest", "rest")
MEMORY_TIERS = ("working", "episodic", "semantic", "relationship")

MAX_LIST = 16


class CharacterSpec(BaseModel):
    """A game character: what it looks like, what it can do, who it belongs to."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    archetype: str
    silhouette: str = Field(min_length=1, max_length=120, description="The read at a glance: shape, height, posture.")
    palette: list[str] = Field(default_factory=list, max_length=8)
    outfit: str = Field(default="", max_length=120)
    rig: str = Field(default="biped", max_length=40)
    animations: list[str] = Field(default_factory=list, max_length=len(ANIMATIONS))
    stats: dict[str, int] = Field(default_factory=dict)
    skills: list[str] = Field(default_factory=list, max_length=MAX_LIST)
    faction: str = "independent"
    voice: str = "warm"
    assets: list[str] = Field(default_factory=list, max_length=MAX_LIST)
    version: int = 1

    @field_validator("archetype")
    @classmethod
    def _archetype(cls, value: str) -> str:
        if value not in ARCHETYPES:
            raise ValueError(f"unknown archetype {value!r} (have: {', '.join(ARCHETYPES)})")
        return value

    @field_validator("faction")
    @classmethod
    def _faction(cls, value: str) -> str:
        if value not in FACTIONS:
            raise ValueError(f"unknown faction {value!r} (have: {', '.join(FACTIONS)})")
        return value

    @field_validator("voice")
    @classmethod
    def _voice(cls, value: str) -> str:
        if value not in VOICES:
            raise ValueError(f"unknown voice {value!r} (have: {', '.join(VOICES)})")
        return value

    @field_validator("animations")
    @classmethod
    def _animations(cls, values: list[str]) -> list[str]:
        bad = [v for v in values if v not in ANIMATIONS]
        if bad:
            raise ValueError(f"unknown animation(s): {', '.join(bad)}")
        return values

    @field_validator("stats")
    @classmethod
    def _stats(cls, value: dict[str, int]) -> dict[str, int]:
        if len(value) > MAX_LIST:
            raise ValueError(f"at most {MAX_LIST} stats")
        for k, v in value.items():
            if not 0 <= int(v) <= 100:
                raise ValueError(f"stat {k!r} must be 0..100, not {v}")
        return value

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


class KnowledgeScope(BaseModel):
    """What an NPC is allowed to know: its memories are filtered through this."""

    model_config = ConfigDict(extra="forbid")

    factions: list[str] = Field(default_factory=list, max_length=8)
    topics: list[str] = Field(default_factory=list, max_length=MAX_LIST)
    forbidden: list[str] = Field(default_factory=list, max_length=MAX_LIST, description="Never retrievable, whatever is asked.")


class MemoryPolicy(BaseModel):
    """How an NPC remembers: which tiers exist and when they expire."""

    model_config = ConfigDict(extra="forbid")

    tiers: list[str] = Field(default_factory=lambda: ["working", "episodic"])
    expiry_days: dict[str, int] = Field(default_factory=dict)
    max_episodic: int = Field(default=50, ge=1, le=500)

    @field_validator("tiers")
    @classmethod
    def _tiers(cls, values: list[str]) -> list[str]:
        bad = [v for v in values if v not in MEMORY_TIERS]
        if bad:
            raise ValueError(f"unknown memory tier(s): {', '.join(bad)}")
        return values

    @field_validator("expiry_days")
    @classmethod
    def _expiry(cls, value: dict[str, int]) -> dict[str, int]:
        for k, days in value.items():
            if k not in MEMORY_TIERS:
                raise ValueError(f"expiry for unknown tier {k!r}")
            if days < 0:
                raise ValueError("an expiry cannot be negative")
        return value


class BehaviourNode(BaseModel):
    """One node of an NPC's decision tree: a condition, an action, or both."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    kind: str = Field(pattern=r"^(selector|sequence|condition|action)$")
    # For a condition: what it checks ("player-near"). For an action: one of ACTIONS.
    value: str = Field(default="", max_length=60)
    children: list["BehaviourNode"] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _shape(self) -> "BehaviourNode":
        if self.kind in ("selector", "sequence") and not self.children:
            raise ValueError(f"{self.kind} {self.id!r} needs children")
        if self.kind == "action" and self.value not in ACTIONS:
            raise ValueError(f"action {self.id!r}: {self.value!r} is not one of {', '.join(ACTIONS)}")
        if self.kind == "condition" and not self.value:
            raise ValueError(f"condition {self.id!r} needs a value")
        if self.kind in ("condition", "action") and self.children:
            raise ValueError(f"{self.kind} {self.id!r} cannot have children")
        return self


class NPCSpec(BaseModel):
    """A person in the game: what it wants, knows, remembers and may do."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    name: str = Field(min_length=1, max_length=60)
    persona: str = Field(min_length=1, max_length=300)
    goals: list[str] = Field(default_factory=list, max_length=MAX_LIST)
    schedule: list[str] = Field(default_factory=list, max_length=MAX_LIST, description='"08:00 market" entries')
    knowledgeScope: KnowledgeScope = Field(default_factory=KnowledgeScope)
    relationships: dict[str, str] = Field(default_factory=dict, max_length=MAX_LIST)
    memoryPolicy: MemoryPolicy = Field(default_factory=MemoryPolicy)
    allowedActions: list[str] = Field(default_factory=list, max_length=len(ACTIONS))
    behaviourTree: list[BehaviourNode] = Field(default_factory=list, max_length=4)
    version: int = 1

    @field_validator("allowedActions")
    @classmethod
    def _actions(cls, values: list[str]) -> list[str]:
        bad = [v for v in values if v not in ACTIONS]
        if bad:
            raise ValueError(f"unknown action(s): {', '.join(bad)} (have: {', '.join(ACTIONS)})")
        return values

    @field_validator("schedule")
    @classmethod
    def _schedule(cls, values: list[str]) -> list[str]:
        for entry in values:
            if not re.match(r"^\d{2}:\d{2} \S", entry):
                raise ValueError(f"schedule entry {entry!r} must look like '08:00 market'")
        return values

    def may_do(self, action: str) -> bool:
        return action in self.allowedActions

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


# ── The generators ─────────────────────────────────────────────────────────
#
# Seeded tables, not a model: the same prompt always gives the same person.
# An LLM, when handed in, may only rewrite free text (persona, outfit, goals).

_ARCHETYPE_BY_WORD: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("boss", ("boss", "villain", "antagonist", "final")),
    ("rival", ("rival", "competitor", "enemy")),
    ("mentor", ("mentor", "teacher", "elder", "guide")),
    ("trickster", ("trickster", "thief", "jester", "gambler")),
    ("guardian", ("guardian", "guard", "knight", "protector")),
    ("merchant", ("merchant", "trader", "shopkeeper", "seller")),
    ("wanderer", ("wanderer", "traveler", "nomad", "explorer")),
)

_FACTIONS_BY_ARCHETYPE = {
    "hero": ("village", "guild"),
    "rival": ("guild", "court"),
    "mentor": ("court", "wilds"),
    "trickster": ("market", "independent"),
    "guardian": ("court", "village"),
    "merchant": ("market", "guild"),
    "wanderer": ("wilds", "independent"),
    "boss": ("wilds", "court"),
}

_SILHOUETTES = {
    "hero": "upright, open shoulders, short cape that reads as a triangle at a distance",
    "rival": "lean, sharp angles, one shoulder forward like a drawn blade",
    "mentor": "slow and broad, staff taller than the body, round hat",
    "trickster": "small and quick, asymmetrical, one hand hidden",
    "guardian": "square, heavy, shield wider than the shoulders",
    "merchant": "soft round shape, layered cloth, always carrying something",
    "wanderer": "tall and thin, hood, pack that reads as a second hump",
    "boss": "overwhelming: twice the silhouette of anyone else, spiked edges",
}

_PALETTES = {
    "hero": ["#e8e2d8", "#c97a40", "#2f6b4f"],
    "rival": ["#b8453f", "#1d1a17", "#d9a441"],
    "mentor": ["#6b5d4f", "#a89b86", "#3b342c"],
    "trickster": ["#6fa86f", "#d9a441", "#2a251f"],
    "guardian": ["#5a6b8c", "#c9cdd4", "#2f3a4f"],
    "merchant": ["#d9a441", "#8c5a3c", "#e8e2d8"],
    "wanderer": ["#445566", "#a89b86", "#c97a40"],
    "boss": ["#4a1f24", "#d9a441", "#e8e2d8"],
}

_STAT_BASE = {"hp": 60, "attack": 40, "defense": 40, "speed": 50, "wit": 50}
_ARCHETYPE_STATS = {
    "hero": {"attack": 15, "hp": 10},
    "rival": {"attack": 20, "speed": 10},
    "mentor": {"wit": 25, "defense": 10},
    "trickster": {"speed": 20, "wit": 15},
    "guardian": {"defense": 25, "hp": 20},
    "merchant": {"wit": 15, "hp": -10},
    "wanderer": {"speed": 10, "wit": 10},
    "boss": {"hp": 40, "attack": 30, "defense": 20},
}

_SKILLS_BY_ARCHETYPE = {
    "hero": ("rally", "shield-bash", "first-aid"),
    "rival": ("riposte", "taunt", "dash-strike"),
    "mentor": ("counsel", "insight", "ward"),
    "trickster": ("pickpocket", "feint", "smoke-bomb"),
    "guardian": ("guard", "provoke", "hold-line"),
    "merchant": ("haggle", "appraise", "trade-route"),
    "wanderer": ("track", "forage", "camp"),
    "boss": ("sweep", "roar", "second-phase"),
}

_BEHAVIOUR_BY_ARCHETYPE = {
    "merchant": {"condition": "player-near", "action": "trade"},
    "guardian": {"condition": "intruder-near", "action": "patrol"},
    "mentor": {"condition": "player-near", "action": "give-quest"},
    "trickster": {"condition": "player-distracted", "action": "flee"},
    "boss": {"condition": "player-weak", "action": "fight"},
}
_DEFAULT_BEHAVIOUR = {"condition": "player-near", "action": "talk"}


def _person_id(name: str, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:40].rstrip("-") or fallback


def infer_archetype(prompt: str) -> str:
    """The archetype a prompt asks for, scored by matched word length."""
    text = (prompt or "").lower()
    best, best_score = "wanderer", 0
    for archetype, words in _ARCHETYPE_BY_WORD:
        hits = [w for w in words if w in text]
        score = sum(len(w) for w in hits)
        if hits and score > best_score:
            best, best_score = archetype, score
    return best


def generate_character(
    prompt: str,
    archetype: str = "",
    seed: int = 0,
    llm: Optional[Callable[[str], dict]] = None,
) -> CharacterSpec:
    """Generate a CharacterSpec from a prompt, deterministically.

    [archetype] overrides what the prompt implies. [seed] varies the stats
    within their archetype's shape (same seed, same person). [llm] may only
    rewrite free text (outfit, silhouette), never ids, stats, factions or
    animations.
    """
    text = (prompt or "").strip()
    if not text:
        raise ValueError("a character needs a prompt")
    arch = archetype or infer_archetype(text)
    if arch not in ARCHETYPES:
        raise ValueError(f"unknown archetype {arch!r}")
    rng = random.Random(f"{arch}:{seed}:{text}")
    name = text[:60]
    stats = dict(_STAT_BASE)
    for k, delta in _ARCHETYPE_STATS[arch].items():
        stats[k] = max(0, min(100, stats[k] + delta + rng.randint(-5, 5)))
    faction = rng.choice(_FACTIONS_BY_ARCHETYPE[arch])
    data: dict[str, Any] = {
        "id": _person_id(name, arch),
        "archetype": arch,
        "silhouette": _SILHOUETTES[arch],
        "palette": list(_PALETTES[arch]),
        "outfit": f"{faction} cloth, {arch} wear",
        "rig": "biped",
        "animations": ["idle", "walk", "talk"] + (["attack", "hurt"] if arch in ("hero", "rival", "guardian", "boss") else []),
        "stats": stats,
        "skills": list(_SKILLS_BY_ARCHETYPE[arch]),
        "faction": faction,
        "voice": rng.choice(VOICES),
        "assets": [f"{arch}/{_person_id(name, arch)}-sprite-sheet.png"],
        "version": 1,
    }
    if llm is not None:
        free = llm(text) or {}
        for key in ("silhouette", "outfit"):
            if isinstance(free.get(key), str):
                data[key] = free[key][:120]
    return CharacterSpec.model_validate(data)


def generate_npc(
    prompt: str,
    seed: int = 0,
    character: Optional[CharacterSpec] = None,
    llm: Optional[Callable[[str], dict]] = None,
) -> NPCSpec:
    """Generate an NPCSpec from a prompt (or from a character), deterministically.

    The knowledge scope, memory policy and allowed actions come from the
    archetype's closed sets -- an NPC is never given an action its tree could
    not take, and never a memory tier its policy does not define.
    """
    text = (prompt or "").strip()
    if character is None and not text:
        raise ValueError("an NPC needs a prompt or a character")
    arch = character.archetype if character else infer_archetype(text)
    name = character.id.replace("-", " ").title() if character else text[:60]
    rng = random.Random(f"npc:{arch}:{seed}:{text}")
    faction = character.faction if character else rng.choice(_FACTIONS_BY_ARCHETYPE[arch])

    tree_kind = _BEHAVIOUR_BY_ARCHETYPE.get(arch, _DEFAULT_BEHAVIOUR)
    tree = [
        {
            "id": "root",
            "kind": "selector",
            "children": [
                {
                    "id": "react",
                    "kind": "sequence",
                    "children": [
                        {"id": "sees", "kind": "condition", "value": tree_kind["condition"]},
                        {"id": "act", "kind": "action", "value": tree_kind["action"]},
                    ],
                },
                {"id": "wait", "kind": "action", "value": "patrol"},
            ],
        }
    ]
    allowed = sorted({"move", "talk", tree_kind["action"], "patrol"})
    data: dict[str, Any] = {
        "id": _person_id(name, f"npc-{arch}"),
        "name": name,
        "persona": f"A {arch} of the {faction}: {_SILHOUETTES[arch].split(',')[0]}.",
        "goals": [f"advance the {faction}'s interest", f"stay a {arch}"],
        "schedule": ["08:00 market", "13:00 home", "19:00 tavern"],
        "knowledgeScope": {"factions": [faction], "topics": [arch, "local-rumors"], "forbidden": ["other-tenants", "secrets"]},
        "relationships": {},
        "memoryPolicy": {"tiers": ["working", "episodic", "relationship"], "expiry_days": {"episodic": 30}, "max_episodic": 50},
        "allowedActions": allowed,
        "behaviourTree": tree,
        "version": 1,
    }
    if llm is not None:
        free = llm(text) or {}
        if isinstance(free.get("persona"), str):
            data["persona"] = free["persona"][:300]
        if isinstance(free.get("goals"), list):
            data["goals"] = [str(g)[:120] for g in free["goals"]][:MAX_LIST]
    return NPCSpec.model_validate(data)


__all__ = [
    "ACTIONS", "ANIMATIONS", "ARCHETYPES", "BehaviourNode", "CharacterSpec", "FACTIONS",
    "KnowledgeScope", "MEMORY_TIERS", "MemoryPolicy", "NPCSpec", "VOICES",
    "generate_character", "generate_npc", "infer_archetype",
]
