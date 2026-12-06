"""WorldSpec: the seeded world, its bounds, and the ASCII renderer."""

import pytest
from pydantic import ValidationError

from jebat.features.game_studio.world import WorldSpec, generate_world, render_world, world_from_json

pytestmark = pytest.mark.unit


def test_generation_is_deterministic() -> None:
    a, b = generate_world(7, "a swamp kingdom"), generate_world(7, "a swamp kingdom")
    assert a.digest() == b.digest()
    assert generate_world(8, "a swamp kingdom").digest() != a.digest()
    assert a.regions and a.factions


def test_render_has_one_tile_per_cell_and_marks_regions() -> None:
    w = generate_world(3, width=20, height=10)
    lines = render_world(w).splitlines()
    assert len(lines) == 10 and all(len(line) == 20 for line in lines)
    for i, region in enumerate(w.regions):
        x, y = region.center
        assert lines[y][x] == str(i + 1)


def test_events_are_marked() -> None:
    w = generate_world(2)
    from jebat.features.game_studio.world import PersistentEvent

    w.persistentEvents.append(PersistentEvent(id="raid", description="a raid", at=(1, 1), day=4))
    assert render_world(w).splitlines()[1][1] == "!"


def test_bounds_and_validation() -> None:
    good = generate_world(1).model_dump()
    with pytest.raises(ValidationError):
        WorldSpec.model_validate({**good, "invented": True})
    with pytest.raises(ValidationError):
        WorldSpec.model_validate({**good, "regions": [{**good["regions"][0], "biome": "lava"}]})
    with pytest.raises(ValidationError, match="outside"):
        WorldSpec.model_validate({**good, "regions": [{**good["regions"][0], "center": [999, 999]}]})
    reg = good["regions"][0]
    with pytest.raises(ValidationError, match="duplicate"):
        WorldSpec.model_validate({**good, "regions": [reg, reg]})


def test_json_round_trip() -> None:
    w = generate_world(5, "kampung")
    assert world_from_json(w.model_dump_json()).digest() == w.digest()
    with pytest.raises(ValueError, match="not JSON"):
        world_from_json("{")
