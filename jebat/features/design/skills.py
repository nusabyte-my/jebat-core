"""The taste router: which design skill serves which brief.

Section 4 of the design plan. A brief ("redesign the dashboard",
"animate the hero", "audit accessibility") is routed to one primary skill
and its supporting capabilities, with an explicit precedence so a skill
can never override the trust boundaries.

The skills are declared data, not code paths: each is a name, what it is
good at (keywords), and its capabilities. Routing is a deterministic
score -- a keyword hit weighs more in a skill's own domain than a
supporting one -- so it can be tested against benchmark briefs.

Precedence (the plan's own rule):
  security and accessibility constraints
  > approved project identity
  > task brief
  > primary skill
  > supporting skills
Only the last two are chosen here; the rest are applied by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional


@dataclass(frozen=True)
class Skill:
    """One design skill: a name, what it is for, and the words that route to it."""

    name: str
    purpose: str
    keywords: tuple = ()
    capabilities: tuple = ()
    priority: str = "P1"     # the plan's priority, kept for ordering ties
    source: str = ""        # where it comes from (a repo URL), for provenance
    version: str = ""       # pinned when approved

    def matches(self, text: str) -> int:
        """How strongly a brief's text hits this skill: 2 per keyword, 1 per word in the purpose."""
        score = sum(2 for kw in self.keywords if kw in text)
        score += sum(1 for word in set(self.purpose.lower().split()) if len(word) > 4 and word in text)
        return score

    def __repr__(self) -> str:  # keep error messages short
        return f"Skill({self.name!r})"


# The registry from the plan's section 4 table, as data. Pinned versions are
# filled when a skill is actually vendored; until then `version` is empty and
# the router says so in its answer.
SKILLS: tuple[Skill, ...] = (
    Skill("frontend-design", "design direction for a new interface",
          ("landing", "new page", "hero", "direction", "brand", "web design"),
          ("direction", "layout", "composition"), "P0", "https://github.com/anthropics/skills"),
    Skill("impeccable", "critique, audit and polish of an existing interface",
          ("redesign", "polish", "audit", "review", "improve", "clean up", "critique"),
          ("critique", "audit", "polish"), "P0", "https://github.com/pbakaus/impeccable"),
    Skill("taste", "composition and anti-generic design choices",
          ("generic", "boring", "template", "composition", "distinct", "looks ai"),
          ("composition", "anti-generic"), "P0", "https://github.com/Leonxlnx/taste-skill"),
    Skill("ui-ux-pro", "structured design knowledge for product UI",
          ("dashboard", "ui", "ux", "component", "design system", "tokens"),
          ("system", "knowledge", "accessibility"), "P0", "https://github.com/nextlevelbuilder/ui-ux-pro-max-skill"),
    Skill("antislop", "detecting and removing AI-generated tells",
          ("slop", "ai looking", "gradient", "glow", "generic", "template", "emoji label"),
          ("detection", "rules"), "P0", "https://github.com/miqdadbadjuber/anti-slop"),
    Skill("emil-design-engineering", "interaction and animation craft",
          ("animation", "motion", "transition", "interaction", "micro", "hover"),
          ("motion", "interaction"), "P1", "https://github.com/emilkowalski/skills"),
    Skill("baseline-ui", "interface consistency across a product",
          ("consistency", "components", "states", "ui kit", "variants"),
          ("consistency", "components"), "P1", "https://github.com/ibelick/ui-skills"),
    Skill("stitch-skills", "design exploration workflows",
          ("explore", "variants", "prototype", "ideas", "moodboard"),
          ("exploration", "prototyping"), "P1", "https://github.com/google-labs-code/stitch-skills"),
    Skill("vercel-agent-skills", "frontend engineering and release hygiene",
          ("release", "deploy", "performance", "next", "implement", "build"),
          ("engineering", "release"), "P0", "https://github.com/vercel-labs/agent-skills"),
)

# Rules that always outrank a skill's advice (the plan's precedence, in code).
ABSOLUTE = ("security", "accessibility")


@dataclass
class Route:
    """What the router decided: one primary, its supporting capabilities, and why."""

    brief: str
    primary: Optional[Skill]
    supporting: list[Skill] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "brief": self.brief,
            "primary": self.primary.name if self.primary else None,
            "supporting": [s.name for s in self.supporting],
            "reason": self.reason,
            "precedence": list(ABSOLUTE) + ["approved project identity", "task brief", "primary skill", "supporting skills"],
            "unpinned": [s.name for s in ([self.primary] if self.primary else []) + self.supporting if not s.version],
        }


def route(brief: str, skills: Iterable[Skill] = SKILLS, k: int = 3) -> Route:
    """Route [brief] to its primary skill and up to [k] supporting ones.

    An accessibility or security brief is never overridden by a taste skill:
    those constraints win by precedence, and the router says so.
    """
    text = (brief or "").lower().strip()
    if not text:
        return Route(brief, None, reason="empty brief: nothing to route")
    scored = sorted(
        ((skill.matches(text), skill) for skill in skills),
        key=lambda pair: (-pair[0], pair[1].priority, pair[1].name),
    )
    scored = [(n, s) for n, s in scored if n > 0]
    if not scored:
        return Route(brief, None, reason="no skill matches: use the default frontend-design direction or ask for references")
    primary = scored[0][1]
    supporting = [s for _, s in scored[1:k]]
    note = f"'{text[:60]}' -> {primary.name}"
    if any(word in text for word in ABSOLUTE):
        note += " (security/accessibility constraints outrank it)"
    return Route(brief, primary, supporting, note)


def registry() -> list[dict]:
    """The skill registry as rows: name, purpose, priority, source, version."""
    return [
        {"name": s.name, "purpose": s.purpose, "priority": s.priority,
         "source": s.source, "version": s.version or "unpinned"}
        for s in SKILLS
    ]


__all__ = ["ABSOLUTE", "Route", "SKILLS", "Skill", "registry", "route"]
