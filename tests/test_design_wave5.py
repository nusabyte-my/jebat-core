"""The anti-slop engine and the design memory (the design plan's P0 work)."""

import pytest

from jebat.features.design.antislop import Element, audit, elements_from_html
from jebat.features.design.memory import Decision, DesignMemory

pytestmark = pytest.mark.unit


def test_overflow_and_a11y_are_blocks() -> None:
    result = audit([
        Element(tag="main", selector="main", x=0, y=0, width=1600, height=400),
        Element(tag="img", selector="img.hero", attrs={"src": "x.png"}),
        Element(tag="button", selector="#submit", text=""),
    ], viewport=(1440, 900))
    rules = {f.rule: f for f in result.findings}
    assert rules["layout.overflow"].severity == "error"
    assert rules["a11y.missing_alt"].severity == "error"
    assert rules["a11y.label"].severity == "error"
    assert result.hard_gate_passed is False
    report = result.report()
    assert report["schemaVersion"] == 1 and report["hardGatePassed"] is False and report["score"] is None
    assert report["findings"][0]["severity"] == "error"  # errors sort first
    assert "Anti-slop audit" in result.markdown()


def test_a_clean_page_passes() -> None:
    result = audit([
        Element(tag="h1", selector="h1", text="JEBAT", font_size=32),
        Element(tag="p", selector="p", text="Real copy, no placeholders.", font_size=16, padding=(16,), margin=(8,)),
        Element(tag="img", selector="img", attrs={"alt": "the workstation"}, font_size=16),
    ])
    assert result.findings == []
    assert result.hard_gate_passed is True


def test_card_nesting_repetition_type_scale_and_motion() -> None:
    cards = [
        Element(tag="div", selector=f"div.card-{n}", classes=("card", "rounded"),
                x=0, y=n * 120, width=400, height=100, font_size=10 + n, animation="spin 2s infinite")
        for n in range(4)
    ]
    # Three card levels around one element: the rule fires at depth >= 2.
    levels = [
        Element(tag="div", selector=f"div.level-{n}", classes=("card",),
                x=-n * 10, y=-n * 10, width=400 + n * 20, height=100 + n * 20)
        for n in range(3)
    ]
    result = audit(cards + levels)
    rules = [f.rule for f in result.findings]
    assert "card.nesting" in rules
    assert "card.repetition" in rules
    assert "type.scale" not in rules  # 4 sizes from the cards
    assert "motion.unnecessary" in rules


def test_exemptions_are_reported_as_info() -> None:
    el = Element(tag="img", selector="img.deco", attrs={"src": "x"})
    result = audit([el], exemptions={"a11y.missing_alt": "decorative, aria-hidden would be better"})
    finding = next(f for f in result.findings if f.rule == "a11y.missing_alt")
    assert finding.severity == "info" and finding.evidence.startswith("exempt:")
    assert result.hard_gate_passed is True


def test_html_collection_and_placeholder_copy() -> None:
    html = """<!doctype html><html><body>
    <h1>Real heading</h1><h1>Second heading</h1>
    <img src="a.png" alt="ok">
    <div class="hero"><p>Lorem ipsum dolor sit amet.</p></div>
    <button>Go</button>
    </body></html>"""
    els = elements_from_html(html)
    tags = [e.tag for e in els]
    assert "h1" in tags and "img" in tags and "button" in tags
    result = audit(els)
    rules = {f.rule for f in result.findings}
    assert "a11y.headings" in rules and "content.placeholder" in rules
    assert "a11y.missing_alt" not in rules


def test_design_memory_lifecycle(tmp_path) -> None:
    memory = DesignMemory(tmp_path / "memory.db")
    aid = memory.record(Decision(project="jebat", kind="token", subject="accent",
                                 decision="bronze #C97A40 for action", rationale="from the mark"))
    rid = memory.record(Decision(project="jebat", kind="direction", subject="hero",
                                 decision="glassmorphism hero", rationale="too generic",
                                 status="rejected"))
    approved = memory.retrieve("jebat")
    assert [d["id"] for d in approved] == [aid]  # a rejection is never served as an example
    rejected = memory.retrieve("jebat", status="rejected")
    assert rejected[0]["id"] == rid and rejected[0]["rationale"] == "too generic"
    assert memory.retrieve("jebat", query="bronze")[0]["id"] == aid
    assert memory.supersede(aid, by="v2") is True
    assert memory.retrieve("jebat") == []
    exported = memory.export("jebat")
    assert len(exported) == 2
    assert memory.delete_project("jebat") == 2
    assert memory.export() == []
    memory.close()


def test_a_decision_validates_kind_and_status(tmp_path) -> None:
    with pytest.raises(ValueError):
        Decision(project="p", kind="vibes", subject="s", decision="d")
    with pytest.raises(ValueError):
        Decision(project="p", kind="token", subject="s", decision="d", status="maybe")


def test_visual_qa_adapters_report_absence_honestly(monkeypatch) -> None:
    from jebat.features.design import qa

    monkeypatch.setattr(qa, "_playwright", lambda: None)
    monkeypatch.setattr(qa.shutil, "which", lambda name: None)
    shot = qa.capture("https://x.test/")
    assert shot.ran is False and "playwright not installed" in shot.note
    axe = qa.axe_report("https://x.test/")
    assert axe.ran is False
    lh = qa.lighthouse_report("https://x.test/")
    assert lh.ran is False and "lighthouse not installed" in lh.note


def test_geometry_becomes_elements_and_audits(monkeypatch) -> None:
    from jebat.features.design import qa

    geometry = {"1440": {"viewport": [1440, 900], "elements": [
        {"tag": "main", "selector": "main", "x": 0, "y": 0, "width": 1600, "height": 400,
         "font_size": 16, "attrs": {}, "classes": [], "padding": [16], "margin": []},
        {"tag": "img", "selector": "img.hero", "x": 0, "y": 0, "width": 100, "height": 50,
         "font_size": 16, "attrs": {"src": "x.png"}, "classes": [], "padding": [], "margin": []},
    ]}}
    els = qa.to_elements(geometry["1440"])
    result = audit(els, viewport=(1440, 900))
    rules = {f.rule for f in result.findings}
    assert "layout.overflow" in rules and "a11y.missing_alt" in rules


def test_visual_qa_tool_without_a_browser(monkeypatch) -> None:
    import asyncio

    from jebat.features.design import qa
    import jebat.tools.design_intel_tools as tools_mod

    monkeypatch.setattr(qa, "_playwright", lambda: None)
    monkeypatch.setattr(qa.shutil, "which", lambda name: None)
    out = asyncio.run(tools_mod.design_visual_qa("https://x.test/", axe=False))
    assert out["status"] == "ok"
    assert out["screenshots"]["ran"] is False
    assert out["audits"] == {}
    bad = asyncio.run(tools_mod.design_visual_qa("nope"))
    assert bad["status"] == "error"


def test_skill_router_routes_real_briefs() -> None:
    from jebat.features.design.skills import registry, route

    assert route("redesign the dashboard").primary.name == "ui-ux-pro"
    assert route("the hero animation feels janky").primary.name == "emil-design-engineering"
    assert route("make the landing page look less ai").primary.name == "frontend-design"
    assert route("").primary is None
    assert route("zzz nothing here").primary is None
    # accessibility is a constraint: routed on the rest, and said out loud
    acc = route("accessibility audit of the login page")
    assert acc.primary is not None
    assert "outrank" in acc.reason
    assert acc.to_dict()["precedence"][0] == "security"
    rows = registry()
    assert any(r["name"] == "antislop" and r["version"] == "unpinned" for r in rows)
