"""The Phaser adapter: a spec becomes a project whose logic runs and replays."""

import json
import shutil
import subprocess

import pytest

from jebat.features.game_studio.phaser import build_phaser_project, write_phaser_project
from jebat.features.game_studio.spec import compile_spec

pytestmark = pytest.mark.unit

NODE = shutil.which("node")


def test_a_project_has_the_four_files() -> None:
    project = build_phaser_project(compile_spec("a jump platformer"))
    assert set(project.files) == {"index.html", "logic.js", "game.js", "manifest.json"}
    manifest = json.loads(project.files["manifest.json"])
    assert manifest["engine"] == "phaser"
    assert manifest["specDigest"] == project.digest
    assert "<canvas" not in project.files["index.html"]  # Phaser makes it
    assert "phaser.min.js" in project.files["index.html"]


def test_a_dict_is_validated_like_a_spec() -> None:
    spec = compile_spec("a tower defense")
    assert build_phaser_project(spec.model_dump()).digest == spec.digest()
    with pytest.raises(Exception):
        build_phaser_project({**spec.model_dump(), "engine": "unity"})


def test_write_creates_the_project_dir(tmp_path) -> None:
    root = write_phaser_project(compile_spec("an rpg"), tmp_path / "afterhours")
    assert (root / "logic.js").exists() and (root / "index.html").exists()


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_logic_boots_wins_and_replays(tmp_path) -> None:
    spec = compile_spec("a jump platformer with coins")
    write_phaser_project(spec, tmp_path)

    script = """
const L = require('./logic.js');
const s = L.spawn(L.SPEC.scenes[0].id);
let t = 0; while (t < 4000 && !s.won) { L.step(s, {right: true, jump: t % 20 === 0}); t++; }
function replay() { const r = L.spawn(L.SPEC.scenes[0].id);
  for (let i = 0; i < 200; i++) L.step(r, {right: i % 3 !== 0, jump: i % 20 === 0});
  return JSON.stringify(r); }
console.log(JSON.stringify({won: s.won, ticks: t, score: s.score, replay: replay() === replay()}));
"""
    out = subprocess.run(
        [NODE, "-e", script], cwd=tmp_path, capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    assert result["won"] is True
    assert result["replay"] is True
    assert result["score"] >= 0


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize(
    "genre", ["platformer", "rpg", "strategy", "tower-defense", "simulation", "puzzle", "shooter", "idle"]
)
def test_every_genre_is_winnable_headless(tmp_path, genre) -> None:
    write_phaser_project(compile_spec(f"a {genre} game"), tmp_path)
    script = """
const L = require('./logic.js');
const s = L.spawn(L.SPEC.scenes[0].id);
let t = 0; while (t < 6000 && !s.won) { L.step(s, {right: true, jump: true, fire: true}); t++; }
console.log(JSON.stringify({won: s.won, score: s.score}));
"""
    out = subprocess.run([NODE, "-e", script], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["won"] is True, genre


def test_the_generated_game_carries_its_sound_kit() -> None:
    import base64

    from jebat.features.game_studio.sound import read_wav

    project = build_phaser_project(compile_spec("a platformer"))
    logic = project.files["logic.js"]
    assert 'const SFX = {"jump"' in logic
    # the embedded kit is real WAV, not a placeholder string
    import json as _json

    start = logic.index("const SFX = ") + len("const SFX = ")
    end = logic.index(";", start)
    kit = _json.loads(logic[start:end])
    parsed = read_wav(base64.b64decode(kit["coin"]))
    assert parsed["width"] == 2 and parsed["frames"] > 0


def test_the_logic_embeds_per_entity_sprites() -> None:
    project = build_phaser_project(compile_spec("a jump platformer with coins"))
    logic = project.files["logic.js"]
    assert "const SPRITES = {" in logic
    assert "const SPRITES_BY_KIND = {" in logic
    assert "data:image/png;base64," in logic
    # the scene preloads them and prefers the id's own art
    game = project.files["game.js"]
    assert "addBase64" in game and "SPRITES[e.id] || LOGIC.SPRITES_BY_KIND[e.kind]" in game
