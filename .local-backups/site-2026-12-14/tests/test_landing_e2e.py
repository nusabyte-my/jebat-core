"""E2E checks for the landing page deep links and the #proof section.

The guided experience hides every <section> except the view that matches the
active tab. A deep link such as /#proof must therefore select the proof view
on load — otherwise the section a visitor was sent to is invisible.

Run:  .venv/bin/python -m pytest tests/test_landing_e2e.py -v
"""

import functools
import http.server
import pathlib
import socketserver
import threading

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORT = 4199


@pytest.fixture(scope="module")
def site():
    """Serve the repo root so /index.html and /assets/* resolve like production."""

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT), **kwargs)

        def log_message(self, *args):  # keep pytest output clean
            pass

    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", PORT), Handler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{PORT}/"
        httpd.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def page(browser):
    pg = browser.new_page(viewport={"width": 1280, "height": 900})
    yield pg
    pg.close()


def _visible_sections(page):
    return page.evaluate(
        """() => {
          const out = [];
          document.querySelectorAll('main > header, main > section').forEach(s => {
            if (getComputedStyle(s).display !== 'none') out.push(s.id);
          });
          return out;
        }"""
    )


@pytest.mark.e2e
def test_deep_link_shows_target_section(page, site):
    """A visitor sent to /#proof must see the proof section, not the hero."""
    page.goto(f"{site}#proof", wait_until="networkidle")
    page.wait_for_timeout(400)
    visible = _visible_sections(page)
    assert "proof" in visible, f"proof section hidden on /#proof (visible: {visible})"
    assert "command" not in visible, "hero still shown alongside the proof section"


@pytest.mark.e2e
def test_proof_blocks_render(page, site):
    """The workflow strip, use cases, CLI capabilities and harness panel must render."""
    page.goto(f"{site}#proof", wait_until="networkidle")
    page.wait_for_timeout(400)
    assert page.locator(".proof-step").count() == 6
    assert page.locator(".proof-case").count() >= 4
    assert page.locator(".proof-cap").count() >= 6
    assert page.locator(".proof-harness").count() == 1
    assert page.locator(".harness-col").count() == 2


@pytest.mark.e2e
def test_root_hash_shows_hero(page, site):
    """Without a hash the hero is the active view."""
    page.goto(site, wait_until="networkidle")
    page.wait_for_timeout(400)
    visible = _visible_sections(page)
    assert "command" in visible, f"hero missing on bare / (visible: {visible})"


@pytest.mark.e2e
def test_no_horizontal_overflow(page, site):
    """The proof view must not scroll sideways at desktop width."""
    page.goto(f"{site}#proof", wait_until="networkidle")
    page.wait_for_timeout(400)
    overflow = page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert overflow <= 0, f"horizontal overflow of {overflow}px"


@pytest.mark.e2e
def test_interactive_targets_meet_44px(page, site):
    """Interactive controls need a 44x44 hit area (WCAG 2.2 target size)."""
    page.goto(f"{site}#proof", wait_until="networkidle")
    page.wait_for_timeout(400)
    small = page.evaluate(
        """() => {
          const out = [];
          document.querySelectorAll('a, button').forEach(el => {
            // Inline links inside running prose are exempt from the target rule.
            if (el.classList.contains('inline-link')) return;
            const r = el.getBoundingClientRect();
            if (!r.width || !r.height) return;
            if (getComputedStyle(el).display === 'none') return;
            if (r.width < 44 || r.height < 44) {
              out.push({text: (el.innerText || '').trim().slice(0, 30),
                        cls: el.className, w: Math.round(r.width), h: Math.round(r.height)});
            }
          });
          return out;
        }"""
    )
    assert not small, f"elements below 44x44: {small}"


@pytest.mark.e2e
def test_dock_tabs_switch_views(page, site):
    """The immersive dock must swap the visible section."""
    page.goto(site, wait_until="networkidle")
    page.wait_for_timeout(400)
    page.click('.experience-tab[data-experience="capabilities"]')
    page.wait_for_timeout(400)
    visible = _visible_sections(page)
    assert "creative" in visible, f"capabilities view did not open (visible: {visible})"
