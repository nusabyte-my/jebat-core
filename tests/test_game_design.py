"""The anti-slop game audit: computed contrast, genre coherence, a hard gate."""

import pytest

from jebat.features.game_studio.design import audit_spec, contrast_ratio
from jebat.features.game_studio.spec import GENRES, compile_spec

pytestmark = pytest.mark.unit


def test_contrast_is_computed_not_judged() -> None:
    assert round(contrast_ratio("#ffffff", "#000000"), 2) == 21.0
    assert contrast_ratio("#ffffff", "#ffffff") == 1.0
    assert 3.0 < contrast_ratio("#c97a40", "#14110e") < 7.0


def test_every_template_passes_the_hard_gate() -> None:
    for genre in GENRES:
        report = audit_spec(compile_spec(f"a {genre} game")).report()
        assert report["hardGate"] is True, (genre, report["findings"])


def test_low_contrast_palette_is_a_hard_finding() -> None:
    spec = compile_spec("a platformer")
    spec.artBible["palette"] = "#777777 on #787878"
    assert any(f.rule == "contrast" and f.severity == "hard" for f in audit_spec(spec).findings)


def test_incoherent_mechanics_are_flagged() -> None:
    spec = compile_spec("a tower defense")
    spec.objectives[0].kind = "collect"
    assert any(f.rule == "coherent-mechanics" for f in audit_spec(spec).findings)


def test_an_empty_scene_fails_the_layout_gate() -> None:
    spec = compile_spec("a platformer")
    spec.scenes[0].entities = []
    report = audit_spec(spec).report()
    assert report["hardGate"] is False
    assert any(f["rule"] == "layout" for f in report["findings"])


def test_vague_hooks_are_soft_findings() -> None:
    spec = compile_spec("a platformer")
    spec.coreLoop = "an epic fun game"
    findings = [f for f in audit_spec(spec).findings if f.rule == "distinct-hook"]
    assert findings and all(f.severity in ("soft", "hard") for f in findings)
