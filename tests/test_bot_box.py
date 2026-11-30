"""Bot-box tests: sandbox walls hold, honest off-state when bwrap is absent.

These are the seven self-check invariants plus module-shape checks. They
run for real on a host with bubblewrap; on a host without it, the
degrade-never-crash contract is what is asserted.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness import bot_box  # noqa: E402

ROOT = Path("/tmp/warkah-box-test")


def _bwrap_present() -> bool:
    return shutil.which("bwrap") is not None


def test_status_shape():
    st = bot_box.status()
    assert st.reason, "status must always carry a reason"
    assert st.ok is (shutil.which("bwrap") is not None) or not st.ok
    d = st.as_dict()
    assert d["box"] in ("bwrap", "off")


def test_box_status_matches_host():
    if _bwrap_present():
        # probe actually exercises bwrap; a broken kernel namespace shows off
        st = bot_box.status()
        assert isinstance(st.ok, bool)
    else:
        assert not bot_box.status().ok


def test_run_shape():
    """A run always returns the verdict-shaped record, never raises."""
    box = bot_box.Box(ROOT, "shape", env_extra=("WARKAH_BOX_TEST_SECRET",))
    r = box.run(["/usr/bin/true"])
    for key in ("ok", "rc", "stdout", "stderr", "timed_out"):
        assert key in r
    assert isinstance(r["ok"], bool)


def test_self_check_invariants():
    if not _bwrap_present():
        rep = bot_box.self_check(ROOT)
        assert rep["box"]["box"] == "off"
        assert rep["total"] == 1  # only the status check ran
        return
    rep = bot_box.self_check(ROOT)
    failed = [c for c in rep["checks"] if not c["passed"]]
    assert rep["total"] == 7, f"expected 7 checks, got {rep['total']}"
    assert not failed, f"self-check failed: {failed}"


def test_no_env_secret_crosses():
    if not _bwrap_present():
        return
    os.environ["WARKAH_BOX_TEST_SECRET"] = "tok_should_not_leak"
    try:
        box = bot_box.Box(ROOT, "envwall")
        r = box.shell("test -n \"$WARKAH_BOX_TEST_SECRET\" && echo LEAKED || echo CLEAN")
        assert "CLEAN" in r["stdout"], "secret crossed the environment wall"
    finally:
        os.environ.pop("WARKAH_BOX_TEST_SECRET", None)


def test_env_extra_vouched():
    """A caller-vouched name crosses; an unvouched one does not."""
    if not _bwrap_present():
        return
    os.environ["WARKAH_BOX_VOUCHED"] = "yes"
    os.environ["WARKAH_BOX_UNVOUCHED"] = "no"
    try:
        box = bot_box.Box(ROOT, "envallow", env_extra=("WARKAH_BOX_VOUCHED",))
        r = box.shell(
            "printf '%s %s' "
            "\"${WARKAH_BOX_VOUCHED:-missing}\" "
            "\"${WARKAH_BOX_UNVOUCHED:-missing}\""
        )
        assert r["stdout"].strip() == "yes missing", r["stdout"]
    finally:
        os.environ.pop("WARKAH_BOX_VOUCHED", None)
        os.environ.pop("WARKAH_BOX_UNVOUCHED", None)


def test_home_is_private():
    """The box HOME is the box dir, not the operator's home."""
    box = bot_box.Box(ROOT, "homes")
    assert str(Path.home()) not in str(box.home)
    assert box.home == ROOT / "boxes" / "homes" / "home"


def test_timeout_recorded_not_raised():
    if not _bwrap_present():
        return
    box = bot_box.Box(ROOT, "slow")
    r = box.run(["/bin/sh", "-c", "sleep 30"], timeout=2)
    assert r["timed_out"] is True
    assert r["rc"] == 124


def test_no_route_out():
    """DNS + default route absent inside the box (loopback-only net-ns)."""
    if not _bwrap_present():
        return
    box = bot_box.Box(ROOT, "nonet")
    r = box.shell(
        "ip route 2>/dev/null | grep -q default && echo HASROUTE || echo NOROUTE"
    )
    assert "NOROUTE" in r["stdout"], r["stdout"]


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
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"ERROR {name}: {type(exc).__name__} {exc}")
    sys.exit(1 if failures else 0)
