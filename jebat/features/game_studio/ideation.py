"""The Ideation Lab: a prompt in, several different game ideas out.

The plan's first workspace (section 5: "Ideation Lab") and its ideation
skill pack (section 4): genre-router, hook-generator, mechanic-remix,
core-loop, scope-budget. This module is the deterministic half of that --
no model needed:

  ideas(prompt, n)   n distinct directions for one prompt: each a genre,
                     a hook, a remix of a known mechanic, a core loop and a
                     scope budget. Seeded, so the same prompt gives the same
                     list, and different -- but not random -- directions.
  pick(idea)         the idea as a GameSpec, through the existing compiler.

The ideas are drawn from a fixed table of mechanics, not invented freely:
a remix pairs a base mechanic with a modifier, which is what makes the
results different from each other instead of n rewordings of one genre.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from jebat.features.game_studio.spec import GENRES, GameSpec, compile_spec, infer_genre

_MECHANICS = (
    "a timed escape",
    "a resource you can only spend once",
    "a map that remembers what you did",
    "a companion who disagrees",
    "a rule you can break at a cost",
    "a secret that changes the goal",
    "a rhythm to hit",
    "a lie the game tells you",
    "a debt that comes due",
    "a route you must close behind you",
)

_MODIFIERS = (
    "but the world is one screen",
    "but every mistake is permanent",
    "but you can rewind exactly once",
    "but the enemy learns your pattern",
    "but the map is drawn as you walk it",
    "but you play both sides",
    "but time only moves when you do",
    "but the score is your own memory",
)

_HOOKS = (
    "one decision, repeated until it becomes a style",
    "the thing you collect is the thing that chases you",
    "you are the rule the world breaks against",
    "the map is a promise you keep or break",
    "every upgrade makes one thing worse",
    "the boss is your first run, played back",
    "the currency is attention, and it runs out",
    "the goal moves whenever you look away",
)

_SCOPE = ("small (a weekend prototype)", "medium (a few weeks)", "large (a production slice)")


@dataclass
class Idea:
    """One direction: what it is, why it is different, and how big it is."""

    title: str
    genre: str
    hook: str
    mechanic: str
    modifier: str
    coreLoop: str
    scope: str
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "genre": self.genre,
            "hook": self.hook,
            "mechanic": self.mechanic,
            "modifier": self.modifier,
            "coreLoop": self.coreLoop,
            "scope": self.scope,
            "tags": list(self.tags),
        }


def ideas(prompt: str, n: int = 3, seed: int = 0) -> list[Idea]:
    """[n] distinct directions for [prompt], deterministic for a seed.

    The prompt's own genre words always produce one idea; the rest draw
    different genres, and each pairs a different mechanic with a different
    modifier -- so no two ideas share a pairing, even at n=10.
    """
    text = (prompt or "").strip()
    if not text:
        raise ValueError("ideation needs a prompt")
    n = max(1, min(n, 10))
    rng = random.Random(f"ideas:{seed}:{text}")
    first = infer_genre(text)
    genres = [first] + [g for g in GENRES if g != first]
    rng.shuffle(genres[1:])

    pairs = [(m, mod) for m in _MECHANICS for mod in _MODIFIERS]
    rng.shuffle(pairs)
    used_pairs = set()
    out: list[Idea] = []
    for i in range(n):
        genre = genres[i % len(genres)]
        pair = next(p for p in pairs if p not in used_pairs)
        used_pairs.add(pair)
        mechanic, modifier = pair
        hook = rng.choice(_HOOKS)
        out.append(
            Idea(
                title=f"{genre.title()} -- {modifier.split(' but ')[-1][:40].title()}",
                genre=genre,
                hook=hook,
                mechanic=mechanic,
                modifier=modifier,
                coreLoop=f"Play a {genre}: {mechanic}, {modifier}. The hook: {hook}.",
                scope=rng.choice(_SCOPE),
                tags=[genre, mechanic.split(" ")[1] if " " in mechanic else mechanic],
            )
        )
    return out


def pick(idea: Idea, engine: str = "phaser") -> GameSpec:
    """Compile one idea -- its genre and its core loop -- into a GameSpec."""
    spec = compile_spec(idea.coreLoop, engine=engine, locks={"genre": idea.genre, "title": idea.title})
    return spec


__all__ = ["Idea", "ideas", "pick"]
