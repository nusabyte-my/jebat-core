"""Model routing by sensitivity: the task decides who may see it.

A prompt is not only routed by capability, it is routed by what it carries.
This module classifies a request's sensitivity and picks a route from the
configured providers:

- **secret** -- credentials, keys, tokens: never leaves this machine. Only a
  local provider, and a refusal when there is none.
- **private** -- the person's own code, files, prompts, customer data: local
  by default; an approved external provider only when the policy allows it
  explicitly.
- **public** -- general knowledge, docs questions: any configured provider,
  local preferred when it is capable (cheapest, and it keeps the habit).

The policy is data (`RoutingPolicy`), the decision is a pure function
(`decide`), and the caller applies it. Nothing here calls a model.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

LEVELS = ("public", "private", "secret")

# What bumps a prompt's level. Broad on purpose: an over-classified prompt
# goes local, an under-classified one leaks.
_MARKERS = {
    "secret": (
        "sk-", "ghp_", "github_pat_", "akia", "asia", "aiza", "xox", "-----begin",
        "api_key", "api key", "secret_key", "secret key", "password", "passwd",
        "bearer ", "private key", "access token", "refresh token",
    ),
    "private": (
        ".env", "id_rsa", "credentials", "customer", "client", "tenant",
        "internal", "confidential", "proprietary", "my code", "our code",
        "the repo", "my repo", "my project", "our project", "database",
        "production", "prod ", "staging", "salary", "contract", "legal",
        "medical", "passport", "address", "phone number", "email list",
    ),
}


@dataclass(frozen=True)
class Provider:
    """One place to run a model: where it runs, and what it may see."""

    name: str
    local: bool
    models: tuple = ()
    max_level: str = "private"   # the most sensitive content it may see
    cost: str = ""              # free text, for tie-breaking ("free", "$$")

    def may_see(self, level: str) -> bool:
        return LEVELS.index(level) <= LEVELS.index(self.max_level)


@dataclass(frozen=True)
class RoutingPolicy:
    """Who may see what. The default: local for everything private or worse."""

    providers: tuple = ()
    # External providers must be named here for private content; secret never leaves.
    allow_private_external: tuple = ()
    prefer_local_public: bool = True

    @classmethod
    def from_config(cls, config=None) -> "RoutingPolicy":
        """Build from JEBAT's config (model_route.*), falling back to the defaults."""
        providers = [
            Provider("local", True, max_level="secret", cost="free"),
            Provider("openai", False, max_level="public"),
            Provider("anthropic", False, max_level="public"),
            Provider("google", False, max_level="public"),
            Provider("openrouter", False, max_level="public"),
        ]
        if config is None:
            return cls(providers=tuple(providers))
        raw = config.get("model_route.providers") or {}
        if isinstance(raw, dict):
            built = []
            for name, spec in raw.items():
                spec = spec or {}
                built.append(Provider(
                    name=name,
                    local=bool(spec.get("local", name == "local")),
                    models=tuple(spec.get("models") or ()),
                    max_level=str(spec.get("max_level", "private")),
                    cost=str(spec.get("cost", "")),
                ))
            if built:
                providers = built
        allow = config.get("model_route.allow_private_external") or []
        return cls(
            providers=tuple(providers),
            allow_private_external=tuple(allow) if isinstance(allow, (list, tuple)) else (),
        )


@dataclass
class Route:
    """The decision: a level, a provider (or none), why, and the markers that raised it."""

    level: str
    provider: Optional[Provider]
    model: str = ""
    reason: str = ""
    raised_by: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "provider": self.provider.name if self.provider else None,
            "local": bool(self.provider and self.provider.local),
            "model": self.model,
            "reason": self.reason,
            "raised_by": self.raised_by,
        }


def classify(text: str) -> tuple:
    """(level, markers): the highest level the text's markers imply."""
    lowered = (text or "").lower()
    for level in ("secret", "private"):
        hits = [m for m in _MARKERS[level] if m in lowered]
        if hits:
            return level, hits[:5]
    return "public", []


def candidates_for(level: str, policy: RoutingPolicy) -> tuple:
    """(providers that may see this level, why) -- the whole policy, in one place."""
    candidates = [p for p in policy.providers if p.may_see(level)]
    if level == "secret":
        return [p for p in candidates if p.local], "secret content never leaves this machine"
    if level == "private":
        # An explicitly allowed external provider may see private content, so it
        # counts for this level even when its own max_level does not reach it --
        # the policy's word is the exception, and it is a person's decision.
        allowed_external = [
            p for p in policy.providers
            if not p.local and p.name in policy.allow_private_external
        ]
        local = [p for p in candidates if p.local]
        return local + allowed_external, (
            "private content stays local" if local else (
                "no local provider; the policy allows an external one" if allowed_external
                else "no provider may see private content"
            )
        )
    if policy.prefer_local_public:
        candidates = sorted(candidates, key=lambda p: (not p.local,))
    return candidates, "public content: preferred provider"


def decide(prompt: str, policy: RoutingPolicy, model: str = "") -> Route:
    """Route one prompt under [policy].

    Secret content goes to a local provider or nowhere; private content to
    local (or an explicitly allowed external one); public content to the
    preferred provider. A model name is passed through only to a provider
    that lists it (or when no provider lists any).
    """
    level, markers = classify(prompt)
    candidates, reason = candidates_for(level, policy)
    if not candidates:
        return Route(level, None, reason=f"{reason} -- but no configured provider may see {level} content", raised_by=markers)
    chosen = candidates[0]
    picked = model if model and (not chosen.models or model in chosen.models) else (chosen.models[0] if chosen.models else "")
    return Route(level, chosen, model=picked, reason=reason, raised_by=markers)


def default_policy() -> RoutingPolicy:
    return RoutingPolicy.from_config()


__all__ = ["LEVELS", "Provider", "Route", "RoutingPolicy", "classify", "decide", "default_policy"]
