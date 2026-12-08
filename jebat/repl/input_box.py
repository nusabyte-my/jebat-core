"""The REPL's input box and its status chips.

One bordered box holds the prompt and the moment's state, so there is no separate status
line above it:

    ╭──────────────────────────────────────────────╮
    │ > _                                          │
    ╰─ ollama-local/qwen35 · safety auto · 12 msgs ─╯

The top border is drawn before the prompt and the bottom border after the line is read, so
the box wraps whatever the person typed. Plain text (a `> ` prompt, no box) when the output
is not a terminal or NO_COLOR is set -- the same rule as the wordmark's shimmer.
"""

from __future__ import annotations

from .wordmark import supports_color

MAX_CHIPS = 4


def chips(provider: str, model: str, safety: str, messages: int) -> list[str]:
    """The bottom border's chips, most useful first, capped."""
    return [
        f"{provider}/{model}",
        f"safety {safety}",
        f"{messages} msgs",
    ][:MAX_CHIPS]


def prompt_text(provider: str, model: str, safety: str, messages: int) -> str:
    """The prompt line, with the box's top border when the terminal wants it."""
    if not supports_color():
        return "\n> "
    width = 60
    label = f" JEBAT · {provider}/{model} "
    top = "╭" + label.center(width - 2, "─")[: width - 2] + "╮"
    return f"\n{top}\n│ > "


def close_box(provider: str, model: str, safety: str, messages: int) -> str:
    """The bottom border with the chips, or nothing in plain mode."""
    if not supports_color():
        return ""
    width = 60
    inner = " · ".join(chips(provider, model, safety, messages))
    line = f"─ {inner} "
    bottom = "╰" + line.ljust(width - 2, "─")[: width - 2] + "╯"
    return bottom


__all__ = ["chips", "close_box", "prompt_text"]
