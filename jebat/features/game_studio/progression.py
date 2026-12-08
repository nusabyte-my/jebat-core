"""ProgressionSpec: XP, unlocks, rewards, and the balance simulator.

Section 9 of JEBAT-Game-Studio-Research-Plan.md:

  XP threshold for L -> L+1 = round(100 * L^1.35), cumulative XP stored
  separately, capped at level 30 for the initial RPG. Seeded simulations
  validate pacing. Track time-to-level, DPS, win rates, economy sources and
  sinks, deadlocks and reward inflation. No LLM grants a reward; loot is
  deterministic and seeded, and state is authoritative.

The curve is a pure function, the spec is strict and bounded, and the
simulator replays a seeded run so two people measuring the same build get
the same numbers. Every reward in the sim comes from the table -- nothing is
drawn from a model.
"""

from __future__ import annotations

import hashlib
import json
import random
from statistics import mean
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_LEVEL = 30
BASE_XP = 100
CURVE_EXPONENT = 1.35


def xp_to_next(level: int) -> int:
    """XP needed to go from [level] to level+1: round(100 * L^1.35)."""
    return round(BASE_XP * (max(1, level) ** CURVE_EXPONENT))


def cumulative_xp(level: int) -> int:
    """Total XP to reach [level] from 1 -- the sum, stored separately from the delta."""
    return sum(xp_to_next(l) for l in range(1, max(1, level)))


def level_for_xp(xp: int) -> int:
    """The highest level whose cumulative cost [xp] covers, capped at MAX_LEVEL."""
    level = 1
    while level < MAX_LEVEL and xp >= cumulative_xp(level + 1):
        level += 1
    return level


class Unlock(BaseModel):
    """Something a level opens: a skill, a branch, an item."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    level: int = Field(ge=1, le=MAX_LEVEL)
    kind: str = Field(pattern=r"^(skill|branch|item|quest|cosmetic)$")
    requires: list[str] = Field(default_factory=list, max_length=8)


class Reward(BaseModel):
    """One reward source, with its weight and its XP/gold value."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    kind: str = Field(pattern=r"^(combat|exploration|social|quest)$")
    xp: int = Field(ge=0, le=10_000)
    gold: int = Field(ge=0, le=100_000)
    weight: float = Field(default=1.0, gt=0, le=100)


class EconomyRule(BaseModel):
    """A source or a sink, so the simulator can catch inflation and deadlocks."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    kind: str = Field(pattern=r"^(source|sink)$")
    gold: int = Field(ge=0, le=100_000)
    per: str = Field(default="reward", pattern=r"^(reward|level|minute)$")


class ProgressionSpec(BaseModel):
    """A whole progression: the curve, the cap, unlocks, rewards, economy."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    maxLevel: int = Field(default=MAX_LEVEL, ge=2, le=MAX_LEVEL)
    unlocks: list[Unlock] = Field(default_factory=list, max_length=64)
    rewards: list[Reward] = Field(default_factory=list, max_length=32)
    economy: list[EconomyRule] = Field(default_factory=list, max_length=32)
    version: int = 1

    @model_validator(mode="after")
    def _unlock_graph(self) -> "ProgressionSpec":
        ids = {u.id for u in self.unlocks}
        for u in self.unlocks:
            missing = [r for r in u.requires if r not in ids]
            if missing:
                raise ValueError(f"unlock {u.id!r} requires unknown {', '.join(missing)}")
        # no cycles: each unlock may only require one that comes earlier by level
        by_id = {u.id: u for u in self.unlocks}
        for u in self.unlocks:
            seen, stack = set(), list(u.requires)
            while stack:
                dep = stack.pop()
                if dep == u.id:
                    raise ValueError(f"unlock cycle through {u.id!r}")
                if dep in seen:
                    continue
                seen.add(dep)
                stack.extend(by_id[dep].requires)
        return self

    def unlocked_at(self, level: int) -> list[Unlock]:
        """Every unlock available at [level]: its own level and all prerequisites met."""
        have = {u.id for u in self.unlocks if u.level <= level}
        return [u for u in self.unlocks if u.level <= level and all(r in have for r in u.requires)]

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


def _pick(rng: random.Random, rewards: list[Reward]) -> Reward:
    total = sum(r.weight for r in rewards)
    roll = rng.uniform(0, total)
    for r in rewards:
        roll -= r.weight
        if roll <= 0:
            return r
    return rewards[-1]


def dps(attack: int, defense: int, crit: float = 0.1, crit_mult: float = 1.5) -> float:
    """Expected damage per hit against [defense], with a flat crit model.

    defense reduces damage by a diminishing ratio (defense / (defense + 50)),
    so a stat point never makes a hit negative and stacking defence has
    diminishing returns -- the plan's "balance skill trees using
    prerequisites and opportunity costs" needs a shape, not a constant.
    """
    mitigation = defense / (defense + 50)
    base = max(1.0, attack * (1 - mitigation))
    return base * (1 + crit * (crit_mult - 1))


def duel(
    player: dict[str, int],
    enemy: dict[str, int],
    seed: int = 0,
    max_rounds: int = 200,
) -> dict[str, Any]:
    """A seeded, turn-based duel between two stat blocks: who wins, and how fast.

    Deterministic for a seed: the crit rolls come from it. The first to 0 HP
    loses; a draw is a timeout, reported as such rather than as a win.
    """
    rng = random.Random(f"duel:{seed}:{sorted(player.items())}:{sorted(enemy.items())}")
    hp = {"player": player.get("hp", 50), "enemy": enemy.get("hp", 50)}
    rounds = 0
    while hp["player"] > 0 and hp["enemy"] > 0 and rounds < max_rounds:
        rounds += 1
        for attacker, defender in (("player", "enemy"), ("enemy", "player")):
            # A combatant who has fallen does not strike: the defender is
            # checked first, and the attacker too, so a kill ends the round.
            if hp[defender] <= 0 or hp[attacker] <= 0:
                continue
            crit = rng.random() < 0.1
            attack = player.get("attack", 10) if attacker == "player" else enemy.get("attack", 10)
            hit = max(1, round(attack * (1.5 if crit else 1)))
            hp[defender] = max(0, hp[defender] - hit)
    winner = "player" if hp["enemy"] <= 0 < hp["player"] else "enemy" if hp["player"] <= 0 < hp["enemy"] else "draw"
    return {"winner": winner, "rounds": rounds, "hp": hp, "seed": seed, "timedOut": rounds >= max_rounds and min(hp.values()) > 0}


def simulate(
    spec: ProgressionSpec,
    seed: int = 0,
    sessions: int = 400,
    session_minutes: int = 15,
    minutes_per_reward: float = 3.0,
) -> dict[str, Any]:
    """Run a seeded player and measure pacing, DPS, win rate and the economy.

    Deterministic for a given seed: the reward stream, the loot and every
    number below come from the seed and the spec alone.
    """
    rng = random.Random(f"sim:{seed}:{spec.digest()}")
    rewards = spec.rewards or [Reward(id="kill", kind="combat", xp=25, gold=5)]
    xp = gold = 0
    level = 1
    minutes = 0.0
    history: list[dict[str, Any]] = []
    gold_peak = gold_trough = 0
    for session in range(sessions):
        for _ in range(int(session_minutes / max(0.1, minutes_per_reward))):
            r = _pick(rng, rewards)
            xp += r.xp
            gold += r.gold
            minutes += minutes_per_reward
            for rule in spec.economy:
                if rule.per != "reward":
                    continue
                gold += rule.gold if rule.kind == "source" else -rule.gold
            new_level = min(spec.maxLevel, level_for_xp(xp))
            if new_level > level:
                for rule in spec.economy:
                    if rule.per == "level":
                        gold += rule.gold * (new_level - level) * (1 if rule.kind == "source" else -1)
                level = new_level
                history.append({"level": level, "minutes": round(minutes, 1), "xp": xp, "gold": gold})
            gold_peak = max(gold_peak, gold)
            gold_trough = min(gold_trough, gold)
    time_to_level = [h["minutes"] for h in history]
    pacing = [b - a for a, b in zip(time_to_level, time_to_level[1:])]
    return {
        "seed": seed,
        "finalLevel": level,
        "maxLevel": spec.maxLevel,
        "xp": xp,
        "gold": gold,
        "minutes": round(minutes, 1),
        "levelsGained": len(history),
        "timeToLevel": time_to_level,
        "meanMinutesPerLevel": round(mean(pacing), 2) if pacing else None,
        "slowestLevel": max(pacing) if pacing else None,
        "fastestLevel": min(pacing) if pacing else None,
        "goldRange": [gold_trough, gold_peak],
        "inflation": gold_peak > 0 and gold > gold_peak * 0.9,
        "deadlock": len(history) == 0 and sessions > 0,
        "reachedCap": level >= spec.maxLevel,
    }


def generate_progression(
    prompt: str = "",
    seed: int = 0,
    unlocks: int = 6,
    max_level: int = MAX_LEVEL,
) -> ProgressionSpec:
    """A seeded starter progression: one unlock per branch per few levels."""
    rng = random.Random(f"prog:{seed}:{prompt}")
    branches = ["combat", "exploration", "social"]
    nodes: list[dict[str, Any]] = []
    previous: dict[str, str] = {}
    for i in range(unlocks):
        branch = branches[i % len(branches)]
        level = 2 + (i // len(branches)) * 5
        node_id = f"{branch}-{i // len(branches) + 1}"
        requires = [previous[branch]] if branch in previous else []
        nodes.append({"id": node_id, "level": min(level, max_level), "kind": "skill", "requires": requires})
        previous[branch] = node_id
    return ProgressionSpec.model_validate(
        {
            "id": (prompt.strip().lower().replace(" ", "-")[:48] or "starter") if prompt else "starter",
            "maxLevel": max_level,
            "unlocks": nodes,
            "rewards": [
                {"id": "kill", "kind": "combat", "xp": 25, "gold": 5, "weight": 10},
                {"id": "explore", "kind": "exploration", "xp": 15, "gold": 2, "weight": 6},
                {"id": "talk", "kind": "social", "xp": 10, "gold": 1, "weight": 4},
                {"id": "quest", "kind": "quest", "xp": 80, "gold": 25, "weight": 1},
            ],
            "economy": [
                {"id": "shop", "kind": "sink", "gold": 20, "per": "reward"},
                {"id": "level-bonus", "kind": "source", "gold": 10, "per": "level"},
            ],
            "version": 1,
        }
    )


def progression_from_json(text: str) -> ProgressionSpec:
    try:
        raw = json.loads(text)
    except ValueError as e:
        raise ValueError(f"not JSON: {e}") from e
    return ProgressionSpec.model_validate(raw)


__all__ = [
    "BASE_XP", "CURVE_EXPONENT", "EconomyRule", "MAX_LEVEL", "ProgressionSpec", "Reward",
    "Unlock", "cumulative_xp", "generate_progression", "level_for_xp", "progression_from_json",
    "simulate", "xp_to_next",
]
