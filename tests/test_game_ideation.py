"""The Ideation Lab: distinct, deterministic directions that compile to specs."""

import pytest

from jebat.features.game_studio.ideation import Idea, ideas, pick
from jebat.features.game_studio.spec import GameSpec

pytestmark = pytest.mark.unit


def test_ideas_are_deterministic_and_distinct() -> None:
    a = [i.to_dict() for i in ideas("a cozy farming game", n=4, seed=2)]
    b = [i.to_dict() for i in ideas("a cozy farming game", n=4, seed=2)]
    assert a == b
    assert len({(i["mechanic"], i["modifier"]) for i in a}) == 4  # no repeated pairing
    assert ideas("a cozy farming game", n=4, seed=3)[0].to_dict() != a[0]


def test_the_prompt_genre_leads() -> None:
    first = ideas("a hex strategy game", n=1)[0]
    assert first.genre == "strategy"


def test_bounds_and_empty() -> None:
    assert len(ideas("a game", n=99)) == 10  # capped
    assert len(ideas("a game", n=0)) == 1  # floored
    with pytest.raises(ValueError):
        ideas("  ")


def test_pick_compiles_to_a_spec() -> None:
    idea: Idea = ideas("a tower defense", n=1)[0]
    spec = pick(idea)
    assert isinstance(spec, GameSpec)
    assert spec.genre == idea.genre
    assert spec.title[:20] == idea.title[:20]
