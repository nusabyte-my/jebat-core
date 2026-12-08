"""The Art Studio: a style bible and sprite sheets from a spec.

The plan's Art Studio workspace and its Design skill pack (art-direction,
moodboard, anti-slop-review, visual-consistency). Everything here is
deterministic and dependency-free:

  style_bible(spec)   the palette, the contrast ratios, the typography and
                      the do/don't list -- read from the spec's artBible,
                      with every colour pair's WCAG ratio computed
  sprite_sheet(...)   a tiny SVG sprite: a silhouette per entity kind,
                      drawn from the palette -- readable, valid, and
                      inspectable in a browser or a test

No image model, no Blender: a sprite here is a few rectangles and a shape,
which is exactly what a greybox needs. When the image tools are installed,
they replace the drawing, not the contract.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Any

from jebat.features.game_studio.design import contrast_ratio
from jebat.features.game_studio.spec import GameSpec

# A silhouette per entity kind: the shape read at 16px, before any detail.
_SHAPES = {
    "player": "M8 2 L12 6 L10 6 L10 12 L14 12 L14 16 L8 16 L8 10 L6 10 L6 16 L2 16 L2 12 L5 12 L5 6 L4 6 Z",
    "enemy": "M2 6 L6 2 L10 2 L14 6 L14 12 L10 16 L6 16 L2 12 Z",
    "npc": "M8 1 A4 4 0 1 1 7.9 1 M8 6 L8 12 M4 9 L12 9 M6 12 L4 16 M10 12 L12 16",
    "item": "M8 1 L10 5 L15 5 L11 8 L13 13 L8 10 L3 13 L5 8 L1 5 L6 5 Z",
    "tile": "M1 1 H15 V15 H1 Z",
    "goal": "M3 1 H13 V15 H3 Z M6 5 H10 V8 H6 Z",
    "prop": "M2 14 L8 2 L14 14 Z",
    "spawn": "M8 2 A6 6 0 1 1 7.9 2 M8 6 A2 2 0 1 1 7.9 6",
}

_FONTS = (
    "monospace for HUD numbers -- they align, and a game's numbers are its honesty",
    "one display face for titles, never more",
)


@dataclass
class StyleBible:
    """A spec's visual direction, with the numbers that back it."""

    direction: str
    palette: list[str]
    contrast: list[dict[str, Any]] = field(default_factory=list)
    typography: list[str] = field(default_factory=lambda: list(_FONTS))
    dos: list[str] = field(default_factory=list)
    donts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "direction": self.direction,
            "palette": list(self.palette),
            "contrast": list(self.contrast),
            "typography": list(self.typography),
            "dos": list(self.dos),
            "donts": list(self.donts),
        }


def _hexes(text: str) -> list[str]:
    import re

    return re.findall(r"#[0-9a-fA-F]{6}", text)


def style_bible(spec: GameSpec) -> StyleBible:
    """Read the spec's artBible into a style bible, computing every contrast pair."""
    palette = _hexes(" ".join(spec.artBible.values()))
    # The page itself uses ink on paper; a bible that measured only the
    # accent would have nothing to say about readability.
    for neutral in ("#14110e", "#e8e2d8"):
        if neutral not in palette:
            palette.append(neutral)
    contrast = []
    for i, a in enumerate(palette):
        for b in palette[i + 1:]:
            ratio = round(contrast_ratio(a, b), 2)
            contrast.append(
                {"a": a, "b": b, "ratio": ratio, "passesAA": ratio >= 4.5, "passesAA18": ratio >= 3.0}
            )
    direction = spec.artBible.get("direction", "")
    dos = [
        "one readable silhouette per role, distinguishable in grey",
        "keep the palette small -- every colour earns its place",
        f"the accent ({palette[0] if palette else 'one colour'}) marks what the player should look at",
    ]
    donts = [
        "no gradients on gameplay elements",
        "no more than one icon style",
        "no decoration that competes with the goal",
    ]
    if contrast and min(c["ratio"] for c in contrast) < 3.0:
        worst = min(contrast, key=lambda c: c["ratio"])
        donts.append(f"do not put {worst['a']} and {worst['b']} together -- they contrast {worst['ratio']}:1")
    return StyleBible(direction=direction, palette=palette, contrast=contrast, dos=dos, donts=donts)


def _silhouette(kind: str, color: str) -> str:
    shape = _SHAPES.get(kind, _SHAPES["tile"])
    return f'<path d="{shape}" fill="{color}" />'


def sprite_sheet(spec: GameSpec, size: int = 48) -> str:
    """A valid SVG sprite sheet: one silhouette per entity kind in the spec.

    Kinds are drawn in the order they first appear in the scenes; colours
    cycle through the palette, so a kind is never invisible against its
    neighbour.
    """
    palette = _hexes(" ".join(spec.artBible.values())) or ["#e8e2d8", "#c97a40"]
    kinds: list[str] = []
    for scene in spec.scenes:
        for entity in scene.entities:
            if entity.kind not in kinds:
                kinds.append(entity.kind)
    if not kinds:
        kinds = ["tile"]
    width = size * len(kinds)
    cells = []
    for i, kind in enumerate(kinds):
        color = palette[i % len(palette)]
        x = i * size
        cells.append(
            f'<g transform="translate({x}, 0) scale({size / 16})">'
            f"{_silhouette(kind, color)}"
            f"</g>"
            f'<text x="{x + size / 2}" y="{size - 4}" font-family="monospace" font-size="8" '
            f'fill="{palette[-1]}" text-anchor="middle">{html.escape(kind)}</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{size}" '
        f'viewBox="0 0 {width} {size}" role="img" aria-label="{html.escape(spec.id)} sprite sheet">'
        + "".join(cells)
        + "</svg>"
    )


__all__ = ["StyleBible", "sprite_sheet", "style_bible"]
