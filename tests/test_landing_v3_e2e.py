"""E2E checks for the v3 landing page (v3.html).

Run:  .venv/bin/python -m pytest tests/test_landing_v3_e2e.py -v
"""

import http.server
import pathlib
import socketserver
import threading

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORT = 4198
WIDTHS = [320, 375, 414, 768, 1280]


@pytest.fixture(scope="module")
def site():
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT), **kwargs)

        def log_message(self, *args):
            pass

    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", PORT), Handler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{PORT}/v3.html"
        httpd.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        yield b
        b.close()


def _open(browser, url, width=1280, reduced=False):
    ctx = browser.new_context(
        viewport={"width": width, "height": 900},
        reduced_motion="reduce" if reduced else "no-preference",
    )
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.goto(url, wait_until="networkidle")
    return ctx, page, errors


@pytest.mark.e2e
def test_renders_without_errors(browser, site):
    ctx, page, errors = _open(browser, site)
    assert page.locator("h1").count() == 1
    for sid in ["top", "gate", "capabilities", "memory", "install", "deploy", "faq"]:
        assert page.locator(f"#{sid}").is_visible(), f"#{sid} not visible"
    assert page.locator(".pipeline li").count() == 5
    assert not errors, errors
    ctx.close()


@pytest.mark.e2e
@pytest.mark.parametrize("width", WIDTHS)
def test_no_horizontal_overflow(browser, site, width):
    ctx, page, _ = _open(browser, site, width=width)
    overflow = page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert overflow <= 0, f"{overflow}px horizontal overflow at {width}px"
    ctx.close()


@pytest.mark.e2e
@pytest.mark.parametrize("width", [375, 1280])
def test_targets_meet_44px(browser, site, width):
    ctx, page, _ = _open(browser, site, width=width)
    small = page.evaluate(
        """() => {
          const out = [];
          document.querySelectorAll('a, button, summary').forEach(el => {
            if (el.classList.contains('inline-link') || el.classList.contains('skip')) return;
            const r = el.getBoundingClientRect();
            if (!r.width || !r.height) return;
            if (r.width < 44 || r.height < 44)
              out.push({text: (el.innerText || '').trim().slice(0, 30), w: Math.round(r.width), h: Math.round(r.height)});
          });
          return out;
        }"""
    )
    assert not small, f"below 44x44 at {width}px: {small}"
    ctx.close()


@pytest.mark.e2e
def test_terminal_tabs_and_keyboard(browser, site):
    ctx, page, _ = _open(browser, site, reduced=True)
    page.click("#tab-teams")
    assert page.locator("#cap-teams").is_visible()
    assert page.locator("#cap-status").is_hidden()
    assert "security-review" in page.locator("#cap-teams").inner_text()
    page.focus("#tab-teams")
    page.keyboard.press("ArrowRight")
    assert page.evaluate("document.activeElement.id") == "tab-learning"
    assert page.locator("#cap-learning").is_visible()
    ctx.close()


@pytest.mark.e2e
def test_reduced_motion_shows_output_immediately(browser, site):
    ctx, page, _ = _open(browser, site, reduced=True)
    page.click("#term-replay")
    out = page.locator("#cap-status .out")
    assert "is-hidden" not in (out.get_attribute("class") or "")
    assert page.locator("#cap-status .cmd").inner_text() == "jebat status"
    ctx.close()


@pytest.mark.e2e
def test_replay_types_then_reveals(browser, site):
    ctx, page, _ = _open(browser, site)
    page.click("#term-replay")
    assert page.locator("#term-replay").is_disabled()
    page.wait_for_function(
        "!document.querySelector('#cap-status .out').classList.contains('is-hidden')",
        timeout=4000,
    )
    assert page.locator("#cap-status .cmd").inner_text() == "jebat status"
    assert page.locator("#term-replay").is_enabled()
    ctx.close()


@pytest.mark.e2e
def test_install_methods_and_copy_error_state(browser, site):
    ctx, page, _ = _open(browser, site)
    assert "install.sh" in page.locator("#install-cmd").inner_text()
    page.click("#m-docker")
    assert "docker compose" in page.locator("#install-cmd").inner_text()
    assert "Docker Engine" in page.locator("#install-req").inner_text()
    page.click("#m-cli")
    assert "install.sh" in page.locator("#install-cmd").inner_text()
    # Headless Chromium denies clipboard writes without a grant: the error path must explain recovery.
    page.evaluate("() => { navigator.clipboard.writeText = () => Promise.reject(new Error('denied')); }")
    page.click("#copy-install")
    assert page.locator("#copy-install").inner_text() == "Retry"
    assert "copy them manually" in page.locator("#copy-status").inner_text()
    ctx.close()
