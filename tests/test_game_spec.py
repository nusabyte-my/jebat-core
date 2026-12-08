"""GameSpec: the strict schema, its bounds, and the deterministic compiler."""

import pytest
from pydantic import ValidationError

from jebat.features.game_studio.spec import (
    GameSpec, compile_spec, infer_genre, spec_from_json,
)

pytestmark = pytest.mark.unit


def test_compile_is_deterministic_and_valid() -> None:
    a = compile_spec("a jump platformer with coins")
    b = compile_spec("a jump platformer with coins")
    assert a.digest() == b.digest()
    assert a.genre == "platformer" and a.engine == "phaser"
    assert a.scenes and a.objectives and a.acceptanceTests
    assert a.scene(a.scenes[0].id) is a.scenes[0]
    assert GameSpec.model_validate_json(a.to_json()).digest() == a.digest()


def test_genre_inference_scores() -> None:
    assert infer_genre("a hex strategy game about defending a kampung") == "strategy"
    assert infer_genre("tower defense with waves") == "tower-defense"
    assert infer_genre("") == "platformer"


def test_locks_win_over_the_template() -> None:
    spec = compile_spec("make a game", engine="godot", locks={"genre": "rpg", "title": "Afterhours KL"})
    assert spec.engine == "godot" and spec.genre == "rpg" and spec.title == "Afterhours KL"


def test_llm_fills_only_free_text() -> None:
    def llm(prompt: str) -> dict:
        return {"title": "From the Model", "coreLoop": "walk and talk",
                "engine": "unity", "id": "hacked", "entities": [{"id": "x"}]}

    spec = compile_spec("an rpg", llm=llm)
    assert spec.title == "From the Model" and spec.coreLoop == "walk and talk"
    assert spec.engine == "phaser"  # the model cannot change the engine
    assert "+" not in spec.id and not spec.id.startswith("hacked")


def test_strict_and_bounded() -> None:
    good = compile_spec("a platformer").model_dump()
    with pytest.raises(ValidationError):
        GameSpec.model_validate({**good, "invented": True})  # unknown field
    with pytest.raises(ValidationError):
        GameSpec.model_validate({**good, "engine": "unity"})  # unknown engine
    with pytest.raises(ValidationError):
        GameSpec.model_validate({**good, "scenes": []})  # at least one scene
    bad_scene = {"id": "s", "name": "S", "entities": [
        {"id": "a", "kind": "player"}, {"id": "a", "kind": "enemy"}]}
    with pytest.raises(ValidationError, match="duplicate entity ids"):
        GameSpec.model_validate({**good, "scenes": [bad_scene]})


def test_spec_from_json_and_bad_input() -> None:
    spec = compile_spec("a tower defense")
    assert spec_from_json(spec.to_json()).digest() == spec.digest()
    with pytest.raises(ValueError, match="not JSON"):
        spec_from_json("{nope")
    with pytest.raises(ValueError):
        compile_spec("   ")


def test_every_genre_has_its_own_template() -> None:
    from jebat.features.game_studio.spec import GENRES

    for genre in GENRES:
        spec = compile_spec(f"make a {genre} game")
        assert spec.genre == genre, genre
        assert spec.scenes and spec.objectives


def test_new_genre_words_route() -> None:
    assert infer_genre("a match-3 puzzle") == "puzzle"
    assert infer_genre("a bullet hell shooter") == "shooter"
    assert infer_genre("an incremental clicker") == "idle"
