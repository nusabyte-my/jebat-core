"""Voice: NPC lines as speech, when a voice is installed.

The plan's audio line names Piper and Kokoro as local voice engines, with
"optional authorized voice APIs" after them. This module is the local half:

  available()        whether piper and a voice model are installed
  voice_dir()        where models live (~/.jebat/voices, or JEBAT_VOICE_DIR)
  speak(text)        WAV bytes for one line, or None when no voice is here

Nothing is bundled and nothing is downloaded: a model in the voice
directory is the person's own file, and without one the function returns
None -- an NPC stays silent rather than failing. The heavy imports happen
only inside speak(), so the game studio works with no voice installed.
"""

from __future__ import annotations

import io
import os
import wave
from pathlib import Path
from typing import Optional

MAX_TEXT = 300


def voice_dir() -> Path:
    """Where voice models live (JEBAT_VOICE_DIR overrides the default)."""
    return Path(os.environ.get("JEBAT_VOICE_DIR", Path.home() / ".jebat" / "voices"))


def _model() -> Optional[tuple[Path, Path]]:
    folder = voice_dir()
    if not folder.is_dir():
        return None
    for onnx in sorted(folder.glob("*.onnx")):
        config = onnx.with_suffix(onnx.suffix + ".json")
        if config.exists():
            return onnx, config
    return None


def available() -> bool:
    """Whether piper and a voice model are both installed."""
    if _model() is None:
        return False
    try:
        import piper  # noqa: F401

        return True
    except ImportError:
        return False


def speak(text: str) -> Optional[bytes]:
    """WAV bytes for [text], or None when no voice is installed.

    Never raises for a missing voice or an empty line: silence is the
    fallback, as with the game's sound kit.
    """
    line = (text or "").strip()[:MAX_TEXT]
    if not line:
        return None
    model = _model()
    if model is None:
        return None
    try:
        from piper import PiperVoice
    except ImportError:
        return None
    onnx, config = model
    voice = PiperVoice.load(str(onnx), config_path=str(config))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        voice.synthesize_wav(line, w)
    return buf.getvalue()


__all__ = ["MAX_TEXT", "available", "speak", "voice_dir"]
