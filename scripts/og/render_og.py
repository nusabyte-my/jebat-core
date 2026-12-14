"""Render scripts/og/og.html to assets/og-jebat.png at 1200x630 (Open Graph / X card size)."""
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "scripts" / "og" / "og.html"
OUT = ROOT / "assets" / "og-jebat.png"

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=1)
    page.goto(SRC.as_uri(), wait_until="networkidle")
    page.evaluate("document.fonts.ready")
    page.screenshot(path=str(OUT), type="png")
    browser.close()
print(OUT, OUT.stat().st_size, "bytes")
