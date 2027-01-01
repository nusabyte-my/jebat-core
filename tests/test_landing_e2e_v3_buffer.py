"""Browser checks for the Neovim-style pages: the homepage (/), docs, install, harness and legal/.

Run:  .venv/bin/python -m pytest tests/test_landing_e2e_v3_buffer.py -v
Rebuild the pages first if you changed a source: python3 scripts/site/build.py
"""

import http.server
import pathlib
import socketserver
import threading

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORT = 4207
WIDTHS = [320, 375, 414, 768, 1280, 1920]
BOTTOM_CHROME = 56  # statusline + command line


@pytest.fixture(scope="module")
def site():
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT), **kwargs)

        def log_message(self, *args):
            pass

    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", PORT), Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{PORT}/"
        httpd.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        yield b
        b.close()


def _open(browser, url, width=1280, height=900, reduced=False, js=True, perms=None, touch=False):
    ctx = browser.new_context(
        viewport={"width": width, "height": height},
        reduced_motion="reduce" if reduced else "no-preference",
        java_script_enabled=js,
        permissions=perms or [],
        has_touch=touch, is_mobile=touch,
    )
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("requestfailed", lambda r: errors.append("failed: " + r.url))
    page.on("response", lambda r: r.status >= 400 and errors.append(f"{r.status}: {r.url}"))
    page.goto(url, wait_until="networkidle")
    return ctx, page, errors


SMALL_TARGETS = """(exempt) => [...document.querySelectorAll('a, button, input, summary')]
    .filter(e => e.offsetParent !== null && getComputedStyle(e).visibility !== 'hidden')
    .filter(e => !e.closest('p, td, dd, .ledger-list, .cmdline'))
    .filter(e => !(e.matches('summary') && e.tabIndex < 0))
    .filter(e => !(exempt && e.closest(exempt)))
    .map(e => [e.textContent.trim().slice(0, 30) || e.getAttribute('aria-label'), e.getBoundingClientRect()])
    .filter(([, r]) => r.width > 0 && (r.height < 43.5 || r.width < 23.5))
    .map(([t, r]) => `${t} ${Math.round(r.width)}x${Math.round(r.height)}`)"""


@pytest.mark.e2e
@pytest.mark.parametrize("width", WIDTHS)
def test_layout_at_width(browser, site, width):
    ctx, page, errors = _open(browser, site, width=width)
    assert errors == []
    overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
    assert overflow <= 0, f"horizontal overflow {overflow}px at {width}"
    # with a fine pointer the file tree and footer rows may be denser, like an editor
    small = page.evaluate(SMALL_TARGETS, ".tree, .foot-links, .statusline")  # 24px+ (WCAG 2.5.8 AA) with a fine pointer
    assert small == [], small
    measure = page.evaluate("document.querySelector('#why .md').getBoundingClientRect().width")
    assert measure <= 900, f"reading measure {measure}px is too wide"
    ctx.close()


@pytest.mark.e2e
def test_touch_targets_on_a_phone(browser, site):
    ctx, page, _ = _open(browser, site, width=390, height=844, touch=True)
    page.click("#tree-toggle")
    assert page.is_visible("#tree")
    small = page.evaluate(SMALL_TARGETS, None)
    assert small == [], small
    page.click("#tree a[href='#install']")
    assert page.is_hidden("#tree")
    ctx.close()


@pytest.mark.e2e
def test_hero_fits_first_screen_and_fonts_load(browser, site):
    ctx, page, _ = _open(browser, site, width=1280, height=800)
    for sel in ["h1", ".lead", ".hero .btn-primary"]:
        bottom = page.evaluate(f"document.querySelector('{sel}').getBoundingClientRect().bottom")
        assert bottom <= 800 - BOTTOM_CHROME, f"{sel} below the fold ({bottom})"
    assert page.evaluate("document.fonts.check('600 40px \"Jebat Neon\"')")
    assert page.evaluate("document.fonts.check('400 17px \"Iosevka Aile\"')")
    body_font = page.evaluate("getComputedStyle(document.body).fontFamily")
    h1_font = page.evaluate("getComputedStyle(document.querySelector('h1')).fontFamily")
    assert "Iosevka Aile" in body_font and h1_font.lstrip('"').startswith("Jebat Neon")
    ctx.close()


@pytest.mark.e2e
def test_gate_diagnostic_prompt_and_ledger_chain(browser, site):
    ctx, page, errors = _open(browser, site)
    page.click("button.chip[data-cmd='sudo rm -rf /var/log']")
    assert page.text_content("#gate-out .sev") == "DANGEROUS"
    assert page.text_content("#gate-out .sign") == "E"
    assert page.text_content("#gate-out .ask") == "[DANGEROUS] terminal: sudo rm -rf /var/log\nProceed? [Y/n]: "
    assert page.text_content("#sl-diag .e").strip().endswith("1")
    page.click(".decide button[data-v='n']")
    page.wait_for_selector("#ledger-list li .h >> text=hash")
    page.click("button.chip[data-cmd='ls -la src/']")
    assert page.text_content("#gate-out .sev") == "AUTO"
    page.wait_for_function("document.querySelectorAll('#ledger-list li').length === 2")
    assert page.text_content("#sl-diag .i").strip().endswith("1")
    page.click("#ledger-verify")
    assert "Chain intact: 2 records" in page.text_content("#ledger-status")
    page.click("#ledger-tamper")
    page.click("#ledger-verify")
    assert "Chain broken at record 1" in page.text_content("#ledger-status")
    assert page.locator("#ledger-list li.broken").count() == 1
    page.click("#ledger-tamper")
    page.click("#ledger-verify")
    assert "Chain intact" in page.text_content("#ledger-status")
    hashes = page.evaluate("[...document.querySelectorAll('#ledger-list .h')].map(e => e.textContent)")
    assert f"prev {hashes[0].split()[1]}" in hashes[1]
    page.fill("#gate-cmd", "")
    page.click("#gate-form button[type=submit]")
    assert page.get_attribute("#gate-cmd", "aria-invalid") == "true"
    page.fill("#gate-cmd", "rm\x1c-rf /")
    page.press("#gate-cmd", "Enter")
    assert "control characters" in page.text_content("#gate-out")
    page.fill("#gate-cmd", "git status")
    page.press("#gate-cmd", "Enter")
    assert page.get_attribute("#gate-cmd", "aria-invalid") is None
    page.click("button.chip[data-cmd='git push']")
    page.click("button.chip[data-cmd='ls -la src/']")
    page.wait_for_function("document.querySelectorAll('#ledger-list li').length === 5")
    page.click("#ledger-verify")
    assert "Chain intact: 5 records" in page.text_content("#ledger-status")
    assert errors == []
    ctx.close()


@pytest.mark.e2e
def test_line_numbers_and_motions(browser, site):
    ctx, page, errors = _open(browser, site)
    page.locator("#why p").first.click()
    cur = page.evaluate("document.querySelector('.ln.cursorline').dataset.ln")
    pos = page.text_content("#sl-pos")
    assert pos == f"{cur}:1", (pos, cur)  # the cursor line shows its absolute number
    # relativenumber: the next line shows 1
    assert page.evaluate("[...document.querySelectorAll('.ln')].some(e => e.dataset.ln === '1' && !e.classList.contains('cursorline'))")
    before = int(pos.split(":")[0])
    page.keyboard.press("j")
    assert page.text_content("#sl-pos") == f"{before + 1}:1"
    page.keyboard.press("k")
    assert page.text_content("#sl-pos") == f"{before}:1"
    page.keyboard.press("}")
    page.wait_for_function("document.querySelector('#sl-file').textContent.endsWith('gate.md')")
    page.keyboard.press("Shift+G")
    page.wait_for_function("document.querySelector('#sl-pct').textContent === 'Bot'")
    page.keyboard.press("g")
    page.keyboard.press("g")
    page.wait_for_function("scrollY < 5")
    assert page.text_content("#sl-pos") == "1:1"
    # :set nonu removes the numbers
    page.keyboard.press(":")
    page.keyboard.type("set nonu")
    page.keyboard.press("Enter")
    assert page.evaluate("document.querySelectorAll('.ln[data-ln]').length") == 0
    assert errors == []
    ctx.close()


@pytest.mark.e2e
def test_insert_mode_telescope_cmdline_whichkey_leader(browser, site):
    ctx, page, errors = _open(browser, site)
    page.locator("#why p").first.click()
    # shortcuts never fire while typing
    page.click("#gate-cmd")
    assert page.text_content("#sl-mode") == "INSERT"
    assert page.text_content("#cmd-mode") == "-- INSERT --"
    assert page.text_content("#cmd-msg") != "-- INSERT --"  # the status region stays quiet
    pos = page.text_content("#sl-pos")
    page.keyboard.type("jjj")
    assert page.text_content("#sl-pos") == pos
    page.keyboard.press("Escape")
    assert page.text_content("#sl-mode") == "NORMAL"
    # Telescope
    page.keyboard.press("/")
    assert page.is_visible("#telescope")
    page.keyboard.type("install")
    assert page.locator("#ts-results [role=option]").count() >= 1
    assert page.get_attribute("#ts-input", "aria-activedescendant") == "ts-opt-0"
    page.keyboard.press("Enter")
    assert page.is_hidden("#telescope")
    page.wait_for_function("Math.abs(document.querySelector('#install').getBoundingClientRect().top) < 160")
    # command line
    page.keyboard.press(":")
    assert page.text_content("#sl-mode") == "COMMAND"
    page.keyboard.type("nope")
    page.keyboard.press("Enter")
    assert "E492: Not an editor command: nope" in page.text_content("#cmd-msg")
    assert page.evaluate("document.activeElement !== document.body")  # focus went back
    page.keyboard.press(":")
    page.keyboard.type("wq")
    page.keyboard.press("Enter")
    assert page.text_content("#cmd-msg").startswith("E45:")
    page.keyboard.press(":")
    page.keyboard.type("faq")
    page.keyboard.press("Enter")
    page.wait_for_function("(Math.abs(document.querySelector('#faq').getBoundingClientRect().top) < 160 || Math.ceil(scrollY + innerHeight) >= document.documentElement.scrollHeight - 2)")
    # folds
    page.locator("#faq details summary").first.click()
    assert page.evaluate("document.querySelector('#faq details').open")
    page.keyboard.press("z")
    page.keyboard.press("Shift+M")  # a real Shift keydown comes first
    assert page.evaluate("[...document.querySelectorAll('#faq details')].every(d => !d.open)")
    page.keyboard.press("z")
    page.keyboard.press("Shift+R")
    assert page.evaluate("[...document.querySelectorAll('#faq details')].every(d => d.open)")
    # which-key help and leader
    page.keyboard.press("?")
    assert page.is_visible("#whichkey")
    page.mouse.click(700, 300)  # clicking the page closes it, nothing stays stuck
    assert page.is_hidden("#whichkey")
    page.keyboard.press("?")
    page.keyboard.press("Escape")
    assert page.is_hidden("#whichkey")
    page.keyboard.press("\\")
    assert page.is_visible("#whichkey")
    page.keyboard.press("e")
    assert page.is_hidden("#whichkey")
    assert page.get_attribute("#tree-toggle", "aria-expanded") == "false"
    # turning shortcuts off
    page.click("#keys-toggle")
    assert page.get_attribute("#keys-toggle", "aria-pressed") == "false"
    page.keyboard.press("/")
    assert page.is_hidden("#telescope")
    assert errors == []
    ctx.close()


@pytest.mark.e2e
def test_tabs_and_copy(browser, site):
    ctx, page, errors = _open(browser, site, perms=["clipboard-read", "clipboard-write"])
    page.click("#t-teams")
    assert page.is_visible("#p-teams") and page.is_hidden("#p-status")
    page.focus("#t-teams")
    page.keyboard.press("ArrowRight")
    assert page.is_visible("#p-learning")
    assert "Record an explicit reviewer decision" in page.text_content("#p-learning")  # complete, not cut
    page.click(".copy")
    page.wait_for_selector(".copy[data-state='done']")
    assert page.text_content(".copy") == "Copied"
    assert "jebat.online/install.sh" in page.evaluate("navigator.clipboard.readText()")
    assert errors == []
    ctx.close()


@pytest.mark.e2e
def test_copy_failure_explains_recovery(browser, site):
    ctx, page, _ = _open(browser, site)
    page.evaluate("Object.defineProperty(navigator, 'clipboard', { value: { writeText: () => Promise.reject(new Error('denied')) } })")
    page.click(".copy")
    page.wait_for_selector(".copy[data-state='error']")
    assert "copy them by hand" in page.text_content(".copy-status")
    ctx.close()


@pytest.mark.e2e
@pytest.mark.parametrize("page_path", ["legal/", "legal/privacy.html", "legal/terms.html", "legal/acceptable-use.html", "legal/security.html"])
@pytest.mark.parametrize("width", [320, 1280])
def test_legal_pages(browser, site, page_path, width):
    url = site + page_path
    ctx, page, errors = _open(browser, url, width=width)
    assert errors == []
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
    hrefs = page.evaluate("[...document.querySelectorAll('footer a')].map(a => a.getAttribute('href'))")
    for needed in ["https://nusabyte.my/", "https://nusabyte.my/legal/privacy", "https://nusabyte.my/legal/terms", "../legal/privacy.html"]:
        assert needed in hrefs, needed
    assert "NusaByte IT Solutions" in page.text_content(".foot-meta")
    assert page.locator(".tree a[aria-current='page']").count() == 1
    ctx.close()


@pytest.mark.e2e
@pytest.mark.parametrize("page_path,sections", [("docs.html", 16), ("install.html", 8), ("harness.html", 7), ("proof.html", 14)])
@pytest.mark.parametrize("width", [320, 1440])
def test_doc_pages(browser, site, page_path, sections, width):
    ctx, page, errors = _open(browser, site + page_path, width=width)
    assert errors == []
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
    assert page.locator("main .buf[id]").count() == sections + 1  # README + one buffer per section
    assert page.locator(".buffers a[aria-current='page']").count() == 1
    # no one-line `curl | bash` installs anywhere: the site's own gate marks them dangerous
    assert not page.evaluate("/install\\.sh \\| (ba)?sh/.test([...document.querySelectorAll('main .md > :not(.term-shot)')].map(e => e.textContent).join(' '))")
    assert page.text_content("#sl-file").startswith("~/jebat/")
    ctx.close()


@pytest.mark.e2e
def test_docs_keeps_old_anchors_and_finder_reaches_sections(browser, site):
    old_ids = ["quickstart", "installation", "configuration", "deploy-local", "deploy-docker", "deploy-vps",
               "deploy-airgap", "guide-llm", "guide-memory", "guide-agents", "guide-mcp", "guide-security",
               "api-reference", "architecture", "cli-commands", "troubleshooting"]
    ctx, page, errors = _open(browser, site + "docs.html")
    for sid in old_ids:
        assert page.locator(f"#{sid}").count() == 1, sid
    assert page.locator(f"#tree a[href='#guide-mcp']").count() == 1
    page.locator("#top p").first.click()
    page.keyboard.press("/")
    page.keyboard.type("guide-mcp")
    page.keyboard.press("Enter")
    page.wait_for_function("Math.abs(document.querySelector('#guide-mcp').getBoundingClientRect().top) < 160")
    assert page.text_content("#sl-file").endswith("guide-mcp.md")
    assert errors == []
    ctx.close()


@pytest.mark.e2e
@pytest.mark.parametrize("anchor", ["install", "gate", "sessions", "faq"])
def test_deep_links_land_on_a_visible_section(browser, site, anchor):
    ctx, page, errors = _open(browser, site + "#" + anchor)
    page.wait_for_function(f"(Math.abs(document.querySelector('#{anchor}').getBoundingClientRect().top) < 200 || Math.ceil(scrollY + innerHeight) >= document.documentElement.scrollHeight - 2)")
    assert page.is_visible(f"#{anchor} h2")
    page.wait_for_function(f"document.querySelector('#sl-file').textContent.endsWith('{anchor}.md')")
    assert errors == []
    ctx.close()


@pytest.mark.e2e
def test_intel_panel_lanes_keys_and_cve_search(browser, site):
    ctx, page, errors = _open(browser, site)
    page.wait_for_selector("#sl-intel:not([hidden])")  # the feed loads when the browser is idle
    assert page.text_content("#sl-intel-n").strip().isdigit()
    page.locator("#why p").first.click()
    page.keyboard.press("\\")
    page.keyboard.press("x")
    page.wait_for_selector("#intel:not([hidden]) #intel-list [role=option]")
    assert page.get_attribute("#sl-intel", "aria-expanded") == "true"
    first = page.get_attribute("#iopt-0", "href")
    assert first.startswith("https://nvd.nist.gov/vuln/detail/CVE-")
    assert "updated 20" in page.text_content("#intel-meta")
    page.keyboard.press("j")
    assert page.get_attribute("#intel-list", "aria-activedescendant") == "iopt-1"
    page.click("#itab-ai")
    assert page.get_attribute("#itab-ai", "aria-selected") == "true"
    assert not page.get_attribute("#iopt-0", "href").startswith("https://nvd")
    page.focus("#intel-list")
    page.keyboard.press("q")
    assert page.is_hidden("#intel")
    # CVEs are searchable in Telescope once the feed is in
    page.keyboard.press("/")
    page.keyboard.type("CVE-")
    assert page.locator("#ts-results [role=option]").count() >= 1
    assert "CVE-" in page.text_content("#ts-preview")
    page.keyboard.press("Escape")
    # :cclose and :intel
    page.keyboard.press(":")
    page.keyboard.type("intel news")
    page.keyboard.press("Enter")
    page.wait_for_selector("#intel:not([hidden])")
    assert page.get_attribute("#itab-news", "aria-selected") == "true"
    page.keyboard.press("Escape")
    page.keyboard.press(":")
    page.keyboard.type("cclose")
    page.keyboard.press("Enter")
    assert page.is_hidden("#intel")
    assert errors == []
    ctx.close()


@pytest.mark.e2e
def test_intel_feed_failure_offers_retry(browser, site):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.route("**/assets/news.json*", lambda r: r.fulfill(status=503, body="down"))
    page.goto(site, wait_until="networkidle")
    page.locator("#why p").first.click()
    page.keyboard.press(":")
    page.keyboard.type("intel")
    page.keyboard.press("Enter")
    page.wait_for_selector("#intel-retry")
    assert "HTTP 503" in page.text_content("#intel-list")
    page.unroute("**/assets/news.json*")
    page.click("#intel-retry")
    page.wait_for_selector("#intel-list [role=option]")
    ctx.close()


@pytest.mark.e2e
def test_icon_font_and_toasts(browser, site):
    ctx, page, errors = _open(browser, site)
    assert page.evaluate("document.fonts.check('16px \"Jebat Icons\"', '\\uF188')")
    page.click("button.chip[data-cmd='ls -la src/']")
    page.wait_for_selector(".toast.ok")
    assert "record 1 approved" in page.text_content(".toast.ok")
    assert page.get_attribute("#toasts", "aria-hidden") == "true"  # the live region carries the same news
    assert "ms to interactive" in page.text_content("#cmd-msg")
    assert errors == []
    ctx.close()


@pytest.mark.e2e
def test_old_preview_url_redirects_home(browser, site):
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(site + "landing/")
    page.wait_for_url(site, timeout=5000)
    assert page.locator("#hero-title").count() == 1
    ctx.close()


@pytest.mark.e2e
def test_works_without_javascript(browser, site):
    ctx, page, _ = _open(browser, site, js=False)
    assert page.is_visible("h1")
    assert page.is_visible("#gate-out .ask")
    for chrome in ["#statusline", "#cmdline-bar", "#telescope", "#whichkey"]:
        assert page.is_hidden(chrome), chrome
    for pid in ["p-status", "p-workflow", "p-teams", "p-learning"]:
        assert page.is_visible(f"#{pid}")
    assert page.is_visible("#install-cmd")
    ctx.close()


@pytest.mark.e2e
def test_reduced_motion_and_focus_ring(browser, site):
    ctx, page, _ = _open(browser, site, reduced=True)
    dur = page.evaluate("getComputedStyle(document.querySelector('.btn')).transitionDuration")
    assert all(float(d.strip().rstrip("s")) <= 0.0001 for d in dur.split(",")), dur
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle") == "solid"
    ctx.close()
