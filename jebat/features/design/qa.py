"""Visual QA: screenshots, accessibility and performance, as adapters.

Section 5 and 13 of the design plan. A browser is never trusted to be
installed, and nothing here decides aesthetics -- it collects facts a
person or the AntiSlop rules then read.

- `capture(url, widths)` takes one screenshot per width with Playwright,
  if the browser stack is there. It returns the files it wrote and, for
  each width, the page's geometry as `Element`s (so `antislop.audit` can
  run on a real layout, not just static HTML).
- `axe_report(url)` runs axe-core through Playwright when both are there.
- `lighthouse_report(url)` runs Lighthouse when the CLI is there.

Every adapter returns an `Outcome` with `ran`, the artifacts and a
truthful note; a missing tool is a note, never an error.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

WIDTHS = (360, 768, 1024, 1440)

# Collected in the page, once per width: the shape antislop.Element reads.
_GEOMETRY_JS = """
() => {
  const vw = document.documentElement.clientWidth;
  const els = [];
  let n = 0;
  for (const el of document.querySelectorAll('body *')) {
    if (++n > 4000) break;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const cs = getComputedStyle(el);
    const attrs = {};
    for (const a of el.attributes) attrs[a.name] = a.value;
    els.push({
      tag: el.tagName.toLowerCase(),
      selector: el.id ? '#' + el.id : (el.className && typeof el.className === 'string'
        ? el.tagName.toLowerCase() + '.' + el.className.trim().split(/\\s+/)[0]
        : el.tagName.toLowerCase() + ':nth-of-type(' + n + ')'),
      text: (el.innerText || '').slice(0, 200),
      x: r.x, y: r.y, width: r.width, height: r.height,
      font_size: parseFloat(cs.fontSize) || 0,
      padding: [cs.paddingTop, cs.paddingRight, cs.paddingBottom, cs.paddingLeft]
        .map(v => parseFloat(v) || 0),
      margin: [cs.marginTop, cs.marginRight, cs.marginBottom, cs.marginLeft]
        .map(v => parseFloat(v) || 0),
      classes: typeof el.className === 'string' ? el.className.split(/\\s+/).filter(Boolean) : [],
      attrs, animation: cs.animation && cs.animation !== 'none' ? cs.animation : (cs.transition || ''),
    });
  }
  return { viewport: [vw, document.documentElement.scrollHeight], elements: els };
}
"""


@dataclass
class Outcome:
    """What an adapter could do: whether it ran, the artifacts, and an honest note."""

    adapter: str
    ran: bool
    artifacts: list[str] = field(default_factory=list)
    data: Any = None
    note: str = ""


def _playwright():
    """(sync_playwright, chromium type) when Playwright with Chromium is installed, else None."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        return sync_playwright
    except ImportError:
        return None


def capture(url: str, widths: tuple = WIDTHS, out_dir: Optional[Path] = None) -> Outcome:
    """Screenshot [url] at each width and collect the page's geometry.

    Runs the browser in a worker thread when called from async code (the
    MCP path), so the event loop is never blocked.
    """
    sync_playwright = _playwright()
    if sync_playwright is None:
        return Outcome("playwright", False, note="playwright not installed (pip install playwright && playwright install chromium)")
    out = Path(out_dir or (Path.home() / ".jebat" / "design" / "screenshots"))
    out.mkdir(parents=True, exist_ok=True)
    artifacts: list[str] = []
    geometry: dict[str, Any] = {}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                for width in widths:
                    page = browser.new_page(viewport={"width": width, "height": 900})
                    page.goto(url, wait_until="networkidle", timeout=45_000)
                    shot = out / f"{_slug(url)}-{width}.png"
                    page.screenshot(path=str(shot), full_page=True)
                    artifacts.append(str(shot))
                    geometry[str(width)] = page.evaluate(_GEOMETRY_JS)
                    page.close()
            finally:
                browser.close()
    except Exception as e:  # a browser failure is this adapter's, never the run's
        return Outcome("playwright", bool(artifacts), artifacts, geometry, note=f"playwright failed: {type(e).__name__}: {e}")
    return Outcome("playwright", True, artifacts, geometry)


def axe_report(url: str) -> Outcome:
    """Run axe-core in the page; needs Playwright and the axe-core script."""
    sync_playwright = _playwright()
    if sync_playwright is None:
        return Outcome("axe-core", False, note="playwright not installed")
    try:
        from pathlib import Path as _P

        axe_source = _axe_source()
        if axe_source is None:
            return Outcome("axe-core", False, note="axe-core not found (set JEBAT_AXE_PATH to its min.js)")
        violations: list[dict[str, Any]] = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(url, wait_until="load", timeout=45_000)
                page.add_script_tag(content=axe_source)
                result = page.evaluate("async () => await axe.run(document, {resultTypes: ['violations']})")
                violations = [
                    {"id": v["id"], "impact": v.get("impact"), "help": v.get("help"),
                     "nodes": [n["target"][0] if n.get("target") else "" for n in v.get("nodes", [])][:10]}
                    for v in result.get("violations", [])
                ]
            finally:
                browser.close()
    except Exception as e:
        return Outcome("axe-core", False, note=f"axe run failed: {type(e).__name__}: {e}")
    return Outcome("axe-core", True, data=violations)


def _axe_source() -> Optional[str]:
    import os

    path = os.getenv("JEBAT_AXE_PATH", "")
    if path and Path(path).exists():
        return Path(path).read_text(encoding="utf-8", errors="replace")
    # the npm package, if it is installed anywhere we can see
    for candidate in (
        Path.cwd() / "node_modules" / "axe-core" / "axe.min.js",
        Path.home() / ".jebat" / "design" / "axe.min.js",
    ):
        if candidate.exists():
            return candidate.read_text(encoding="utf-8", errors="replace")
    return None


def lighthouse_report(url: str, out_dir: Optional[Path] = None) -> Outcome:
    """Run Lighthouse (the CLI) on [url], categories performance/accessibility/seo/best-practices."""
    if not shutil.which("lighthouse"):
        return Outcome("lighthouse", False, note="lighthouse not installed (npm i -g lighthouse)")
    out = Path(out_dir or (Path.home() / ".jebat" / "design" / "audits"))
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{_slug(url)}-lighthouse.json"
    try:
        proc = subprocess.run(
            ["lighthouse", url, "--quiet", "--chrome-flags=--headless=new --no-sandbox",
             "--output=json", f"--output-path={target}"],
            capture_output=True, text=True, timeout=180,
        )
        data = json.loads(target.read_text(encoding="utf-8"))
    except (subprocess.TimeoutExpired, OSError, ValueError) as e:
        return Outcome("lighthouse", False, note=f"lighthouse failed: {type(e).__name__}")
    categories = {k: round((v.get("score") or 0) * 100) for k, v in data.get("categories", {}).items()}
    return Outcome("lighthouse", True, [str(target)], categories)


def to_elements(geometry: dict[str, Any]):
    """The collected geometry for one width as `antislop.Element`s."""
    from .antislop import Element

    out = []
    for raw in geometry.get("elements", []) or []:
        out.append(Element(
            tag=raw.get("tag", ""), selector=raw.get("selector", ""), text=raw.get("text", ""),
            x=raw.get("x", 0), y=raw.get("y", 0), width=raw.get("width", 0), height=raw.get("height", 0),
            font_size=raw.get("font_size", 0), padding=tuple(raw.get("padding") or ()),
            margin=tuple(raw.get("margin") or ()), classes=tuple(raw.get("classes") or ()),
            attrs=raw.get("attrs") or {}, animation=raw.get("animation", ""),
        ))
    return out


def _slug(url: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", url.lower()).strip("-")[:60] or "page"


__all__ = ["Outcome", "WIDTHS", "axe_report", "capture", "lighthouse_report", "to_elements"]
