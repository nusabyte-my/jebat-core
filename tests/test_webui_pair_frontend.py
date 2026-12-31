"""Frontend pairing handoff: static contract + JS execution.

Runs the api.js module in node against a stubbed window/fetch to prove the
exchange, key storage, and query stripping rather than grepping for strings.
"""

from __future__ import annotations

import json
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "jebat" / "services" / "webui" / "static"
API_JS = STATIC / "js" / "api.js"
INDEX = STATIC / "index.html"
NODE = "node"


def _api_js_runs_in_node(body: str) -> dict:
    """Execute the api.js source in node with a minimal browser stub."""
    source = API_JS.read_text(encoding="utf-8")
    harness = textwrap.dedent("""
        const sessionStorage = { _d: {}, getItem(k) { return this._d[k] ?? null; },
            setItem(k, v) { this._d[k] = String(v); }, removeItem(k) { delete this._d[k]; } };
        const localStorage = { _d: {}, getItem(k) { return null; }, setItem() {}, removeItem() {} };
        const location = { search: '?pair=abc12345', href: 'https://host.ts.net/webui/?pair=abc12345', pathname: '/webui/', hash: '' };
        let replaced = null;
        const history = { replaceState(_s, _t, url) { replaced = url; } };
        global.sessionStorage = sessionStorage;
        global.localStorage = localStorage;
        global.location = location;
        global.history = history;
        global.document = { getElementById: () => null };
        global.window = { location, history, addEventListener() {}, dispatchEvent() {} };
        let fetched = null;
        global.fetch = async (url, opts) => {
            fetched = { url, opts };
            return { ok: true, json: async () => ({ api_key: 'server-key' }) };
        };
        global.CustomEvent = class CustomEvent { constructor(type, init) { this.type = type; this.detail = init?.detail; } };
        global.setInterval = () => 0;
        global.setTimeout = (fn) => 0;
        global.clearTimeout = () => {};
    """) + source + "\n" + body + "\n"
    proc = subprocess.run([NODE, "-e", harness], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_pairing_exchange_stores_key_and_strips_query():
    result = _api_js_runs_in_node("""
        (async () => {
            const out = await API.consumePairing();
            console.log(JSON.stringify({ out, key: sessionStorage.getItem('jebat_api_key'), replaced }));
        })();
    """)
    assert result["out"] == {"paired": True, "error": ""}
    assert result["key"] == "server-key"
    assert "pair=" not in result["replaced"]
    assert result["replaced"].startswith("/webui/")


def test_pairing_failure_returns_code_string():
    source = API_JS.read_text(encoding="utf-8")
    harness = textwrap.dedent("""
        const sessionStorage = { _d: {}, getItem(k) { return this._d[k] ?? null; }, setItem(k, v) { this._d[k] = String(v); }, removeItem(k) { delete this._d[k]; } };
        const localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
        const location = { search: '?pair=badcode1', href: 'https://h/webui/?pair=badcode1', pathname: '/webui/', hash: '' };
        let replaced = null;
        const history = { replaceState(_s, _t, url) { replaced = url; } };
        global.sessionStorage = sessionStorage; global.localStorage = localStorage;
        global.location = location; global.history = history;
        global.document = { getElementById: () => null };
        global.window = { location, history, addEventListener() {}, dispatchEvent() {} };
        global.sessionStorage = sessionStorage;
        global.fetch = async () => ({ ok: false, json: async () => ({ error: 'pairing_code_invalid' }) });
        global.setInterval = () => 0; global.setTimeout = () => 0; global.clearTimeout = () => {};
        global.CustomEvent = class CustomEvent {};
    """) + source + """
        (async () => {
            const out = await API.consumePairing();
            console.log(JSON.stringify({ out, key: sessionStorage.getItem('jebat_api_key'), replaced }));
        })();
    """
    proc = subprocess.run([NODE, "-e", harness], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["out"] == {"paired": False, "error": "pairing_code_invalid"}
    assert result["key"] is None
    assert "pair=" not in result["replaced"]


def test_api_js_parses_as_script():
    proc = subprocess.run([NODE, "--check", str(API_JS)], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr


def test_index_contains_pairing_bootstrap_and_failure_message():
    html = INDEX.read_text(encoding="utf-8")
    assert "API.consumePairing()" in html
    assert "Pairing code expired or invalid. Run `jebat pair --tailscale` again." in html
    assert "jebat-pair-failed" in html
    # The pairing flow must never persist a credential to localStorage.
    assert "localStorage.setItem('jebat_api_key'" not in html
