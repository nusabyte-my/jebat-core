"""The studio pipeline and the game tools: prompt -> project -> playtest."""

import pytest

from jebat.features.game_studio.studio import build_game, playtest_web

pytestmark = pytest.mark.unit


def test_build_game_web_end_to_end(tmp_path) -> None:
    result = build_game("a jump platformer with coins", tmp_path / "game")
    assert result.engine == "phaser"
    assert result.playtest.ran and result.playtest.won and result.playtest.replayable
    assert {"index.html", "logic.js", "game.js", "manifest.json"} <= set(result.files)
    data = result.to_dict()
    assert data["digest"] == result.spec.digest()


def test_build_game_godot_plays_when_the_engine_is_here(tmp_path) -> None:
    import shutil

    result = build_game("a tower defense", tmp_path / "godot", engine="godot")
    assert result.engine == "godot"
    assert (tmp_path / "godot" / "project.godot").exists()
    if shutil.which("godot"):
        # the engine is installed: the project is really played
        assert result.playtest.ran is True
        assert result.playtest.won is True
    else:
        assert result.playtest.ran is False
        assert "structurally checked" in result.playtest.error


def test_playtest_reports_a_broken_project(tmp_path) -> None:
    report = playtest_web(tmp_path)
    assert report.ran is False and "logic.js" in report.error


@pytest.mark.asyncio
async def test_the_game_tools_are_registered_and_work(tmp_path) -> None:
    from jebat.core.agent_loop import AgentLoop
    from jebat.tools import TOOL_REGISTRY

    AgentLoop()._ensure_tools_imported()
    for name in ("game_build", "game_spec", "game_character", "game_npc", "game_balance", "game_playtest"):
        assert name in TOOL_REGISTRY, name

    spec = await TOOL_REGISTRY["game_spec"].handler(prompt="a hex strategy game")
    assert spec["status"] == "ok" and spec["spec"]["genre"] == "strategy"

    built = await TOOL_REGISTRY["game_build"].handler(prompt="a platformer", out_dir=str(tmp_path / "g"))
    assert built["status"] == "ok" and built["playtest"]["won"] is True

    char = await TOOL_REGISTRY["game_character"].handler(prompt="a merchant", seed=1)
    assert char["status"] == "ok" and char["character"]["archetype"] == "merchant"

    npc = await TOOL_REGISTRY["game_npc"].handler(prompt="a merchant", seed=1, ticks=2)
    assert npc["status"] == "ok" and len(npc["events"]) == 2

    bal = await TOOL_REGISTRY["game_balance"].handler(seed=1, sessions=50)
    assert bal["status"] == "ok" and bal["report"]["seed"] == 1

    played = await TOOL_REGISTRY["game_playtest"].handler(out_dir=str(tmp_path / "g"))
    assert played["status"] == "ok" and played["won"] is True


def test_playtest_sweep_varies_with_the_seed_and_all_win(tmp_path) -> None:
    from jebat.features.game_studio.studio import playtest_sweep

    rows = playtest_sweep("a jump platformer with coins", [1, 2, 3], workdir=tmp_path)
    assert [r["seed"] for r in rows] == [1, 2, 3]
    assert all(r["ran"] and r["won"] and r["replayable"] for r in rows), rows
    # the seed actually moves the level: the runs are not the same run renamed
    assert len({r["ticks"] for r in rows}) > 1
    assert len({r["digest"] for r in rows}) == 3
