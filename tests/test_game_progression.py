"""Progression: the curve, the unlock graph, and the seeded balance simulator."""

import pytest
from pydantic import ValidationError

from jebat.features.game_studio.progression import (
    MAX_LEVEL, ProgressionSpec, Reward, cumulative_xp, generate_progression, level_for_xp,
    progression_from_json, simulate, xp_to_next,
)

pytestmark = pytest.mark.unit


def test_the_curve_is_the_plans_formula() -> None:
    assert xp_to_next(1) == round(100 * 1 ** 1.35) == 100
    assert xp_to_next(2) == round(100 * 2 ** 1.35)
    assert xp_to_next(10) == round(100 * 10 ** 1.35)
    assert cumulative_xp(3) == xp_to_next(1) + xp_to_next(2)
    assert level_for_xp(0) == 1
    assert level_for_xp(cumulative_xp(5)) == 5
    assert level_for_xp(10**9) == MAX_LEVEL  # capped


def test_unlock_graph_is_validated() -> None:
    good = generate_progression(seed=1)
    assert good.unlocked_at(1) == []
    with pytest.raises(ValidationError, match="unknown"):
        ProgressionSpec.model_validate({**good.model_dump(), "unlocks": [{"id": "a", "level": 2, "kind": "skill", "requires": ["nope"]}]})
    cycle = [
        {"id": "a", "level": 2, "kind": "skill", "requires": ["b"]},
        {"id": "b", "level": 3, "kind": "skill", "requires": ["a"]},
    ]
    with pytest.raises(ValidationError, match="cycle"):
        ProgressionSpec.model_validate({**good.model_dump(), "unlocks": cycle})


def test_simulation_is_deterministic_and_reaches_the_cap() -> None:
    spec = generate_progression(seed=2)
    a, b = simulate(spec, seed=5), simulate(spec, seed=5)
    assert a == b
    assert a["finalLevel"] == level_for_xp(a["xp"])
    assert a["levelsGained"] > 0
    assert a["meanMinutesPerLevel"] and a["meanMinutesPerLevel"] > 0
    assert simulate(spec, seed=6) != a
    # with enough play the cap is reached, and it is the spec's cap
    capped = simulate(spec, seed=5, sessions=2000)
    assert capped["reachedCap"] is True and capped["finalLevel"] == spec.maxLevel


def test_the_simulator_flags_a_deadlock() -> None:
    spec = generate_progression(seed=3)
    spec.rewards = [Reward(id="tiny", kind="combat", xp=1, gold=0, weight=1)]
    spec.economy = []
    out = simulate(spec, seed=1, sessions=5)
    assert out["deadlock"] is True


def test_json_round_trip() -> None:
    spec = generate_progression("kampung invasion", seed=4)
    assert progression_from_json(spec.model_dump_json()).digest() == spec.digest()
    with pytest.raises(ValueError, match="not JSON"):
        progression_from_json("{")


def test_dps_has_diminishing_returns_and_a_floor() -> None:
    from jebat.features.game_studio.progression import dps

    assert dps(40, 0) > dps(40, 40) > dps(40, 80) > 0
    assert dps(1, 999) >= 1.0  # never negative, never zero


def test_duel_is_deterministic_and_fair() -> None:
    from jebat.features.game_studio.progression import duel

    a = duel({"hp": 60, "attack": 40}, {"hp": 60, "attack": 40}, seed=1)
    assert a == duel({"hp": 60, "attack": 40}, {"hp": 60, "attack": 40}, seed=1)
    assert all(v >= 0 for v in a["hp"].values())  # no posthumous strikes
    assert a["winner"] in ("player", "enemy", "draw")
    # a much stronger player always wins, whatever the seed
    for seed in range(10):
        assert duel({"hp": 300, "attack": 60}, {"hp": 20, "attack": 5}, seed=seed)["winner"] == "player"
    # an endless duel is a named timeout, not a silent draw
    assert duel({"hp": 10**6, "attack": 1}, {"hp": 10**6, "attack": 1}, seed=1, max_rounds=5)["timedOut"]
