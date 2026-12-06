"""The NPC runtime: observe, remember within bounds, decide, act.

Section 8 of JEBAT-Game-Studio-Research-Plan.md:

  observation -> retrieve permitted memories -> choose candidate intent ->
  validate game rules -> execute deterministic action -> record event

An LLM handles dialogue and bounded intent; the rules engine controls
inventory, movement, combat and quest rewards. This module is the rules
half, deterministic and testable with no model at all:

  world    the facts an NPC can observe (who is near, what hour it is)
  memory   working / episodic / semantic / relationship tiers, each entry
           filtered through the NPC's knowledgeScope on write *and* read,
           with expiry, a cap, and summarization of the oldest entries
  decide   walks the behaviour tree against the world and the memories
  act      refuses any action outside allowedActions -- the tree cannot
           smuggle one past the spec
  fallback offline scripted behaviour when a model is slow or absent
  budget   a latency budget: past it, the runtime returns the fallback

No LLM decides an outcome here. A dialogue hook may *shape* an intent's
words later, but the action taken is always the tree's, validated by the
rules.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from jebat.features.game_studio.characters import BehaviourNode, NPCSpec


@dataclass
class MemoryEntry:
    """One remembered event, tagged with its tier and its age in days."""

    tier: str
    text: str
    day: int = 0
    importance: int = 1  # 1..5; summarization keeps the important ones

    def expired(self, today: int, expiry_days: dict[str, int]) -> bool:
        limit = expiry_days.get(self.tier)
        return limit is not None and (today - self.day) > limit


@dataclass
class NpcMemory:
    """The NPC's memory, bounded by its policy and gated by its knowledge scope."""

    spec: NPCSpec
    entries: list[MemoryEntry] = field(default_factory=list)

    def remember(self, tier: str, text: str, day: int = 0, importance: int = 1) -> bool:
        """Record an event, unless its tier is not policed or its text is forbidden.

        Returns whether it was kept -- a refusal is a fact a test can see,
        not a silent drop.
        """
        if tier not in self.spec.memoryPolicy.tiers:
            return False
        lowered = text.lower()
        if any(word.lower() in lowered for word in self.spec.knowledgeScope.forbidden):
            return False
        self.entries.append(MemoryEntry(tier=tier, text=text[:300], day=day, importance=max(1, min(5, importance))))
        self._cap()
        return True

    def recall(self, query: str = "", today: int = 0) -> list[MemoryEntry]:
        """What the NPC may retrieve now: unexpired, unforbidden, most important first."""
        policy = self.spec.memoryPolicy
        self.entries = [e for e in self.entries if not e.expired(today, policy.expiry_days)]
        forbidden = [w.lower() for w in self.spec.knowledgeScope.forbidden]
        allowed = [e for e in self.entries if not any(w in e.text.lower() for w in forbidden)]
        q = query.lower()
        scored = sorted(
            allowed,
            key=lambda e: (e.importance + (2 if q and q in e.text.lower() else 0), e.day),
            reverse=True,
        )
        return scored

    def _cap(self) -> None:
        """Keep the episodic tier under its cap, summarizing the oldest into one entry."""
        cap = self.spec.memoryPolicy.max_episodic
        episodic = [e for e in self.entries if e.tier == "episodic"]
        if len(episodic) <= cap:
            return
        oldest = sorted(episodic, key=lambda e: (e.importance, e.day))[: len(episodic) - cap]
        summary = MemoryEntry(
            tier="semantic",
            text="summary: " + "; ".join(e.text[:60] for e in oldest)[:280],
            day=max(e.day for e in oldest),
            importance=3,
        )
        self.entries = [e for e in self.entries if e not in oldest] + [summary]

    def digest(self) -> str:
        raw = "|".join(f"{e.tier}:{e.day}:{e.text}" for e in self.entries)
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


@dataclass
class World:
    """The facts an NPC can observe -- plain data, so a test can set them."""

    hour: int = 8
    player_near: bool = False
    intruder_near: bool = False
    player_distracted: bool = False
    player_weak: bool = False
    facts: dict[str, Any] = field(default_factory=dict)

    def holds(self, condition: str) -> bool:
        table = {
            "player-near": self.player_near,
            "intruder-near": self.intruder_near,
            "player-distracted": self.player_distracted,
            "player-weak": self.player_weak,
        }
        if condition in table:
            return table[condition]
        if condition in self.facts:
            return bool(self.facts[condition])
        # Unknown conditions are false: an NPC never acts on what it cannot see.
        return False


@dataclass
class Decision:
    """What the NPC chose, why, and whether the rules allowed it."""

    action: Optional[str]
    path: list[str] = field(default_factory=list)
    allowed: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.action, "path": self.path, "allowed": self.allowed, "reason": self.reason}


def _walk(node: BehaviourNode, world: World, path: list[str]) -> Optional[str]:
    path.append(node.id)
    if node.kind == "action":
        return node.value
    if node.kind == "condition":
        return node.value if world.holds(node.value) else None
    if node.kind == "sequence":
        last = None
        for child in node.children:
            result = _walk(child, world, path)
            if result is None:
                return None
            last = result
        return last
    # selector: the first child that produces something wins
    for child in node.children:
        result = _walk(child, world, path)
        if result is not None:
            return result
    return None


def decide(spec: NPCSpec, world: World) -> Decision:
    """Walk the tree and validate the outcome against the rules."""
    path: list[str] = []
    for root in spec.behaviourTree:
        action = _walk(root, world, path)
        if action is not None:
            if spec.may_do(action):
                return Decision(action=action, path=path, allowed=True, reason=f"{action} is in allowedActions")
            # The tree asked for something the spec forbids: refuse, never run it.
            return Decision(action=action, path=path, allowed=False, reason=f"{action} is not in allowedActions")
    return Decision(action=None, path=path, allowed=False, reason="no node matched")


class NpcRuntime:
    """One NPC's loop, with a memory, a world view and a latency budget."""

    def __init__(
        self,
        spec: NPCSpec,
        memory: Optional[NpcMemory] = None,
        fallback: str = "patrol",
        dialogue: Optional[Callable[[NPCSpec, Decision, list[MemoryEntry]], str]] = None,
        budget_ms: int = 50,
    ):
        self.spec = spec
        self.memory = memory or NpcMemory(spec)
        self.fallback = fallback
        self.dialogue = dialogue
        self.budget_ms = budget_ms
        self.day = 0
        self.last_event: dict[str, Any] = {}

    def tick(self, world: World) -> dict[str, Any]:
        """One turn: observe, recall, decide, act (or fall back), record."""
        start = time.perf_counter()
        recalled = self.memory.recall(today=self.day)
        decision = decide(self.spec, world)
        elapsed_ms = (time.perf_counter() - start) * 1000

        if elapsed_ms > self.budget_ms:
            action, source = self.fallback, "fallback: budget"
        elif decision.allowed and decision.action:
            action, source = decision.action, "tree"
        else:
            # Offline scripted fallback: the NPC keeps doing something sane
            # even when no tree node matched or the rules refused.
            action, source = (self.fallback if self.spec.may_do(self.fallback) else "patrol"), "fallback: no match"

        line = ""
        if self.dialogue is not None and action == "talk":
            try:
                line = self.dialogue(self.spec, decision, recalled)[:200]
            except Exception as e:  # a model must never break the game loop
                line = f"(the NPC hesitates: {type(e).__name__})"

        self.memory.remember("working", f"tick {self.day}: {action}", day=self.day)
        event = {
            "npc": self.spec.id,
            "action": action,
            "source": source,
            "decision": decision.to_dict(),
            "recalled": len(recalled),
            "line": line,
            "elapsed_ms": round(elapsed_ms, 3),
        }
        self.last_event = event
        return event

    def transcript(self, worlds: list[World]) -> list[dict[str, Any]]:
        """Play several turns and return each one with the memories it recalled.

        [day] advances per turn, so expiry and summarization actually happen
        inside a transcript instead of only in unit tests.
        """
        turns: list[dict[str, Any]] = []
        for i, world in enumerate(worlds):
            self.day = i
            recalled = self.memory.recall(today=self.day)
            event = self.tick(world)
            event["day"] = self.day
            event["memories"] = [{"tier": m.tier, "text": m.text, "day": m.day} for m in recalled]
            turns.append(event)
        return turns

    def relationship(self, other: str, value: str) -> None:
        """Record how this NPC now feels about another -- the relationship tier."""
        self.spec.relationships[other] = value[:80]
        self.memory.remember("relationship", f"{other}: {value}", day=self.day, importance=4)


__all__ = ["Decision", "MemoryEntry", "NpcMemory", "NpcRuntime", "World", "decide"]
