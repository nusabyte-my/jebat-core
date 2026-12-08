"""JEBAT game-studio tools: prompt-to-game, its parts, and a headless playtest.

- game_build: the whole pipeline -- prompt -> GameSpec -> engine project on
  disk -> headless playtest (Phaser) or structural check (Godot). Returns the
  spec digest, the files, and the playtest verdict.
- game_spec: just the compiler -- a prompt to a validated GameSpec, no files.
- game_character / game_npc: seeded character and NPC specs from a prompt.
- game_balance: a seeded progression simulation (time-to-level, economy,
  deadlock and inflation flags).
- game_playtest: replay an already-built web project's logic.js headlessly.

Every tool is deterministic for its inputs: the same prompt and seed give
the same spec, the same project, the same numbers. No tool writes outside
[out_dir], and none runs a model.
"""

from __future__ import annotations

from typing import Any, Dict

from jebat.tools import register_tool


@register_tool(
    "game_build",
    schema={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "What the game is, in words"},
            "out_dir": {"type": "string", "description": "Where to write the project"},
            "engine": {"type": "string", "enum": ["phaser", "godot"], "default": "phaser"},
            "playtest": {"type": "boolean", "default": True, "description": "Run the headless playtest (web)"},
        },
        "required": ["prompt", "out_dir"],
    },
    safety_tier="confirm",
    timeout=180,
    max_output=20_000,
    description="Build a playable game from a prompt: compile it to a GameSpec, write the engine project (Phaser or Godot), and play it headlessly -- deterministic for the same prompt.",
)
async def game_build(prompt: str, out_dir: str, engine: str = "phaser", playtest: bool = True) -> Dict[str, Any]:
    from jebat.features.game_studio.studio import build_game

    try:
        result = build_game(prompt, out_dir, engine=engine, playtest=playtest)
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    return {"status": "ok", **result.to_dict()}


@register_tool(
    "game_spec",
    schema={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "What the game is, in words"},
            "engine": {"type": "string", "default": "phaser"},
            "genre": {"type": "string", "description": "Lock the genre instead of inferring it"},
        },
        "required": ["prompt"],
    },
    safety_tier="auto",
    timeout=30,
    max_output=20_000,
    description="Compile a prompt to a validated GameSpec (strict, bounded): the game's scenes, objectives, controls, rules and acceptance tests. Deterministic.",
)
async def game_spec(prompt: str, engine: str = "phaser", genre: str = "") -> Dict[str, Any]:
    from jebat.features.game_studio.spec import compile_spec

    locks = {"genre": genre} if genre else None
    try:
        spec = compile_spec(prompt, engine=engine, locks=locks)
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    return {"status": "ok", "digest": spec.digest(), "spec": spec.model_dump()}


@register_tool(
    "game_character",
    schema={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Who the character is"},
            "archetype": {"type": "string", "description": "Override the inferred archetype"},
            "seed": {"type": "integer", "default": 0},
        },
        "required": ["prompt"],
    },
    safety_tier="auto",
    timeout=30,
    description="Generate a seeded CharacterSpec from a prompt: silhouette, palette, stats, skills, faction, voice, animations. Deterministic for the same prompt and seed.",
)
async def game_character(prompt: str, archetype: str = "", seed: int = 0) -> Dict[str, Any]:
    from jebat.features.game_studio.characters import generate_character

    try:
        character = generate_character(prompt, archetype=archetype, seed=seed)
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    return {"status": "ok", "digest": character.digest(), "character": character.model_dump()}


@register_tool(
    "game_npc",
    schema={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Who the NPC is"},
            "seed": {"type": "integer", "default": 0},
            "ticks": {"type": "integer", "default": 3, "description": "How many runtime turns to play"},
        },
        "required": ["prompt"],
    },
    safety_tier="auto",
    timeout=30,
    description="Generate a seeded NPCSpec (persona, knowledge scope, memory policy, behaviour tree) and run it a few turns against a sample world, returning its decisions.",
)
async def game_npc(prompt: str, seed: int = 0, ticks: int = 3) -> Dict[str, Any]:
    from jebat.features.game_studio.characters import generate_npc
    from jebat.features.game_studio.npc_runtime import NpcRuntime, World

    try:
        spec = generate_npc(prompt, seed=seed)
        runtime = NpcRuntime(spec)
        events = [runtime.tick(World(player_near=i % 2 == 0, hour=8 + i)) for i in range(max(1, min(10, ticks)))]
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    return {"status": "ok", "digest": spec.digest(), "npc": spec.model_dump(), "events": events}


@register_tool(
    "game_balance",
    schema={
        "type": "object",
        "properties": {
            "seed": {"type": "integer", "default": 0},
            "sessions": {"type": "integer", "default": 400},
            "prompt": {"type": "string", "description": "Optional label for the progression"},
        },
    },
    safety_tier="auto",
    timeout=30,
    description="Simulate a seeded progression: time-to-level, mean/slowest level pacing, gold range, inflation and deadlock flags. Deterministic for a seed -- the same build measures the same.",
)
async def game_balance(seed: int = 0, sessions: int = 400, prompt: str = "") -> Dict[str, Any]:
    from jebat.features.game_studio.progression import generate_progression, simulate

    try:
        spec = generate_progression(prompt=prompt, seed=seed)
        report = simulate(spec, seed=seed, sessions=max(1, min(5000, sessions)))
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    return {"status": "ok", "specDigest": spec.digest(), "report": report}


@register_tool(
    "game_design_audit",
    schema={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "What the game is, in words"},
            "engine": {"type": "string", "default": "phaser"},
        },
        "required": ["prompt"],
    },
    safety_tier="auto",
    timeout=30,
    description="Anti-slop audit of a game compiled from a prompt: one distinct hook, coherent mechanics, computed palette contrast, readable silhouettes, a real layout, a hard gate -- with evidence and a fix per finding, and no aesthetic score.",
)
async def game_design_audit(prompt: str, engine: str = "phaser") -> Dict[str, Any]:
    from jebat.features.game_studio.design import audit_spec
    from jebat.features.game_studio.spec import compile_spec

    try:
        spec = compile_spec(prompt, engine=engine)
        report = audit_spec(spec).report()
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    return {"status": "ok", "specDigest": spec.digest(), **report}


@register_tool(
    "game_playtest",
    schema={
        "type": "object",
        "properties": {
            "out_dir": {"type": "string", "description": "A built web project's directory"},
        },
        "required": ["out_dir"],
    },
    safety_tier="auto",
    timeout=90,
    description="Replay a built web game's logic.js headlessly: does it boot, can it win, and is the replay deterministic? Returns the verdict, not a screenshot.",
)
async def game_playtest(out_dir: str) -> Dict[str, Any]:
    from pathlib import Path

    from jebat.features.game_studio.studio import playtest_web

    report = playtest_web(Path(out_dir))
    return {"status": "ok" if report.ran else "error", **report.to_dict()}
