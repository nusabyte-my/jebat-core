"""The plan's pilot games: each must build, play and pass the design gate."""

import pytest

from jebat.features.game_studio.design import audit_spec
from jebat.features.game_studio.studio import build_game

pytestmark = pytest.mark.unit

PILOTS = {
    "kampung-invasion": "a hex strategy game defending a kampung, turn-based units, fog of war",
    "afterhours-kl": "a district RPG in Kuala Lumpur with NPC schedules, reputation and quests",
    "small-platformer": "a 2D platformer with a good jump feel, coins and one hazard",
}


@pytest.mark.parametrize("name,prompt", PILOTS.items())
def test_pilot_builds_plays_and_passes_the_gate(tmp_path, name, prompt) -> None:
    result = build_game(prompt, tmp_path / name)
    assert result.playtest.ran and result.playtest.won and result.playtest.replayable, name
    assert audit_spec(result.spec).hard_gate_passed, name
    assert (tmp_path / name / "index.html").exists()
