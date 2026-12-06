"""The slash palette: fuzzy-filtered command suggestions as you type.

The registry lives in ``ui.COMMANDS``; this module only ranks and renders it. Matching is a
subsequence match on the command name and its help text (so ``/hst`` finds ``history``),
scored by a prefix run, and each alias only shows once.
"""

from __future__ import annotations

from .ui import COMMANDS, Command


def _score(name: str, query: str) -> int:
    """Higher is better; 0 means no match. Consecutive characters beat scattered ones."""
    if not query:
        return 1
    name, q = name.lower(), query.lower()
    score, pos = 0, 0
    for ch in q:
        found = name.find(ch, pos)
        if found < 0:
            return 0
        score += 1 + (1 if found == pos else 0)
        pos = found + 1
    return score + (len(q) * 2 if name.startswith(q) else 0)


def suggest(query: str, limit: int = 8) -> list[Command]:
    """Commands matching [query], best first, each entry once."""
    ranked: list[tuple[int, Command]] = []
    seen: set[str] = set()
    for name, entry in COMMANDS.items():
        if entry.name in seen:
            continue
        seen.add(entry.name)
        best = max(_score(name, query), _score(entry.name, query), _score(entry.help, query) // 2)
        if best:
            ranked.append((best, entry))
    ranked.sort(key=lambda pair: (-pair[0], pair[1].name))
    return [entry for _, entry in ranked[:limit]]


def render(entries: list[Command]) -> str:
    """The palette lines, plain text (the caller styles them)."""
    if not entries:
        return "  no matching commands"
    return "\n".join(f"  /{e.name:<12} {e.help}" for e in entries)


__all__ = ["render", "suggest"]
