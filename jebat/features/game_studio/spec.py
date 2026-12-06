"""GameSpec: the contract between a prompt and a game.

Section 7 of JEBAT-Game-Studio-Research-Plan.md. One JSON document describes
a game well enough that an engine adapter can build it, a person can edit
it, and a test can check it:

  id, engine, genre, coreLoop, targetPlatform, controls, rules, artBible,
  scenes, objectives, acceptanceTests

The model is strict (unknown fields are refused) so a compiler bug or a
model's invented key is a loud error, not a silently ignored setting. Every
list is bounded: a spec is data from a model, and nothing unbounded from a
model is trusted.

`compile_spec` turns a prompt (plus optional locks) into a spec: a
deterministic template match first, so the same prompt always yields the
same spec with no model at all; an LLM fills the free text only when one is
handed in. `validate_spec` is the gate before an adapter ever runs.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

ENGINES = ("phaser", "godot", "three", "pixi", "gdevelop", "bevy", "raylib", "love")
GENRES = ("platformer", "rpg", "strategy", "tower-defense", "simulation", "puzzle", "shooter", "idle")
PLATFORMS = ("web", "desktop", "mobile")
CONTROL_SCHEMES = ("wasd-arrows", "mouse", "touch", "gamepad", "hex-grid")

MAX_ENTITIES = 64
MAX_SCENES = 32


class Control(BaseModel):
    """One input binding: an action and the keys that trigger it."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=40)
    keys: list[str] = Field(min_length=1, max_length=8)


class Entity(BaseModel):
    """Something in a scene: a player, an enemy, a tile, an NPC, a pickup."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    kind: str = Field(pattern=r"^(player|enemy|npc|tile|item|prop|spawn|goal)$")
    sprite: str = Field(default="", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=12)
    properties: dict[str, Any] = Field(default_factory=dict)


class Scene(BaseModel):
    """One playable scene: its entities and how they start."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    name: str = Field(max_length=80)
    entities: list[Entity] = Field(default_factory=list, max_length=MAX_ENTITIES)
    seed: int = Field(default=0, ge=0)

    @field_validator("entities")
    @classmethod
    def _unique_ids(cls, entities: list[Entity]) -> list[Entity]:
        ids = [e.id for e in entities]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate entity ids in a scene: {', '.join(dupes)}")
        return entities


class Objective(BaseModel):
    """What winning means, and how a test can see it."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    description: str = Field(min_length=1, max_length=200)
    kind: str = Field(pattern=r"^(collect|reach|defeat|survive|score|puzzle)$")
    target: str = Field(default="", max_length=80)


class AcceptanceTest(BaseModel):
    """A check an adapter or a test run must satisfy."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    check: str = Field(min_length=1, max_length=200)
    # "playwright" runs in a browser, "unit" against the runtime, "visual" a screenshot review.
    runner: str = Field(default="unit", pattern=r"^(unit|playwright|visual|balance)$")


class GameSpec(BaseModel):
    """A whole game, validated and bounded."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    engine: str
    genre: str
    title: str = Field(default="", max_length=80)
    coreLoop: str = Field(min_length=1, max_length=400, description="One paragraph: what the player does, repeats, and grows.")
    targetPlatform: list[str] = Field(default_factory=lambda: ["web"], min_length=1, max_length=3)
    controls: list[Control] = Field(default_factory=list, max_length=16)
    rules: list[str] = Field(default_factory=list, max_length=24)
    artBible: dict[str, str] = Field(default_factory=dict)
    scenes: list[Scene] = Field(min_length=1, max_length=MAX_SCENES)
    objectives: list[Objective] = Field(default_factory=list, max_length=24)
    acceptanceTests: list[AcceptanceTest] = Field(default_factory=list, max_length=24)
    version: int = 1

    @field_validator("engine")
    @classmethod
    def _engine(cls, value: str) -> str:
        if value not in ENGINES:
            raise ValueError(f"unknown engine {value!r} (have: {', '.join(ENGINES)})")
        return value

    @field_validator("genre")
    @classmethod
    def _genre(cls, value: str) -> str:
        if value not in GENRES:
            raise ValueError(f"unknown genre {value!r} (have: {', '.join(GENRES)})")
        return value

    @field_validator("targetPlatform")
    @classmethod
    def _platforms(cls, values: list[str]) -> list[str]:
        bad = [v for v in values if v not in PLATFORMS]
        if bad:
            raise ValueError(f"unknown platform(s): {', '.join(bad)} (have: {', '.join(PLATFORMS)})")
        return values

    @field_validator("artBible")
    @classmethod
    def _art(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 16 or any(len(k) > 40 or len(str(v)) > 200 for k, v in value.items()):
            raise ValueError("artBible: at most 16 entries, keys 40 chars and values 200")
        return value

    def scene(self, scene_id: str) -> Optional[Scene]:
        return next((s for s in self.scenes if s.id == scene_id), None)

    def digest(self) -> str:
        """A stable id of the spec's content, for a build or a diff."""
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]

    def to_json(self) -> str:
        return json.dumps(self.model_dump(), indent=2)


def validate_spec(data: dict[str, Any]) -> GameSpec:
    """Parse a raw spec, raising pydantic's ValidationError with every problem at once."""
    return GameSpec.model_validate(data)


# ── The compiler ────────────────────────────────────────────────────────────
#
# A deterministic template first: the prompt's genre words pick a starter, the
# rest is fixed. Same prompt, same spec -- which is what makes it testable and
# what lets a person edit the output and re-run the compile. An LLM, when one is
# handed in, may only fill free text (title, coreLoop, rules, artBible), never
# ids, entity kinds or engines: those are structural.

_TEMPLATES: dict[str, dict[str, Any]] = {
    "platformer": {
        "coreLoop": "Run and jump through the level, collect the coins, reach the flag; each level adds one hazard.",
        "controls": [
            {"action": "move", "keys": ["ArrowLeft", "ArrowRight", "A", "D"]},
            {"action": "jump", "keys": ["Space", "ArrowUp", "W"]},
        ],
        "rules": ["gravity pulls the player down", "touching a coin removes it and adds score", "falling off restarts the scene"],
        "scenes": [{"id": "level-1", "name": "First Steps", "seed": 1, "entities": [
            {"id": "player", "kind": "spawn"}, {"id": "flag", "kind": "goal"},
            {"id": "coin-1", "kind": "item"}, {"id": "coin-2", "kind": "item"}, {"id": "coin-3", "kind": "item"}]}],
        "objectives": [{"id": "reach-flag", "description": "Reach the flag at the end", "kind": "reach", "target": "flag"}],
        "art": {"direction": "flat pixel art, warm workshop palette", "palette": "bronze #C97A40 on charcoal"},
    },
    "rpg": {
        "coreLoop": "Explore a district, talk to its people, take quests, grow stronger, return changed.",
        "controls": [{"action": "move", "keys": ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"]},
                     {"action": "interact", "keys": ["E", "Enter"]}],
        "rules": ["an NPC is interacted with only when adjacent", "quest rewards come from the rules engine, never an LLM"],
        "scenes": [{"id": "home-district", "name": "Home District", "seed": 7, "entities": [
            {"id": "player", "kind": "spawn"}, {"id": "tavern", "kind": "prop"},
            {"id": "elder", "kind": "npc"}, {"id": "quest-marker", "kind": "goal"}]}],
        "objectives": [{"id": "first-quest", "description": "Complete the first quest", "kind": "puzzle", "target": "quest-1"}],
        "art": {"direction": "top-down pixel art, evening lamps", "palette": "amber lamps on deep teal"},
    },
    "strategy": {
        "coreLoop": "Claim tiles, build a base, hold it against a turn-based opponent; each turn is one decision you can replay.",
        "controls": [{"action": "select", "keys": ["LeftClick"]}, {"action": "command", "keys": ["RightClick"]},
                     {"action": "end-turn", "keys": ["Enter"]}],
        "rules": ["a unit acts once per turn", "the map is seeded and deterministic"],
        "scenes": [{"id": "skirmish", "name": "Skirmish", "seed": 37, "entities": [
            {"id": "player", "kind": "spawn"}, {"id": "enemy-commander", "kind": "enemy"},
            {"id": "tile-a", "kind": "tile"}, {"id": "tile-b", "kind": "tile"}]}],
        "objectives": [{"id": "control-tiles", "description": "Control most tiles when the turn limit ends", "kind": "score", "target": "tiles"}],
        "art": {"direction": "folk-motif hex tiles, batik borders", "palette": "indigo and brass"},
    },
    "tower-defense": {
        "coreLoop": "Place towers along the path, survive waves, spend what you earn on the next tower.",
        "controls": [{"action": "place", "keys": ["LeftClick"]}, {"action": "next-wave", "keys": ["Space"]}],
        "rules": ["enemies follow the path", "each tower has one range and one damage value"],
        "scenes": [{"id": "wave-1", "name": "First Wave", "seed": 3, "entities": [
            {"id": "spawn", "kind": "spawn"}, {"id": "path", "kind": "prop"},
            {"id": "walker-1", "kind": "enemy"}, {"id": "walker-2", "kind": "enemy"}]}],
        "objectives": [{"id": "survive", "description": "Survive ten waves", "kind": "survive", "target": "10 waves"}],
        "art": {"direction": "clean geometric sprites, readable silhouettes", "palette": "charcoal with one signal color"},
    },
    "simulation": {
        "coreLoop": "Watch a seeded world, nudge it with one decision per day, and see the consequence next day.",
        "controls": [{"action": "nudge", "keys": ["ArrowLeft", "ArrowRight"]}, {"action": "advance", "keys": ["Enter"]}],
        "rules": ["every outcome is seeded and replayable", "no LLM decides an outcome"],
        "scenes": [{"id": "day-1", "name": "Day One", "seed": 11, "entities": [
            {"id": "market", "kind": "prop"}, {"id": "resident", "kind": "npc"},
            {"id": "target", "kind": "goal"}]}],
        "objectives": [{"id": "keep-balance", "description": "Keep the world balanced for 30 days", "kind": "survive", "target": "30 days"}],
        "art": {"direction": "soft diagrams, instrument panel", "palette": "paper white, ink, one warm accent"},
    },
    "puzzle": {
        "coreLoop": "Read the board, make one move, watch it cascade; each board is seeded and solvable.",
        "controls": [{"action": "select", "keys": ["LeftClick"]}, {"action": "undo", "keys": ["U", "Backspace"]}],
        "rules": ["a board is seeded and always solvable", "one move at a time, undo is free"],
        "scenes": [{"id": "board-1", "name": "First Board", "seed": 5, "entities": [
            {"id": "tile-a", "kind": "tile"}, {"id": "tile-b", "kind": "tile"},
            {"id": "tile-c", "kind": "tile"}, {"id": "target", "kind": "goal"}]}],
        "objectives": [{"id": "clear-board", "description": "Clear the board in as few moves as possible", "kind": "puzzle", "target": "board"}],
        "art": {"direction": "quiet geometric tiles, generous spacing", "palette": "paper and ink with one accent"},
    },
    "shooter": {
        "coreLoop": "Move, aim, fire; enemies come in seeded waves and each hit is one clear number.",
        "controls": [{"action": "move", "keys": ["W", "A", "S", "D"]},
                     {"action": "fire", "keys": ["Space", "LeftClick"]}],
        "rules": ["every wave is seeded", "a hit removes exactly its damage value"],
        "scenes": [{"id": "wave-1", "name": "First Contact", "seed": 13, "entities": [
            {"id": "player", "kind": "spawn"}, {"id": "drone-1", "kind": "enemy"},
            {"id": "drone-2", "kind": "enemy"}, {"id": "exit", "kind": "goal"}]}],
        "objectives": [{"id": "survive-waves", "description": "Survive five waves", "kind": "survive", "target": "5 waves"}],
        "art": {"direction": "high-contrast arcade sprites, readable bullets", "palette": "black with one hot signal color"},
    },
    "idle": {
        "coreLoop": "One resource grows while you watch, one decision spends it, and each upgrade compounds.",
        "controls": [{"action": "upgrade", "keys": ["LeftClick"]}, {"action": "reset", "keys": ["R"]}],
        "rules": ["growth is a deterministic curve, not a random draw", "every upgrade's cost rises with its level"],
        "scenes": [{"id": "workshop", "name": "The Workshop", "seed": 2, "entities": [
            {"id": "bench", "kind": "prop"}, {"id": "apprentice", "kind": "npc"},
            {"id": "milestone", "kind": "goal"}]}],
        "objectives": [{"id": "first-milestone", "description": "Reach the first milestone", "kind": "score", "target": "1000"}],
        "art": {"direction": "warm workshop instrument panel", "palette": "brass on dark wood"},
    },
}

# What a prompt says, and which template it picks. Scored: the genre whose
# matched words are longest wins, so "hex strategy" beats "defend".
_GENRE_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tower-defense", ("tower defense", "tower-defence", "defense", "defence", "defend", "waves", "td")),
    ("platformer", ("platformer", "jump", "platform", "runner")),
    ("strategy", ("strategy", "hex", "turn-based", "tactics", "war", "empire")),
    ("simulation", ("simulator", "simulation", "city", "farm", "life sim", "economy")),
    ("rpg", ("rpg", "role playing", "quest", "adventure", "dialogue", "npc")),
    ("puzzle", ("puzzle", "match-3", "match 3", "tetris", "sudoku", "sokoban")),
    ("shooter", ("shooter", "shoot", "bullet hell", "galaga", "twin stick")),
    ("idle", ("idle", "clicker", "incremental", "tycoon")),
)

DEFAULT_GENRE = "platformer"


def infer_genre(prompt: str) -> str:
    """The genre a prompt asks for, or the default.

    Scored, not first-match: every genre counts the words it finds, and the
    longest matched word breaks a tie -- "a hex strategy game about defending"
    is strategy, because "hex" and "strategy" both count against "defend".
    """
    text = (prompt or "").lower()
    best, best_score = DEFAULT_GENRE, 0
    for genre, words in _GENRE_WORDS:
        hits = [word for word in words if word in text]
        score = sum(len(word) for word in hits)
        if hits and score > best_score:
            best, best_score = genre, score
    return best


def _slug(text: str, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s[:48].rstrip("-") or fallback)


def compile_spec(
    prompt: str,
    engine: str = "phaser",
    locks: Optional[dict[str, Any]] = None,
    llm: Optional[Callable[[str], dict]] = None,
) -> GameSpec:
    """Compile a prompt into a validated GameSpec.

    Deterministic: genre words pick a template, the id comes from the prompt,
    and the same input always gives the same spec. [locks] are the person's
    decisions (engine, genre, title, ...) and always win over the template.
    [llm], when given, is asked only for the free text (title, coreLoop, rules,
    artBible), and anything it returns outside those keys is ignored -- ids,
    entities and engines stay structural.
    """
    text = (prompt or "").strip()
    if not text:
        raise ValueError("a game needs a prompt")
    locks = dict(locks or {})
    genre = str(locks.get("genre") or infer_genre(text))
    if genre not in _TEMPLATES:
        genre = DEFAULT_GENRE
    template = _TEMPLATES[genre]

    data: dict[str, Any] = {
        "id": _slug(locks.get("id") or text, genre),
        "engine": engine,
        "genre": genre,
        "title": str(locks.get("title") or text)[:80].title() or genre.title(),
        "coreLoop": template["coreLoop"],
        "targetPlatform": ["web"],
        "controls": template["controls"],
        "rules": list(template["rules"]),
        "artBible": dict(template["art"]),
        "scenes": [dict(s) for s in template["scenes"]],
        "objectives": [dict(o) for o in template["objectives"]],
        "acceptanceTests": [
            {"id": "boots", "check": "the game boots and shows its first scene", "runner": "playwright"},
            {"id": "controls", "check": "every control action can be triggered", "runner": "unit"},
            {"id": "objective", "check": "the first objective is reachable", "runner": "unit"},
        ],
        "version": 1,
    }
    if locks.get("scenes"):
        data["scenes"] = locks["scenes"]
    if llm is not None:
        free = llm(text) or {}
        for key in ("title", "coreLoop", "rules", "artBible"):
            if key not in free:
                continue
            if key == "rules" and isinstance(free[key], list):
                data["rules"] = [str(r)[:200] for r in free[key]][:24]
            elif key == "artBible" and isinstance(free[key], dict):
                data["artBible"] = {str(k)[:40]: str(v)[:200] for k, v in list(free[key].items())[:16]}
            elif isinstance(free[key], str):
                data[key] = free[key][:400]
    for key, value in locks.items():
        if key in data and key not in ("scenes",):
            data[key] = value
    return validate_spec(data)


def spec_from_json(text: str) -> GameSpec:
    """Parse a spec from JSON text, with the error saying where."""
    try:
        raw = json.loads(text)
    except ValueError as e:
        raise ValueError(f"not JSON: {e}") from e
    return validate_spec(raw)


__all__ = [
    "AcceptanceTest", "Control", "ENGINES", "Entity", "GENRES", "GameSpec", "Objective",
    "PLATFORMS", "Scene", "compile_spec", "infer_genre", "spec_from_json", "validate_spec",
]
