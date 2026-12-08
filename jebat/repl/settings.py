"""The REPL's theme and settings, read from the one config file.

Nothing new is stored: these are keys in JEBAT's existing config (``repl.*``), so
``~/.jebat/config.yaml`` or ``JEBAT_REPL_*`` environment variables set them like any
other setting. Defaults keep the REPL as it is when nothing is set.

    repl:
      theme: workshop      # workshop | mono
      shimmer: true        # the startup sweep
      box: true            # the bordered prompt
"""

from __future__ import annotations

from dataclasses import dataclass

MONO = "mono"
WORKSHOP = "workshop"
THEMES = (WORKSHOP, MONO)


def _flag(value, default: bool) -> bool:
    """A config value as a bool: real booleans and the usual strings, anything else the default."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    return default


@dataclass(frozen=True)
class ReplSettings:
    """What the REPL's presentation reads: theme, shimmer, box."""

    theme: str = WORKSHOP
    shimmer: bool = True
    box: bool = True


def from_config(config) -> ReplSettings:
    """Settings from a loaded JebatConfig (any object with a ``get(key, default)``)."""
    theme = config.get("repl.theme", WORKSHOP)
    if theme not in THEMES:
        theme = WORKSHOP
    return ReplSettings(
        theme=theme,
        shimmer=_flag(config.get("repl.shimmer", True), True),
        box=_flag(config.get("repl.box", True), True),
    )


__all__ = ["MONO", "ReplSettings", "THEMES", "WORKSHOP", "from_config"]
