"""Sound: a seeded effect kit that is valid WAV and deterministic."""

import pytest

from jebat.features.game_studio.sound import KINDS, read_wav, sfx, sfx_kit, to_wav

pytestmark = pytest.mark.unit


def test_every_effect_is_a_valid_mono_wav() -> None:
    kit = sfx_kit(seed=1)
    assert set(kit) == set(KINDS)
    for name, data in kit.items():
        parsed = read_wav(data)
        assert parsed["channels"] == 1 and parsed["width"] == 2, name
        assert parsed["rate"] == 22_050
        assert parsed["frames"] > 0
        assert max(abs(s) for s in parsed["samples"]) <= 32767


def test_sfx_is_deterministic_and_seeded() -> None:
    assert sfx("jump") == sfx("jump")
    assert sfx("jump", seed=1) != sfx("jump", seed=0)
    # a reroll stays the same kind of sound: same length, similar peak
    a, b = sfx("jump", seed=0), sfx("jump", seed=3)
    assert len(a) == len(b)
    assert 0.7 < max(map(abs, b)) / max(map(abs, a)) < 1.3


def test_samples_stay_in_range() -> None:
    for kind in KINDS:
        samples = sfx(kind)
        assert all(-1.0 <= s <= 1.0 for s in samples), kind


def test_unknown_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown sound"):
        sfx("explosion")


def test_to_wav_round_trips() -> None:
    data = to_wav(sfx("click"))
    assert read_wav(data)["frames"] == len(sfx("click"))
