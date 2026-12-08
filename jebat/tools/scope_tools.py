"""JEBAT scope tools (Wave 4): the authorization record active testing needs.

- sec_scope_create: sign a scope for an asset (owner, methods, window, rate,
  exclusions, emergency contact) and store it.
- sec_scope_list: every stored scope with its state (open / expired / not-yet
  / invalid).
- sec_scope_revoke: delete one -- it authorizes nothing afterwards.

The gate itself is jebat.features.security.scope.require_scope, called by
every active pentest tool before it touches the network; these tools are how
a scope is made, read and taken back.
"""

from __future__ import annotations

from typing import Any, Dict

from jebat.tools import register_tool


@register_tool(
    "sec_scope_create",
    schema={
        "type": "object",
        "properties": {
            "asset": {"type": "string", "description": "The host or domain authorized, e.g. jebat.online"},
            "owner": {"type": "string", "description": "Who owns the asset and authorized the test"},
            "methods": {"type": "string", "description": "Comma-separated: passive, active, intrusive", "default": "passive"},
            "hours": {"type": "number", "description": "How long it is valid (max 720 = 30 days)", "default": 24},
            "rate_limit": {"type": "string", "description": "e.g. '5 req/s'", "default": ""},
            "exclusions": {"type": "string", "description": "Comma-separated hosts/paths explicitly out of scope", "default": ""},
            "emergency_contact": {"type": "string", "description": "Who to call if testing breaks something", "default": ""},
            "note": {"type": "string", "description": "Why this test is being run", "default": ""},
        },
        "required": ["asset", "owner"],
    },
    safety_tier="confirm",
    timeout=20,
    description="Sign and store an authorization scope for active security testing (asset, owner, allowed methods, window, rate limit, exclusions, emergency contact). Active pentest tools refuse to run without one.",
)
async def sec_scope_create(
    asset: str,
    owner: str,
    methods: str = "passive",
    hours: float = 24,
    rate_limit: str = "",
    exclusions: str = "",
    emergency_contact: str = "",
    note: str = "",
) -> Dict[str, Any]:
    from jebat.features.security.scope import create_scope

    parsed = tuple(m.strip() for m in methods.split(",") if m.strip())
    scope = create_scope(
        asset,
        owner,
        methods=parsed or ("passive",),
        hours=hours,
        rate_limit=rate_limit,
        exclusions=tuple(e.strip() for e in exclusions.split(",") if e.strip()),
        emergency_contact=emergency_contact,
        note=note,
    )
    return {
        "status": "ok",
        "id": scope.id,
        "asset": scope.asset,
        "methods": list(scope.methods),
        "valid_until": scope.not_after,
        "digest": scope.digest(),
    }


@register_tool(
    "sec_scope_list",
    schema={"type": "object", "properties": {}},
    safety_tier="auto",
    timeout=10,
    description="Every stored authorization scope with its state (open, expired, not-yet, invalid).",
)
async def sec_scope_list() -> Dict[str, Any]:
    from jebat.features.security.scope import list_scopes

    rows = list_scopes()
    return {"status": "ok", "count": len(rows), "scopes": rows}


@register_tool(
    "sec_scope_revoke",
    schema={
        "type": "object",
        "properties": {"id": {"type": "string", "description": "The scope id to delete"}},
        "required": ["id"],
    },
    safety_tier="confirm",
    timeout=10,
    description="Delete an authorization scope: from now on it authorizes nothing.",
)
async def sec_scope_revoke(id: str) -> Dict[str, Any]:
    from jebat.features.security.scope import revoke_scope

    return {"status": "ok" if revoke_scope(id) else "not_found", "id": id}


__all__ = ["sec_scope_create", "sec_scope_list", "sec_scope_revoke"]
