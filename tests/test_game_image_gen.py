"""Image generation: real PNG sprites, deterministic, and an honest ComfyUI check."""

import struct
import zlib

import pytest

from jebat.features.game_studio.image_gen import comfyui_status, sprite_png, sprite_set
from jebat.features.game_studio.spec import compile_spec

pytestmark = pytest.mark.unit


def _decode_png(data: bytes) -> tuple[int, int, bytes]:
    """Parse our own PNG: header, IHDR size, and the decompressed pixels."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, width, height, idat = 8, 0, 0, b""
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        tag = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            width, height = struct.unpack(">II", chunk[:8])
        elif tag == b"IDAT":
            idat += chunk
        pos += 12 + length
    return width, height, zlib.decompress(idat)


def test_a_sprite_is_a_real_png() -> None:
    data = sprite_png("player", "#c97a40", scale=4)
    width, height, pixels = _decode_png(data)
    assert (width, height) == (64, 64)  # 16 glyph cells at 4x
    assert len(pixels) == height * (1 + width * 4)  # one filter byte + RGBA per row
    # the body is the requested colour, somewhere
    r, g, b = 0xC9, 0x7A, 0x40
    assert bytes((r, g, b, 255)) in pixels
    # and it is transparent at the corners
    assert pixels[1:5] == b"\x00\x00\x00\x00"


def test_a_sprite_set_is_deterministic_and_covers_every_kind() -> None:
    spec = compile_spec("a jump platformer")
    a, b = sprite_set(spec), sprite_set(spec)
    assert a == b
    kinds = {e.kind for s in spec.scenes for e in s.entities}
    assert set(a) == kinds
    assert all(v[:8] == b"\x89PNG\r\n\x1a\n" for v in a.values())


def test_scale_and_unknown_kind() -> None:
    small = sprite_png("npc", "#ffffff", scale=2)
    big = sprite_png("npc", "#ffffff", scale=4)
    assert _decode_png(big)[0] == 2 * _decode_png(small)[0]
    assert _decode_png(sprite_png("not-a-kind", "#ffffff"))[0] == 64  # fallback tile


def test_comfyui_is_checked_not_promised() -> None:
    status = comfyui_status("http://127.0.0.1:9")  # nothing listens there
    assert status["available"] is False
    assert "ComfyUI" in status["error"] or "HTTP" in status["error"] or "Connect" in status["error"]


def test_diffusion_sprites_come_from_a_real_server_when_one_runs() -> None:
    """The ComfyUI path, when a server is actually reachable on this machine."""
    from jebat.features.game_studio.image_gen import comfyui_generate, comfyui_status

    status = comfyui_status()
    if not status["available"]:
        pytest.skip("no ComfyUI server running")
    out = comfyui_generate("a bronze game icon, flat pixel art", steps=2, size=128, seed=1, timeout=300)
    assert out["png"][:8] == b"\x89PNG\r\n\x1a\n"
    assert out["checkpoint"]
