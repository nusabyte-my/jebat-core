"""The AntiSlop engine: deterministic rules over a rendered page, with evidence.

Section 8 of JEBAT-Design-Intelligence-AntiSlop-Plan.md, in its first P0
cut: the rules that can be decided from facts alone are code; the ones that
need judgment (does the gradient belong here?) stay a critique, never a
verdict here.

Input is what a browser or an HTML file gives: for each element, its tag,
attributes, its text, and its geometry (x, y, width, height). Rules read
that and produce `Finding`s with a selector and evidence -- never an
aesthetic score.

Rules (each can be exempted per project with a documented reason):
- layout.overflow      a page or a block wider than the viewport (block)
- card.nesting         cards inside cards, more than one level (warn)
- card.repetition      four or more sibling cards with the same shape (warn)
- type.scale           more than 8 distinct font sizes on one screen (warn)
- spacing.offgrid      paddings/margins not on the 4px grid (warn)
- motion.unnecessary   animations not explaining state, or long ones (warn)
- a11y.missing_alt     an image with no alt text (block)
- a11y.label           a control with no accessible name (block)
- a11y.headings        no h1, or several (warn)
- content.placeholder  lorem ipsum or "TODO" left in visible text (warn)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

GRID = 4
MAX_TYPE_SIZES = 8
SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}


@dataclass
class Element:
    """One element as a browser would report it."""

    tag: str
    selector: str
    text: str = ""
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    font_size: float = 0.0
    padding: tuple = ()
    margin: tuple = ()
    classes: tuple = ()
    attrs: dict = field(default_factory=dict)
    animation: str = ""

    def has_class(self, word: str) -> bool:
        return any(word in c for c in self.classes)


@dataclass
class Finding:
    rule: str
    severity: str  # error | warning | info
    selector: str
    evidence: str
    recommendation: str


@dataclass
class Audit:
    target: str
    viewport: tuple
    findings: list[Finding] = field(default_factory=list)

    @property
    def hard_gate_passed(self) -> bool:
        return not any(f.severity == "error" for f in self.findings)

    def by_severity(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.severity] = out.get(f.severity, 0) + 1
        return out

    def report(self) -> dict[str, Any]:
        """The audit report contract from the plan (schemaVersion 1)."""
        return {
            "schemaVersion": 1,
            "target": self.target,
            "viewport": {"width": self.viewport[0], "height": self.viewport[1]},
            "findings": [
                {"ruleId": f.rule, "severity": f.severity, "selector": f.selector,
                 "evidence": f.evidence, "recommendation": f.recommendation}
                for f in sorted(self.findings, key=lambda f: (SEVERITY_RANK.get(f.severity, 9), f.rule))
            ],
            "hardGatePassed": self.hard_gate_passed,
            # No score: the plan's own words are that the weights are uncalibrated,
            # and a number now would be an aesthetic guess dressed as measurement.
            "score": None,
        }

    def markdown(self) -> str:
        lines = [f"# Anti-slop audit -- {self.target}", "",
                 f"Viewport {self.viewport[0]}x{self.viewport[1]} · hard gate "
                 f"{'PASSED' if self.hard_gate_passed else 'FAILED'} · "
                 + ", ".join(f"{n} {sev}" for sev, n in sorted(self.by_severity().items())),
                 ""]
        if not self.findings:
            lines.append("Nothing found. The rules are listed in `jebat/features/design/antislop.py`.")
        for f in sorted(self.findings, key=lambda f: (SEVERITY_RANK.get(f.severity, 9), f.rule)):
            lines += [f"## `{f.rule}` · {f.severity} · `{f.selector}`",
                      f"- Evidence: {f.evidence}",
                      f"- Fix: {f.recommendation}", ""]
        return "\n".join(lines)


_LOREM = re.compile(r"(?i)\blorem ipsum\b|\btodo\b|\bplaceholder\b|\bdolor sit amet\b")


def audit(
    elements: Iterable[Element],
    target: str = "page",
    viewport: tuple = (1440, 900),
    exemptions: Optional[dict[str, str]] = None,
) -> Audit:
    """Run every deterministic rule over [elements].

    [exemptions] maps a rule id to the documented reason it does not apply
    here -- a gradient that is the product's own, say. An exempt rule is
    still reported, as info, so the exception stays visible.
    """
    els = list(elements)
    exemptions = exemptions or {}
    found: list[Finding] = []

    def add(rule: str, severity: str, selector: str, evidence: str, recommendation: str) -> None:
        if rule in exemptions:
            found.append(Finding(rule, "info", selector, f"exempt: {exemptions[rule]}", recommendation))
            return
        found.append(Finding(rule, severity, selector, evidence, recommendation))

    vw, vh = viewport

    # layout.overflow: anything sticking out horizontally is a block.
    for el in els:
        if el.width and el.x + el.width > vw + 1:
            add("layout.overflow", "error", el.selector,
                f"right edge at {el.x + el.width:.0f}px, viewport is {vw}px",
                "Find the fixed width or unwrapped row and make it fluid.")

    # card.*: the generic card stack is the most common AI slop.
    cards = [el for el in els if el.has_class("card") or el.has_class("rounded")]
    for el in cards:
        depth = sum(1 for other in cards if other is not el
                    and other.x <= el.x and other.y <= el.y
                    and other.x + other.width >= el.x + el.width
                    and other.y + other.height >= el.y + el.height)
        if depth >= 2:
            add("card.nesting", "warning", el.selector,
                f"nested {depth} levels inside other cards",
                "Use space and type for grouping; keep one card level.")
    siblings: dict[tuple, list[Element]] = {}
    for el in cards:
        siblings.setdefault((round(el.width), round(el.height)), []).append(el)
    for shape, group in siblings.items():
        if len(group) >= 4:
            add("card.repetition", "warning", group[0].selector,
                f"{len(group)} sibling cards of the same {shape[0]}x{shape[1]} shape",
                "Vary the sections: not every idea is a card in a row.")

    # type.scale: a screen with ten font sizes has no scale.
    sizes = sorted({round(el.font_size, 1) for el in els if el.font_size})
    if len(sizes) > MAX_TYPE_SIZES:
        add("type.scale", "warning", "body",
            f"{len(sizes)} distinct font sizes: {', '.join(str(s) for s in sizes)}",
            "Pick a scale of 5-6 steps and use them everywhere.")

    # spacing.offgrid: 2px is allowed for nudges, anything else off the 4px grid is not.
    off = []
    for el in els:
        for value in (*el.padding, *el.margin):
            if value and value % GRID and round(value) != 2:
                off.append(f"{el.selector}: {value}px")
                break
    if off:
        add("spacing.offgrid", "warning", off[0].split(":")[0],
            f"{len(off)} element(s) off the {GRID}px grid, e.g. {', '.join(off[:3])}",
            "Move every spacing value onto the 4px grid.")

    # motion.unnecessary: a loop that explains nothing, or anything over 400 ms of chrome.
    for el in els:
        anim = el.animation.lower()
        if not anim:
            continue
        if "infinite" in anim and "pulse" not in anim:
            add("motion.unnecessary", "warning", el.selector, f"looping animation: {el.animation[:60]}",
                "Keep only loops that show live state (a status pulse).")
        elif re.search(r"\b([4-9]\d\d|\d{4,})m?s\b", anim) and "transition" not in anim:
            add("motion.unnecessary", "warning", el.selector, f"long animation: {el.animation[:60]}",
                "UI chrome moves in 120-200 ms; long motion belongs to content moments.")

    # a11y.*: the ones a DOM can prove.
    for el in els:
        if el.tag == "img" and "alt" not in el.attrs:
            add("a11y.missing_alt", "error", el.selector, "img without alt", "Describe the image in alt.")
        if el.tag in ("button", "a", "input", "select", "textarea"):
            name = el.attrs.get("aria-label") or el.attrs.get("title") or el.text.strip()
            if not name and not el.attrs.get("aria-labelledby"):
                add("a11y.label", "error", el.selector,
                    f"<{el.tag}> with no accessible name", "Add text, aria-label or aria-labelledby.")
    h1s = [el for el in els if el.tag == "h1"]
    if not h1s:
        add("a11y.headings", "warning", "body", "no h1 on the page", "One h1 that states the page's topic.")
    elif len(h1s) > 1:
        add("a11y.headings", "warning", h1s[1].selector, f"{len(h1s)} h1 elements",
            "Keep one h1; demote the rest.")

    # content.placeholder: what nobody meant to ship.
    for el in els:
        if _LOREM.search(el.text or ""):
            add("content.placeholder", "warning", el.selector,
                f"placeholder text: {_LOREM.search(el.text).group(0)!r}",
                "Replace it with the real copy or delete it.")

    return Audit(target=target, viewport=(vw, vh), findings=found)


def elements_from_html(html: str) -> list[Element]:
    """A rough Element list from static HTML: tags, attributes, text, classes.

    No geometry (a static file has no layout), so the geometry rules stay
    silent and only the DOM-provable ones run -- which is the honest answer
    for a file without a browser.
    """
    from html.parser import HTMLParser

    class Collector(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.items: list[Element] = []
            self.stack: list[tuple[Element, int]] = []
            self.text_parts: list[str] = []

        def handle_starttag(self, tag, attrs):
            d = {k: (v or "") for k, v in attrs}
            classes = tuple(c for c in d.get("class", "").split() if c)
            el = Element(tag=tag, selector=_selector(tag, d, len(self.items)),
                         classes=classes, attrs=d,
                         animation=d.get("style", ""))
            self.items.append(el)
            if tag not in ("img", "input", "meta", "link", "br", "hr"):
                self.stack.append((el, len(self.text_parts)))

        def handle_endtag(self, tag):
            while self.stack:
                el, start = self.stack.pop()
                if el.tag == tag:
                    el.text = " ".join("".join(self.text_parts[start:]).split())
                    del self.text_parts[start:]
                    break

        def handle_data(self, data):
            if data.strip():
                self.text_parts.append(data)

    collector = Collector()
    try:
        collector.feed(html or "")
        collector.close()
    except Exception:
        pass
    return collector.items


def _selector(tag: str, attrs: dict, n: int) -> str:
    if attrs.get("id"):
        return f"#{attrs['id']}"
    if attrs.get("class"):
        return f"{tag}.{attrs['class'].split()[0]}"
    return f"{tag}:nth-of-type({n + 1})"


__all__ = ["Audit", "Element", "Finding", "audit", "elements_from_html"]
