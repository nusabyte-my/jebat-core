import asyncio
import base64
import re
import sys
from pathlib import Path

import pytest

from jebat.features.browser import browser


def test_browser_mutations_and_javascript_are_gated():
    from jebat.tools import TOOL_REGISTRY

    assert TOOL_REGISTRY["browser_navigate"].safety_tier == "auto"
    assert TOOL_REGISTRY["browser_snapshot"].safety_tier == "auto"
    assert TOOL_REGISTRY["browser_get_images"].safety_tier == "auto"
    assert TOOL_REGISTRY["browser_click"].safety_tier == "confirm"
    assert TOOL_REGISTRY["browser_type"].safety_tier == "confirm"
    assert TOOL_REGISTRY["browser_scroll"].safety_tier == "auto"
    assert TOOL_REGISTRY["browser_back"].safety_tier == "auto"
    assert TOOL_REGISTRY["browser_vision"].safety_tier == "auto"
    assert TOOL_REGISTRY["browser_console"].safety_tier == "confirm"


@pytest.mark.anyio
async def test_playwright_user_interaction_smoke():
    if not browser._PLAYWRIGHT_AVAILABLE:
        pytest.skip("Playwright not installed")
    page = await browser._ensure_page()
    await page.set_content('''<html><body><label for="q">Search</label>
      <input id="q"><button id="go">Search now</button><p id="out"></p>
      <script>document.querySelector("#go").onclick=()=>document.querySelector("#out").textContent=document.querySelector("#q").value</script>
      </body></html>''')
    snapshot, refs = await browser._build_ax_tree(page)
    field = next(ref for ref, selector in refs.items() if "textbox" in selector)
    button = next(ref for ref, selector in refs.items() if "button" in selector)
    typed = await browser.browser_type(field, "JEBAT browser test")
    clicked = await browser.browser_click(button)
    assert typed["typed_into"] == field
    # browser_click reports a failure as {"error": ...}: surface it, don't KeyError.
    assert "error" not in clicked, clicked.get("error")
    assert clicked["clicked"] == button
    assert await page.locator("#out").inner_text() == "JEBAT browser test"
    await browser.browser_cleanup()
