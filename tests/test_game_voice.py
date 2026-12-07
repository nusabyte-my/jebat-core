"""Voice: speaks when a voice is installed, stays silent and safe when not."""

import pytest

from jebat.features.game_studio.voice import available, speak, voice_dir

pytestmark = pytest.mark.unit


def test_voice_dir_is_configurable(monkeypatch) -> None:
    monkeypatch.setenv("JEBAT_VOICE_DIR", "/tmp/somewhere")
    assert voice_dir().as_posix() == "/tmp/somewhere"


def test_no_voice_is_silence_not_a_failure(monkeypatch) -> None:
    monkeypatch.setenv("JEBAT_VOICE_DIR", "/nonexistent-voices")
    assert available() is False
    assert speak("hello") is None
    assert speak("") is None


def test_speaking_produces_wav_when_available() -> None:
    if not available():
        pytest.skip("no voice model installed")
    import io
    import wave

    data = speak("Welcome to the forge.")
    assert data and data[:4] == b"RIFF"
    with wave.open(io.BytesIO(data), "rb") as w:
        assert w.getnframes() > 0
