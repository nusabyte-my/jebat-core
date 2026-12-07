"""Sound: a seeded sound-effect kit and a WAV writer, no samples needed.

The plan's audio line (section 3): "Audacity, LMMS, jsfxr, Piper, Kokoro".
The dependency-free half of that is synthesis, and it is deterministic:

  sfx(kind, seed)   one short effect -- jump, coin, hit, win, lose, click --
                    as a list of float samples at 22 kHz, generated from a
                    seeded oscillator shape, never a recorded file
  to_wav(samples)   a valid 16-bit mono PCM WAV as bytes
  sfx_kit(seed)     the whole set, as {name: wav bytes}, for a game's build

The sounds are simple on purpose -- a square/sine sweep with an envelope --
because a greybox needs feedback, not a soundtrack. When jsfxr/LMMS are
available they replace the generator, not the interface.
"""

from __future__ import annotations

import io
import math
import struct
import wave
from typing import Any

SAMPLE_RATE = 22_050

# Each effect is a shape: (start Hz, end Hz, seconds, waveform, brightness)
_SHAPES: dict[str, tuple[float, float, float, str]] = {
    "jump": (220.0, 660.0, 0.14, "square"),
    "coin": (880.0, 1320.0, 0.10, "sine"),
    "hit": (180.0, 60.0, 0.18, "square"),
    "win": (440.0, 880.0, 0.40, "sine"),
    "lose": (330.0, 110.0, 0.45, "saw"),
    "click": (1200.0, 900.0, 0.04, "sine"),
}
KINDS = tuple(_SHAPES)


def _wave(t: float, freq: float, kind: str) -> float:
    phase = (t * freq) % 1.0
    if kind == "square":
        return 1.0 if phase < 0.5 else -1.0
    if kind == "saw":
        return 2.0 * phase - 1.0
    return math.sin(2.0 * math.pi * phase)


def sfx(kind: str, seed: int = 0, volume: float = 0.35) -> list[float]:
    """One effect as float samples in -1..1, deterministic for a kind and seed.

    The sweep between the shape's two frequencies is eased, the envelope is a
    quick attack and a smooth decay, and the seed only jitters the pitch a
    little -- so a reroll sounds related, not random.
    """
    if kind not in _SHAPES:
        raise ValueError(f"unknown sound {kind!r} (have: {', '.join(KINDS)})")
    start, end, seconds, waveform = _SHAPES[kind]
    jitter = 1.0 + ((seed * 37) % 13 - 6) / 100.0  # -6%..+6%, never a new sound
    n = int(SAMPLE_RATE * seconds)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        progress = i / max(1, n - 1)
        freq = (start + (end - start) * progress) * jitter
        envelope = min(1.0, progress * 20.0) * (1.0 - progress) ** 2
        out.append(volume * envelope * _wave(t, freq, waveform))
    return out


def to_wav(samples: list[float], rate: int = SAMPLE_RATE) -> bytes:
    """16-bit mono PCM WAV bytes from float samples."""
    frames = b"".join(struct.pack("<h", max(-32768, min(32767, int(s * 32767)))) for s in samples)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return buf.getvalue()


def sfx_kit(seed: int = 0) -> dict[str, bytes]:
    """Every effect as WAV bytes -- a game's whole sound folder."""
    return {kind: to_wav(sfx(kind, seed=seed)) for kind in KINDS}


def read_wav(data: bytes) -> dict[str, Any]:
    """Parse WAV bytes back -- so a test checks the format, not just that bytes exist."""
    with wave.open(io.BytesIO(data), "rb") as w:
        frames = w.readframes(w.getnframes())
        return {
            "channels": w.getnchannels(),
            "width": w.getsampwidth(),
            "rate": w.getframerate(),
            "frames": w.getnframes(),
            "samples": list(struct.unpack(f"<{len(frames) // 2}h", frames)),
        }


__all__ = ["KINDS", "SAMPLE_RATE", "read_wav", "sfx", "sfx_kit", "to_wav"]
