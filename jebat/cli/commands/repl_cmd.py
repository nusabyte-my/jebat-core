"""``jebat repl`` -- start the one REPL, with overrides applied up front.

The REPL itself is ``jebat.repl.ReplLoop``; this command only reads the flags and hands them in,
so the loop has no CLI knowledge of its own.

Flags (all optional): ``--model``, ``--provider``, ``--preset``, ``--mode``,
``--safety auto|confirm|dangerous``, ``--yolo`` (safety dangerous), ``--session <id>`` (resume),
``--ephemeral`` (save nothing), ``--system <text>`` (system prompt).
"""

from __future__ import annotations

from typing import Any


def repl_command(args: Any) -> int:
    """Start the interactive REPL session and return its exit status."""
    from jebat.repl import ReplLoop

    repl = ReplLoop(
        session_id=getattr(args, "session", None),
        ephemeral=bool(getattr(args, "ephemeral", False)),
        system_prompt=getattr(args, "system", None),
    )

    repl.model_override = getattr(args, "model", None)
    repl.provider_override = getattr(args, "provider", None)
    repl.preset = getattr(args, "preset", None)
    repl.mode = getattr(args, "mode", None)

    safety = "dangerous" if getattr(args, "yolo", False) else getattr(args, "safety", None)
    if safety in ("auto", "confirm", "dangerous"):
        repl.safety_mode = safety

    try:
        repl.run()
    except (KeyboardInterrupt, EOFError):
        pass
    return 0


__all__ = ["repl_command"]
