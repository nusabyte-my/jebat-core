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
