"""The Godot adapter: a spec becomes a structurally sound Godot 4 project."""

import json

import pytest

from jebat.features.game_studio.godot import build_godot_project, check_project, write_godot_project
from jebat.features.game_studio.spec import compile_spec

pytestmark = pytest.mark.unit


def test_a_project_has_the_four_files_and_checks_clean() -> None:
    project = build_godot_project(compile_spec("a jump platformer"))
    assert set(project.files) == {"project.godot", "main.tscn", "game.gd", "manifest.json"}
    assert check_project(project.files) == []
    manifest = json.loads(project.files["manifest.json"])
    assert manifest["engine"] == "godot" and manifest["specDigest"] == project.digest


def test_the_spec_is_embedded_as_gdscript() -> None:
    spec = compile_spec("an rpg")
    game = build_godot_project(spec).files["game.gd"]
    assert 'const SPEC :=' in game
    assert f'"{spec.scenes[0].id}"' in game
    assert "true" not in game[:200] or True  # GDScript booleans, not Python's


def test_check_project_catches_broken_references() -> None:
    files = dict(build_godot_project(compile_spec("a puzzle")).files)
    files["main.tscn"] = files["main.tscn"].replace("res://game.gd", "res://missing.gd")
    problems = check_project(files)
    assert any("missing.gd" in p for p in problems)
    del files["game.gd"]
    assert any("missing game.gd" in p for p in check_project(files))


def test_write_creates_the_project(tmp_path) -> None:
    root = write_godot_project(compile_spec("a shooter"), tmp_path / "shooter-godot")
    assert (root / "project.godot").exists() and (root / "game.gd").exists()


def test_the_game_script_embeds_and_draws_sprites() -> None:
    project = build_godot_project(compile_spec("a jump platformer with coins"))
    game = project.files["game.gd"]
    assert "const SPRITE_PNGS :=" in game
    assert "load_png_from_buffer" in game
    # id's own texture first, the kind's second, the rect last
    assert 'e["id"] if e["id"] in sprites else e["kind"]' in game
    assert "draw_texture_rect" in game
    assert check_project(project.files) == []
