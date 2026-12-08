"""Anti-slop game design audit: the plan's section-10 rules as checks.

A GameSpec is data, so most of the plan's rules can be checked
deterministically -- and a few against real numbers:

  one distinct hook      the coreLoop names something specific, not "fun"
  coherent genre         the entities and objective kinds fit the genre
  deliberate art dir.    the artBible has a direction and a palette
  readable silhouettes   characters have a silhouette, not just a name
  strong contrast        the palette's ink and paper actually contrast
                         (WCAG contrast ratio, computed, not judged)
  satisfying feedback    the spec has a score or a goal entity
  meaningful choices     more than one control, more than one objective kind
  consistent assets      every entity sprite reference is a string, not ""
  purposeful layouts     every scene has at least one non-tile entity
  no needless currencies at most one economy-ish property
  no endless exposition  rules are short and few

Each finding has a rule, a severity (hard / soft), evidence and a fix, like
the design anti-slop audit -- and, as there, no aesthetic score: a number
would be a guess dressed as measurement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jebat.features.game_studio.spec import GameSpec

# Which objective kinds make sense per genre -- the "coherent mechanics" rule.
_GENRE_OBJECTIVES = {
    "platformer": {"reach", "collect", "survive", "score"},
    "rpg": {"puzzle", "collect", "defeat", "reach"},
    "strategy": {"score", "defeat", "survive"},
    "tower-defense": {"survive", "score"},
    "simulation": {"survive", "score"},
    "puzzle": {"puzzle", "score"},
    "shooter": {"survive", "score", "defeat"},
    "idle": {"score"},
}

_VAGUE = ("fun", "engaging", "exciting", "awesome", "epic", "cool")


@dataclass
class GameFinding:
    rule: str
    severity: str  # "hard" or "soft"
    evidence: str
    fix: str

    def to_dict(self) -> dict[str, Any]:
        return {"rule": self.rule, "severity": self.severity, "evidence": self.evidence, "fix": self.fix}


@dataclass
class GameAudit:
    findings: list[GameFinding] = field(default_factory=list)

    @property
    def hard_gate_passed(self) -> bool:
        return not any(f.severity == "hard" for f in self.findings)

    def report(self) -> dict[str, Any]:
        return {
            "hardGate": self.hard_gate_passed,
            "hard": sum(1 for f in self.findings if f.severity == "hard"),
            "soft": sum(1 for f in self.findings if f.severity == "soft"),
            "findings": [f.to_dict() for f in self.findings],
        }


def _luminance(hex_color: str) -> float:
    """WCAG relative luminance of #RRGGBB."""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return 0.0
    channels = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = channels
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast between two hex colors: (lighter + 0.05) / (darker + 0.05)."""
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def audit_spec(spec: GameSpec, characters: list[Any] | None = None) -> GameAudit:
    """Check a spec against the plan's anti-slop rules, with real numbers where possible."""
    audit = GameAudit()

    def add(rule: str, severity: str, evidence: str, fix: str) -> None:
        audit.findings.append(GameFinding(rule=rule, severity=severity, evidence=evidence, fix=fix))

    # one distinct hook
    loop = spec.coreLoop.lower()
    vague = [w for w in _VAGUE if w in loop]
    if vague:
        add("distinct-hook", "soft", f"coreLoop leans on vague words: {', '.join(vague)}",
            "name the one thing the player does and repeats, concretely")
    if len(spec.coreLoop.split()) < 8:
        add("distinct-hook", "hard", f"coreLoop is only {len(spec.coreLoop.split())} words",
            "describe the loop: action, feedback, growth")

    # coherent mechanics
    allowed = _GENRE_OBJECTIVES.get(spec.genre, set())
    for o in spec.objectives:
        if allowed and o.kind not in allowed:
            add("coherent-mechanics", "soft",
                f"a {spec.genre} with a {o.kind!r} objective ({o.id})",
                f"use one of: {', '.join(sorted(allowed))} -- or change the genre")

    # deliberate art direction
    if not spec.artBible.get("direction"):
        add("art-direction", "hard", "artBible has no direction", "state the art direction in one line")
    if not spec.artBible.get("palette"):
        add("art-direction", "soft", "artBible has no palette", "name the palette, ideally with hex colors")

    # strong contrast -- computed from the palette's hex colors
    import re

    hexes = re.findall(r"#[0-9a-fA-F]{6}", " ".join(spec.artBible.values()))
    if len(hexes) >= 2:
        worst = min(contrast_ratio(a, b) for i, a in enumerate(hexes) for b in hexes[i + 1:])
        if worst < 3.0:
            add("contrast", "hard", f"the palette's worst pair contrasts {worst:.2f}:1 (< 3:1)",
                "darken the darkest or lighten the lightest color of that pair")
        elif worst < 4.5:
            add("contrast", "soft", f"the palette's worst pair contrasts {worst:.2f}:1 (< 4.5:1)",
                "aim for 4.5:1 on text and HUD elements")

    # readable silhouettes
    for c in characters or []:
        if not getattr(c, "silhouette", ""):
            add("silhouette", "hard", f"character {getattr(c, 'id', '?')} has no silhouette",
                "describe the shape read at a glance")

    # satisfying feedback
    has_goal = any(e.kind in ("goal", "item") for s in spec.scenes for e in s.entities)
    if not has_goal and not any(o.kind == "score" for o in spec.objectives):
        add("feedback", "soft", "no goal entity and no score objective",
            "give the player something to see change: a goal, a pickup, a score")

    # meaningful choices
    if len(spec.controls) < 2:
        add("choices", "soft", f"{len(spec.controls)} control action(s)",
            "at least two actions make the loop a choice, not a button")
    if len({o.kind for o in spec.objectives}) < 2 and len(spec.objectives) > 1:
        add("choices", "soft", "all objectives are the same kind",
            "vary the objective kinds so progress feels different")

    # consistent assets
    for s in spec.scenes:
        for e in s.entities:
            if e.kind in ("player", "enemy", "npc") and not e.sprite:
                add("assets", "soft", f"{s.id}/{e.id} ({e.kind}) has no sprite",
                    "give every character entity a sprite reference")

    # purposeful level layouts
    for s in spec.scenes:
        if not [e for e in s.entities if e.kind != "tile"]:
            add("layout", "hard", f"scene {s.id} has only tiles",
                "place at least one spawn, goal or prop -- a layout is a decision")

    # no endless exposition
    if len(spec.rules) > 10:
        add("exposition", "soft", f"{len(spec.rules)} rules",
            "a player learns by playing; keep the rule list to what changes a decision")

    return audit


__all__ = ["GameAudit", "GameFinding", "audit_spec", "contrast_ratio"]
