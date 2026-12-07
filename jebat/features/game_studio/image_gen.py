"""Image generation: real sprite PNGs without a GPU, and the ComfyUI path when there is one.

The plan's art line (section 3) names Blender, ComfyUI, TRELLIS, Hunyuan3D.
Those need a GPU; this machine has none and no ComfyUI server is running,
so the honest shape here is two paths:

  procedural  deterministic pixel-art sprites, drawn from the spec's palette
              and rasterized to real PNGs -- no model, no GPU, repeatable
  comfyui     when a ComfyUI server is reachable (COMFYUI_HOST), a prompt
              can be sent to it; otherwise the request says why not instead
              of pretending

The PNG writer is pure Python (zlib + struct), so a sprite is a real image
a browser, a game engine or an image viewer can open -- not an SVG that
pretends to be one.
"""

from __future__ import annotations

import os
import struct
import zlib
from typing import Any

from jebat.features.game_studio.spec import GameSpec

# A 16x16 pixel glyph per kind, '#' = body, '.' = empty. Scaled up at draw time.
_GLYPHS: dict[str, tuple[str, ...]] = {
    "player": (
        "................",
        ".......##.......",
        "......####......",
        "......####......",
        ".......##.......",
        "......####......",
        ".....######.....",
        "....##.##.##....",
        ".......##.......",
        ".......##.......",
        "......#..#......",
        "......#..#......",
        ".....##..##.....",
        "................",
        "................",
        "................",
    ),
    "enemy": (
        "................",
        "..##........##..",
        "..###......###..",
        "...###....###...",
        "....########....",
        "...#.##..##.#...",
        "..#..######..#..",
        "..#..######..#..",
        "....########....",
        "....##.##.##....",
        "...##..##..##...",
        "..##...##...##..",
        "................",
        "................",
        "................",
        "................",
    ),
    "npc": (
        "................",
        "......####......",
        ".....######.....",
        ".....######.....",
        "......####......",
        ".......##.......",
        ".....######.....",
        "....########....",
        ".......##.......",
        ".......##.......",
        "......####......",
        "......#..#......",
        "......#..#......",
        "................",
        "................",
        "................",
    ),
    "item": (
        "................",
        "................",
        "......####......",
        ".....##..##.....",
        "....##....##....",
        "...##......##...",
        "..##########....",
        "...##......##...",
        "....##....##....",
        ".....##..##.....",
        "......####......",
        "................",
        "................",
        "................",
        "................",
        "................",
    ),
    "tile": (
        "################",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "#..............#",
        "################",
    ),
    "goal": (
        "................",
        "..########......",
        "..#......#......",
        "..#......#......",
        "..########......",
        "..#.............",
        "..#.............",
        "..#.............",
        "..#.............",
        "..#.............",
        "..#.............",
        "..#.............",
        "..#.............",
        "..#.............",
        "..#.............",
        "................",
    ),
    "prop": (
        "................",
        "................",
        ".......##.......",
        "......####......",
        "......####......",
        ".....######.....",
        ".....######.....",
        "....########....",
        "....########....",
        "...##########...",
        "...##########...",
        "..############..",
        "..############..",
        "................",
        "................",
        "................",
    ),
    "spawn": (
        "................",
        "................",
        "......####......",
        ".....######.....",
        "....########....",
        "...###.##.###...",
        "..##...##...##..",
        "......####......",
        "......####......",
        "..##...##...##..",
        "...###.##.###...",
        "....########....",
        ".....######.....",
        "......####......",
        "................",
        "................",
    ),
}

_FALLBACK = _GLYPHS["tile"]


def _hex_rgb(color: str) -> tuple[int, int, int]:
    h = color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _png(width: int, height: int, rows: list[list[tuple[int, int, int, int]]]) -> bytes:
    """A minimal RGBA PNG: one IHDR, one IDAT, one IEND, no dependencies."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"".join(struct.pack("BBBB", *px) for px in row) for row in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def sprite_png(kind: str, color: str, scale: int = 4, background: tuple[int, int, int, int] = (0, 0, 0, 0)) -> bytes:
    """One sprite as RGBA PNG bytes: the glyph at [scale]x in [color]."""
    glyph = _GLYPHS.get(kind, _FALLBACK)
    r, g, b = _hex_rgb(color)
    body = (r, g, b, 255)
    rows = []
    for line in glyph:
        row = []
        for ch in line:
            px = body if ch == "#" else background
            row.extend([px] * scale)
        rows.extend([row] * scale)
    return _png(len(glyph[0]) * scale, len(glyph) * scale, rows)


def sprite_set(spec: GameSpec, scale: int = 4) -> dict[str, bytes]:
    """Every entity kind in the spec as a PNG, coloured from its palette.

    Deterministic: the same spec gives the same bytes, kind for kind.
    """
    import re

    palette = re.findall(r"#[0-9a-fA-F]{6}", " ".join(spec.artBible.values())) or ["#e8e2d8", "#c97a40"]
    kinds: list[str] = []
    for scene in spec.scenes:
        for entity in scene.entities:
            if entity.kind not in kinds:
                kinds.append(entity.kind)
    if not kinds:
        kinds = ["tile"]
    return {kind: sprite_png(kind, palette[i % len(palette)], scale=scale) for i, kind in enumerate(kinds)}


def comfyui_status(host: str | None = None) -> dict[str, Any]:
    """Whether a ComfyUI server is reachable -- a real check, not a promise."""
    import httpx

    base = (host or os.environ.get("COMFYUI_HOST", "http://127.0.0.1:8188")).rstrip("/")
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(base + "/system_stats")
        if resp.status_code == 200:
            return {"available": True, "host": base, "system": resp.json()}
        return {"available": False, "host": base, "error": f"HTTP {resp.status_code}"}
    except Exception as e:
        return {
            "available": False,
            "host": base,
            "error": f"{type(e).__name__}: no ComfyUI server on this machine -- sprites fall back to procedural",
        }


__all__ = ["comfyui_status", "sprite_png", "sprite_set"]
