"""The Art Studio: a style bible with computed contrast, and a valid sprite sheet."""

import xml.etree.ElementTree as ET

import pytest

from jebat.features.game_studio.art import sprite_sheet, style_bible
from jebat.features.game_studio.spec import GENRES, compile_spec

pytestmark = pytest.mark.unit


def test_the_bible_measures_every_pair() -> None:
    spec = compile_spec("a platformer")
    bible = style_bible(spec)
    n = len(bible.palette)
    assert len(bible.contrast) == n * (n - 1) // 2
    assert all(0 < c["ratio"] <= 21 for c in bible.contrast)
    assert bible.direction  # the spec's own direction is passed through


def test_a_low_contrast_pair_is_named_in_the_donts() -> None:
    spec = compile_spec("a platformer")
    spec.artBible["palette"] = "#777777 on #787878"
    bible = style_bible(spec)
    assert any("contrast" in d for d in bible.donts)


def test_the_sprite_sheet_is_valid_svg_for_every_genre() -> None:
    for genre in GENRES:
        svg = sprite_sheet(compile_spec(f"a {genre} game"))
        root = ET.fromstring(svg)  # real XML, not a string that looks like it
        assert root.tag.endswith("svg")
        assert root.get("role") == "img"
        assert svg.count("<g transform") >= 1


def test_kinds_appear_once_in_order() -> None:
    svg = sprite_sheet(compile_spec("a platformer"))
    # the template's scene names these kinds, in this order
    labels = [t for t in ("spawn", "goal", "item") if f">{t}</text>" in svg]
    assert labels == ["spawn", "goal", "item"]
    assert svg.count(">item</text>") == 1


def test_every_entity_gets_its_own_sprite() -> None:
    from jebat.features.game_studio.image_gen import entity_sprites

    spec = compile_spec("a jump platformer with coins")
    art = entity_sprites(spec)
    names = [e.name for e in art.entities]
    assert len(names) == len(set(names))  # two coins never share one file
    assert all(e.png[:8] == b"\x89PNG\r\n\x1a\n" for e in art.entities)
    assert art.files() == entity_sprites(spec).files()  # deterministic bytes


def test_an_entity_with_no_art_falls_back_to_its_kind() -> None:
    from jebat.features.game_studio.image_gen import entity_sprites

    spec = compile_spec("a jump platformer with coins")
    spec.scenes[0].entities[0].sprite = ""  # no authored art
    art = entity_sprites(spec)
    first = art.entities[0]
    assert first.name.startswith("sprites/") and first.kind in first.name
    assert first.png == art.by_kind[first.kind]  # the kind's glyph, same palette colour


def test_a_named_sprite_wins_over_the_fallback() -> None:
    from jebat.features.game_studio.image_gen import entity_sprites

    spec = compile_spec("a jump platformer")
    spec.scenes[0].entities[0].sprite = "hero.png"
    assert entity_sprites(spec).entities[0].name == "sprites/hero.png"
