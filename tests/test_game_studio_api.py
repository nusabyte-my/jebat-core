"""The game studio API: compile, build, forge and balance over HTTP."""

import pytest
from fastapi.testclient import TestClient

from jebat.services.api.jebat_api import app

pytestmark = pytest.mark.unit
client = TestClient(app)


def test_compile_returns_a_spec_and_its_audit() -> None:
    r = client.post("/api/v1/game/compile", json={"prompt": "a hex strategy game", "genre": "strategy"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["spec"]["genre"] == "strategy"
    assert body["audit"]["hardGate"] is True
    assert body["digest"]


def test_compile_rejects_an_empty_prompt() -> None:
    r = client.post("/api/v1/game/compile", json={"prompt": "   "})
    assert r.status_code == 400


def test_build_writes_and_plays(tmp_path) -> None:
    r = client.post(
        "/api/v1/game/build",
        json={"prompt": "a platformer", "out_dir": str(tmp_path / "game")},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["playtest"]["won"] is True
    assert (tmp_path / "game" / "logic.js").exists()


def test_forge_character_and_npc_are_deterministic() -> None:
    a = client.post("/api/v1/game/character", json={"prompt": "a merchant", "seed": 3}).json()
    b = client.post("/api/v1/game/character", json={"prompt": "a merchant", "seed": 3}).json()
    assert a["digest"] == b["digest"]
    assert a["character"]["archetype"] == "merchant"
    npc = client.post("/api/v1/game/npc", json={"prompt": "a guard", "seed": 3, "ticks": 2}).json()
    assert len(npc["events"]) == 2
    assert npc["npc"]["behaviourTree"]


def test_balance_is_seeded() -> None:
    a = client.post("/api/v1/game/balance", json={"seed": 7, "sessions": 40}).json()
    b = client.post("/api/v1/game/balance", json={"seed": 7, "sessions": 40}).json()
    assert a == b
    assert a["report"]["seed"] == 7


def test_world_endpoint_is_seeded_and_renders() -> None:
    a = client.post("/api/v1/game/world", json={"seed": 7, "prompt": "a swamp kingdom"}).json()
    b = client.post("/api/v1/game/world", json={"seed": 7, "prompt": "a swamp kingdom"}).json()
    assert a == b
    assert a["world"]["seed"] == 7
    lines = a["map"].splitlines()
    assert len(lines) == a["world"]["height"]
    assert all(len(line) == a["world"]["width"] for line in lines)


def test_arena_sweeps_seeds() -> None:
    r = client.post("/api/v1/game/arena", json={"prompt": "a jump platformer with coins", "seeds": [1, 2]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["played"] == 2 and body["won"] == 2
    assert {row["seed"] for row in body["rows"]} == {1, 2}
    assert len({row["digest"] for row in body["rows"]}) == 2


def test_arena_refuses_no_seeds() -> None:
    r = client.post("/api/v1/game/arena", json={"prompt": "a platformer", "seeds": []})
    assert r.status_code == 400


def test_duel_endpoint_is_seeded() -> None:
    body = {"player": {"hp": 60, "attack": 40}, "enemy": {"hp": 60, "attack": 40}, "seed": 1}
    a = client.post("/api/v1/game/duel", json=body).json()
    b = client.post("/api/v1/game/duel", json=body).json()
    assert a == b
    assert a["duel"]["winner"] in ("player", "enemy", "draw")
    assert all(v >= 0 for v in a["duel"]["hp"].values())
    assert a["dps"]["player"] > 0 and a["dps"]["enemy"] > 0


def test_npc_transcript_endpoint() -> None:
    r = client.post(
        "/api/v1/game/npc/transcript",
        json={"prompt": "a guard", "seed": 1, "turns": 4},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["turns"]) == 4
    assert [t["day"] for t in body["turns"]] == [0, 1, 2, 3]
    assert all("memories" in t and "decision" in t for t in body["turns"])


def test_npc_transcript_is_bounded() -> None:
    r = client.post("/api/v1/game/npc/transcript", json={"prompt": "a guard", "turns": 99})
    assert r.status_code == 422  # pydantic refuses out-of-range turns


def test_ideas_endpoint() -> None:
    a = client.post("/api/v1/game/ideas", json={"prompt": "a cozy farming game", "n": 3, "seed": 1}).json()
    b = client.post("/api/v1/game/ideas", json={"prompt": "a cozy farming game", "n": 3, "seed": 1}).json()
    assert a == b
    assert len(a["ideas"]) == 3
    assert len({(i["mechanic"], i["modifier"]) for i in a["ideas"]}) == 3
    assert client.post("/api/v1/game/ideas", json={"prompt": "   "}).status_code == 400


def test_release_endpoint(tmp_path) -> None:
    built = client.post(
        "/api/v1/game/build", json={"prompt": "a platformer", "out_dir": str(tmp_path / "game")}
    ).json()
    r = client.post(
        "/api/v1/game/release",
        json={
            "prompt": "a platformer",
            "project_dir": str(tmp_path / "game"),
            "out_dir": str(tmp_path / "releases"),
            "version": "1.0.0",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == "1.0.0"
    assert len(body["archiveSha256"]) == 64
    assert body["manifest"]["specDigest"] == built["digest"]
    assert "1.0.0" in body["notes"]


def test_release_refuses_a_missing_project(tmp_path) -> None:
    r = client.post(
        "/api/v1/game/release",
        json={"prompt": "a platformer", "project_dir": str(tmp_path / "nope"), "out_dir": str(tmp_path / "rel")},
    )
    assert r.status_code == 400


def test_art_endpoint() -> None:
    r = client.post("/api/v1/game/art", json={"prompt": "a jump platformer with coins"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["bible"]["palette"] and body["bible"]["contrast"]
    assert body["spriteSheet"].startswith("<svg")
    assert client.post("/api/v1/game/art", json={"prompt": "   "}).status_code == 400


def test_voice_endpoint_speaks_or_says_why_not() -> None:
    from jebat.features.game_studio.voice import available

    r = client.post("/api/v1/game/voice", json={"text": "Welcome, traveler."})
    if available():
        assert r.status_code == 200, r.text
        import base64

        assert base64.b64decode(r.json()["wav"])[:4] == b"RIFF"
    else:
        assert r.status_code == 503
        assert "no voice installed" in r.json()["detail"]


def test_sprites_endpoint_returns_real_pngs() -> None:
    import base64

    r = client.post("/api/v1/game/sprites", json={"prompt": "a jump platformer"})
    assert r.status_code == 200, r.text
    sprites = r.json()["sprites"]
    assert sprites
    for b64 in sprites.values():
        assert base64.b64decode(b64)[:8] == b"\x89PNG\r\n\x1a\n"


def test_image_status_endpoint_is_honest() -> None:
    r = client.get("/api/v1/game/image-status")
    assert r.status_code == 200
    body = r.json()
    assert "available" in body and "host" in body
    if not body["available"]:
        assert body["error"]


def test_sprites_can_render_by_diffusion_when_a_server_runs() -> None:
    from jebat.features.game_studio.image_gen import comfyui_status

    r = client.post("/api/v1/game/sprites", json={"prompt": "a platformer", "render": "diffusion"})
    if comfyui_status()["available"]:
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["render"] == "diffusion" and body["images"]["concept"]
        import base64

        assert base64.b64decode(body["images"]["concept"])[:8] == b"\x89PNG\r\n\x1a\n"
    else:
        assert r.status_code == 503
