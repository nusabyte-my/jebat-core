"""JEBAT design-skill tools: what the taste router exposes over MCP.

- design_skill_resolve: route a brief to its primary design skill and
  supporting ones, with the precedence rules spelled out.
- design_skill_registry: the known skills, their purpose, priority,
  provenance and whether their version is pinned yet.

Neither writes anything: routing is a read-only decision, and a skill is
only vendored (pinned) by a person.
"""

from __future__ import annotations

from typing import Any, Dict

from jebat.tools import register_tool


@register_tool(
    "design_skill_resolve",
    schema={
        "type": "object",
        "properties": {
            "brief": {"type": "string", "description": "The task in your own words, e.g. 'redesign the dashboard'"},
            "k": {"type": "integer", "description": "Supporting skills at most", "default": 3},
        },
        "required": ["brief"],
    },
    safety_tier="auto",
    timeout=10,
    description="Route a design brief to its primary skill and supporting capabilities (precedence: security/accessibility > project identity > brief > primary > supporting).",
)
async def design_skill_resolve(brief: str, k: int = 3) -> Dict[str, Any]:
    from jebat.features.design.skills import route

    return {"status": "ok", **route(brief, k=max(1, min(int(k), len(route(brief).supporting) + 3))).to_dict()}


@register_tool(
    "design_skill_registry",
    schema={"type": "object", "properties": {}},
    safety_tier="auto",
    timeout=10,
    description="The known design skills: purpose, priority, source and whether the version is pinned.",
)
async def design_skill_registry() -> Dict[str, Any]:
    from jebat.features.design.skills import registry

    rows = registry()
    return {"status": "ok", "count": len(rows), "skills": rows}


__all__ = ["design_skill_registry", "design_skill_resolve"]
