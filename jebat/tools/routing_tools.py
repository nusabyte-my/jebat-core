"""JEBAT routing tools: which provider may see this prompt.

- model_route: classify a prompt's sensitivity and decide where it runs
  (a local provider for secret content, local by default for private,
  the preferred one for public). It answers a decision; it calls no model.

The policy comes from the config (model_route.*) -- providers with their
`local`, `max_level` and `models`, plus which external ones private
content may reach. The default: local for everything private or worse.
"""

from __future__ import annotations

from typing import Any, Dict

from jebat.tools import register_tool


@register_tool(
    "model_route",
    schema={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "The text (or a summary of the task) to route"},
            "model": {"type": "string", "description": "A model you would like, if the provider lists it", "default": ""},
        },
        "required": ["prompt"],
    },
    safety_tier="auto",
    timeout=10,
    description="Route a prompt by sensitivity: secret content never leaves this machine, private content stays local by default, public content goes to the preferred provider. Answers the decision (level, provider, model, why) and calls no model.",
)
async def model_route(prompt: str, model: str = "") -> Dict[str, Any]:
    from jebat.config import load_config
    from jebat.llm.routing import RoutingPolicy, decide

    policy = RoutingPolicy.from_config(load_config())
    return {"status": "ok", **decide(prompt, policy, model=model).to_dict()}


__all__ = ["model_route"]
