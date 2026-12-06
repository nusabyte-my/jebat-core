"""Tenant-aware memory scoping: one user's memories are never another's.

The memory manager already carries a ``user_id`` on every memory and filters
by it -- in the legacy layer, and in the enhanced merge (a trace with a
different user_id is skipped, while shared traces with none stay visible).
What was missing is the boundary around it:

- **A scope is a value, not a convention.** ``scope_for(user_id)`` returns a
  ``MemoryScope`` that refuses an empty or wildcard id; callers pass
  ``scope.user_id`` down, never a raw string they might leave blank.
- **Every entry point is scoped.** The chat and memory endpoints in the API
  already pass ``request.user_id``; the helpers here are what new code calls
  so a forgotten argument is a loud error, not a cross-tenant read.
- **The check is testable.** ``assert_scoped`` verifies a result list holds
  nothing from another scope, and the tests use it against a real manager.

It is deliberately small: the manager owns storage, this owns the rule.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# What may name a tenant: the API's user ids are short slugs, an email, or an
# id from the auth layer. No wildcards, no separators that could be glued into
# another id ("alice" + "*" must never become "alice*").
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$")
_WILDCARDS = {"", "*", "all", "any", "default*", "%"}

SHARED = "shared"  # the scope of traces anyone signed in may read


class ScopeError(ValueError):
    """A memory call was made without a real tenant."""


@dataclass(frozen=True)
class MemoryScope:
    """One tenant's view of memory: its user id, and the shared traces it may also read."""

    user_id: str

    def owns(self, memory) -> bool:
        """Whether [memory] belongs to this scope (its own, or a shared trace)."""
        meta = getattr(memory, "metadata", None)
        owner = getattr(meta, "user_id", None) if meta is not None else None
        return owner is None or owner == self.user_id


def scope_for(user_id: str | None) -> MemoryScope:
    """The scope a request runs in. A missing or wildcard id is an error, never "everyone"."""
    candidate = (user_id or "").strip()
    if candidate.lower() in _WILDCARDS or not _ID.match(candidate):
        raise ScopeError(f"not a tenant id: {user_id!r} -- memory calls need one real user")
    return MemoryScope(candidate)


def assert_scoped(memories, scope: MemoryScope) -> None:
    """Raise unless every memory is this scope's. For tests and the API's own guard."""
    leaked = [m for m in memories if not scope.owns(m)]
    if leaked:
        raise ScopeError(
            f"{len(leaked)} memory(ies) from another scope: "
            + ", ".join(sorted({getattr(getattr(m, 'metadata', None), 'user_id', '?') for m in leaked}))
        )


__all__ = ["MemoryScope", "ScopeError", "SHARED", "assert_scoped", "scope_for"]
