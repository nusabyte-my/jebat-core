"""Browser plane tests: lifecycle, site memories, honest v0 limits.

Chrome-dependent tests skip cleanly (report SKIP) when no Chrome is on
PATH — degrade, never crash. The memory-tree tests are pure-filesystem
and always run.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness.browser import BrowserPlane  # noqa: E402

ROOT = Path("/tmp/warkah-browser-test")


def _chrome() -> str | None:
    return (shutil.which("google-chrome-stable") or shutil.which("google-chrome")
            or shutil.which("chromium"))


def test_status_shape():
    b = BrowserPlane(ROOT, port=9333)
    st = b.status()
    assert st["browser"] in ("off", "available", "chrome")
    assert "reason" in st


def test_status_off_without_chrome(monkeypatch=None):
    if _chrome():
        return  # host has chrome; the off-branch is untestable here
    st = BrowserPlane(ROOT).status()
    assert st["browser"] == "off"


def test_start_visit_stop_cycle():
    if not _chrome():
        print("SKIP test_start_visit_stop_cycle (no chrome)")
        return
    import shutil as _sh
    _sh.rmtree(ROOT, ignore_errors=True)
    b = BrowserPlane(ROOT, port=9333)
    st = b.start()
    assert st["browser"] == "chrome", st
    v = b.visit("about:blank")
    assert v.get("ok") and v.get("target_id"), v
    t = b.targets()
    assert t.get("ok") and any(x["id"] == v["target_id"] for x in t["targets"])
    assert b.stop()["browser"] == "stopped"


def test_visit_off_reports_error():
    if _chrome():
        # Force the off-path with a bogus browser dir won't work; use a
        # plane whose status we can make off by monkeypatching which().
        import jebat.harness.browser as bm
        orig = bm.shutil.which
        bm.shutil.which = lambda name: None
        try:
            b = bm.BrowserPlane(ROOT, port=9334)
            v = b.visit("about:blank")
            assert "error" in v and "off" in v["error"]
        finally:
            bm.shutil.which = orig
        return
    b = BrowserPlane(ROOT, port=9334)
    v = b.visit("about:blank")
    assert "error" in v


def test_site_memory_domain_sanitized():
    import shutil as _sh
    _sh.rmtree(ROOT, ignore_errors=True)
    b = BrowserPlane(ROOT, port=9337)
    r = b.remember_site("evil/../../etc", "nope")
    # slashes are stripped by the sanitizer -> one file inside sites/
    assert "ok" in r, r
    sites = list((ROOT / "memory" / "L2" / "sites").glob("*"))
    assert all(p.is_file() for p in sites), sites
    r2 = b.remember_site("", "empty")
    assert "error" in r2

def test_run_script_off_reports_error():
    import jebat.harness.browser as bm
    orig = bm.shutil.which
    bm.shutil.which = lambda name: None
    try:
        b = bm.BrowserPlane(ROOT, port=9335)
        r = b.run_script("any", "return 1")
        assert "error" in r
    finally:
        bm.shutil.which = orig



def test_site_memory_roundtrip():
    import shutil as _sh
    _sh.rmtree(ROOT, ignore_errors=True)
    b = BrowserPlane(ROOT, port=9336)
    r = b.remember_site("example.com", "login page uses #user field")
    assert r["ok"]
    rec = b.recall_site("example.com")
    assert "#user" in rec["note"]
    empty = b.recall_site("never-seen.com")
    assert empty["note"] == ""




if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    sys.exit(1 if failures else 0)
