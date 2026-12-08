"""WorldSpec: a seeded world, and a deterministic map you can render.

Section 7 of JEBAT-Game-Studio-Research-Plan.md:

  WorldSpec: seed, regions, navigation, spawnRules, factions,
             persistentEvents, version

The world is generated from its seed alone -- regions by a seeded flood
from biome centers, each region with its terrain, its faction, its spawn
rule -- so the same seed always gives the same map, and a person can edit
the spec and regenerate. The ASCII map is the renderer: readable in a
terminal, a test, or a diff, and honest about what the data is (biome per
tile) instead of pretending to be art.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

BIOMES = ("water", "grass", "forest", "mountain", "desert", "swamp")
TERRAIN_GLYPH = {
    "water": "~",
    "grass": ".",
    "forest": "^",
    "mountain": "A",
    "desert": ":",
    "swamp": "%",
}
NAVIGATION_MODES = ("walk", "swim", "fly", "climb")

MAX_REGIONS = 24
MAX_POINTS = 64


class Point(BaseModel):
    """One tile: its coordinates and its biome."""

    model_config = ConfigDict(extra="forbid")

    x: int = Field(ge=0, le=10_000)
    y: int = Field(ge=0, le=10_000)
    biome: str

    @field_validator("biome")
    @classmethod
    def _biome(cls, value: str) -> str:
        if value not in BIOMES:
            raise ValueError(f"unknown biome {value!r} (have: {', '.join(BIOMES)})")
        return value


class Region(BaseModel):
    """A named area: its center, its biome, its faction and its spawn rule."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    name: str = Field(max_length=60)
    center: tuple[int, int]
    biome: str
    faction: str = "independent"
    spawnRule: str = Field(default="", max_length=120, description="What appears here, in words")

    @field_validator("biome")
    @classmethod
    def _biome(cls, value: str) -> str:
        if value not in BIOMES:
            raise ValueError(f"unknown biome {value!r}")
        return value


class NavigationRule(BaseModel):
    """How things move through a biome, and what it costs."""

    model_config = ConfigDict(extra="forbid")

    biome: str
    modes: list[str] = Field(default_factory=list, max_length=4)
    cost: int = Field(default=1, ge=0, le=99)

    @field_validator("biome")
    @classmethod
    def _biome(cls, value: str) -> str:
        if value not in BIOMES:
            raise ValueError(f"unknown biome {value!r}")
        return value

    @field_validator("modes")
    @classmethod
    def _modes(cls, values: list[str]) -> list[str]:
        bad = [v for v in values if v not in NAVIGATION_MODES]
        if bad:
            raise ValueError(f"unknown navigation mode(s): {', '.join(bad)}")
        return values


class PersistentEvent(BaseModel):
    """Something that happened in the world and stays happened."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    description: str = Field(min_length=1, max_length=200)
    at: tuple[int, int]
    day: int = Field(default=0, ge=0)


class WorldSpec(BaseModel):
    """A whole seeded world."""

    model_config = ConfigDict(extra="forbid")

    seed: int = Field(ge=0)
    width: int = Field(default=32, ge=4, le=256)
    height: int = Field(default=18, ge=4, le=128)
    regions: list[Region] = Field(default_factory=list, max_length=MAX_REGIONS)
    navigation: list[NavigationRule] = Field(default_factory=list, max_length=len(BIOMES))
    spawnRules: list[str] = Field(default_factory=list, max_length=MAX_POINTS)
    factions: list[str] = Field(default_factory=list, max_length=MAX_REGIONS)
    persistentEvents: list[PersistentEvent] = Field(default_factory=list, max_length=MAX_POINTS)
    version: int = 1

    @model_validator(mode="after")
    def _inside(self) -> "WorldSpec":
        for r in self.regions:
            x, y = r.center
            if not (0 <= x < self.width and 0 <= y < self.height):
                raise ValueError(f"region {r.id!r} center {(x, y)} is outside the {self.width}x{self.height} world")
        for e in self.persistentEvents:
            x, y = e.at
            if not (0 <= x < self.width and 0 <= y < self.height):
                raise ValueError(f"event {e.id!r} at {(x, y)} is outside the world")
        ids = [r.id for r in self.regions]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate region ids: {', '.join(dupes)}")
        return self

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


def generate_world(seed: int, prompt: str = "", width: int = 32, height: int = 18) -> WorldSpec:
    """A seeded world: biome centers flood the map, regions carry factions and spawn rules."""
    rng = random.Random(f"world:{seed}:{prompt}")
    centers = []
    count = 3 + rng.randrange(4)
    for i in range(count):
        centers.append(
            {
                "id": f"region-{i + 1}",
                "center": (rng.randrange(width), rng.randrange(height)),
                "biome": BIOMES[1 + rng.randrange(len(BIOMES) - 1)],  # no water region
            }
        )
    # assign each center a nearest-biome territory (deterministic, no flood needed)
    factions = ["village", "guild", "wilds", "court"]
    regions = []
    for c in centers:
        x, y = c["center"]
        regions.append(
            {
                "id": c["id"],
                "name": f"{c['biome'].title()} Reach",
                "center": [x, y],
                "biome": c["biome"],
                "faction": rng.choice(factions),
                "spawnRule": f"{rng.choice(('wolves', 'travelers', 'spirits', 'merchants', 'bandits'))} appear near {c['biome']}",
            }
        )
    return WorldSpec.model_validate(
        {
            "seed": seed,
            "width": width,
            "height": height,
            "regions": regions,
            "navigation": [
                {"biome": "grass", "modes": ["walk"], "cost": 1},
                {"biome": "forest", "modes": ["walk", "climb"], "cost": 2},
                {"biome": "mountain", "modes": ["climb", "fly"], "cost": 4},
                {"biome": "water", "modes": ["swim"], "cost": 2},
                {"biome": "desert", "modes": ["walk"], "cost": 3},
                {"biome": "swamp", "modes": ["walk"], "cost": 3},
            ],
            "spawnRules": [r["spawnRule"] for r in regions],
            "factions": sorted({r["faction"] for r in regions}),
            "persistentEvents": [],
            "version": 1,
        }
    )


def render_world(spec: WorldSpec) -> str:
    """The world as ASCII: each tile is its nearest region's biome, regions marked by number."""
    grid = [["." for _ in range(spec.width)] for _ in range(spec.height)]
    for region in spec.regions:
        rx, ry = region.center
        for y in range(spec.height):
            for x in range(spec.width):
                if grid[y][x] != ".":
                    continue
                nearest = min(
                    spec.regions,
                    key=lambda r: (r.center[0] - x) ** 2 + (r.center[1] - y) ** 2,
                )
                if nearest.id == region.id:
                    grid[y][x] = TERRAIN_GLYPH[region.biome]
    for i, region in enumerate(spec.regions):
        x, y = region.center
        grid[y][x] = str(i + 1) if i < 9 else "#"
    for event in spec.persistentEvents:
        x, y = event.at
        grid[y][x] = "!"
    return "\n".join("".join(row) for row in grid)


def world_from_json(text: str) -> WorldSpec:
    import json

    try:
        raw = json.loads(text)
    except ValueError as e:
        raise ValueError(f"not JSON: {e}") from e
    return WorldSpec.model_validate(raw)


__all__ = [
    "BIOMES", "MAX_REGIONS", "NavigationRule", "PersistentEvent", "Point", "Region",
    "TERRAIN_GLYPH", "WorldSpec", "generate_world", "render_world", "world_from_json",
]
