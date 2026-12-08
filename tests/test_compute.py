"""Compute plane tests: the four-tool surface and its walls."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness.compute import ComputePlane  # noqa: E402

ROOT = Path("/tmp/warkah-compute-test")


def _bwrap() -> bool:
    return shutil.which("bwrap") is not None


def test_status_shape():
    st = ComputePlane(ROOT).status()
    assert st["backends"] == ["local", "ssh"]
    assert "compute" in st and "reason" in st


def test_create_local_and_lifecycle():
    if not _bwrap():
        return
    shutil.rmtree(ROOT, ignore_errors=True)
    cp = ComputePlane(ROOT)
    r = cp.sandbox_create()
    assert r["ok"] and r["backend"] == "local", r
    lease = r["lease"]
    # command runs inside the box
    out = cp.command_run(lease, "echo COMPUTE-OK")
    assert out["ok"] and "COMPUTE-OK" in out["stdout"], out
    # file edit + read roundtrip, contained in work
    w = cp.file_edit(lease, "notes/report.md", "# proof\n")
    assert w["ok"], w
    rd = cp.file_read(lease, "notes/report.md")
    assert "# proof" in rd["content"]
    # preview artifact
    pv = cp.preview_create(lease, "<h1>preview</h1>")
    assert pv["ok"] and pv["path"].endswith("preview.html")
    d = cp.destroy(lease)
    assert d["ok"]
    assert cp.command_run(lease, "echo x")["error"].startswith("unknown lease")


def test_file_edit_blocks_escape():
    if not _bwrap():
        return
    shutil.rmtree(ROOT, ignore_errors=True)
    cp = ComputePlane(ROOT)
    r = cp.sandbox_create("esc")
    lease = r["lease"]
    bad = cp.file_edit(lease, "../../etc/pwned", "x")
    assert "escapes sandbox" in bad.get("error", ""), bad
    abs_path = cp.file_edit(lease, "/tmp/escape-test", "x")
    assert "escapes sandbox" in abs_path.get("error", ""), abs_path
    rd = cp.file_read(lease, "../../../etc/passwd")
    assert "escapes sandbox" in rd.get("error", ""), rd
    cp.destroy(lease)


def test_ssh_backend_shape():
    cp = ComputePlane(ROOT)
    r = cp.sandbox_create("vps1", backend="ssh", host="203.0.113.10", user="ops")
    assert r["ok"] and r["host"] == "ops@203.0.113.10", r
    # no host -> error
    bad = cp.sandbox_create("vps2", backend="ssh")
    assert "error" in bad
    bad2 = cp.sandbox_create("x", backend="kubernetes")
    assert "error" in bad2


def test_unknown_lease_errors():
    cp = ComputePlane(ROOT)
    assert "unknown lease" in cp.command_run("nope", "echo x")["error"]
    assert "unknown lease" in cp.file_edit("nope", "f", "x")["error"]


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
