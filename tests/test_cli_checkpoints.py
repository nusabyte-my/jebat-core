"""Session checkpoints: file writes are snapshotted and restorable.

The CLI overwrote files in place with no backup, so a bad agent edit was
unrecoverable. These tests pin capture-once, restore, create/delete
handling, and the /rollback "consumed" semantics.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jebat as J  # noqa: E402
from jebat_cli_new.checkpoints import CheckpointManager, list_checkpoints  # noqa: E402


def _root():
    return Path(tempfile.mkdtemp(prefix="ckpt-test-"))


def test_capture_once_and_restore():
    root, work = _root(), _root()
    f = work / "a.txt"
    f.write_text("original")
    mgr = CheckpointManager(root, "s1")
    assert mgr.capture(f) is True
    assert mgr.capture(f) is False, "second capture of the same path must be a no-op"
    f.write_text("mutated")
    out = mgr.rollback()
    assert out["restored"] == 1
    assert f.read_text() == "original"


def test_rollback_deletes_created_file():
    root, work = _root(), _root()
    created = work / "new.txt"
    mgr = CheckpointManager(root, "s1")
    mgr.capture(created)  # did not exist yet
    created.write_text("agent output")
    mgr.rollback()
    assert not created.exists(), "a file the edit created must be removed on rollback"


def test_rollback_is_consumed_stepwise():
    root, work = _root(), _root()
    f = work / "a.txt"
    f.write_text("v1")
    mgr = CheckpointManager(root, "s1")
    mgr.capture(f)
    mgr.commit()
    f.write_text("v2")
    mgr.capture(f)
    mgr.commit()
    f.write_text("v3")
    first = mgr.rollback()
    assert f.read_text() == "v2", first
    second = mgr.rollback()
    assert f.read_text() == "v1", second
    third = mgr.rollback()
    assert third.get("error"), "nothing left to roll back"


def test_named_rollback():
    root, work = _root(), _root()
    f = work / "a.txt"
    f.write_text("before")
    mgr = CheckpointManager(root, "s1")
    mgr.capture(f)
    sealed = mgr.commit()
    f.write_text("after")
    out = mgr.rollback(sealed.name)
    assert f.read_text() == "before"
    assert out["restored"] == 1


def test_execute_tool_write_is_checkpointed():
    """End-to-end: a write_file through the module-level executor is
    captured, so /rollback undoes an agent edit."""
    root, work = _root(), _root()
    target = work / "code.py"
    target.write_text("print('old')")
    J._CHECKPOINTER = CheckpointManager(root, "s1")
    try:
        out = J.execute_tool("write_file", {"path": str(target),
                                            "content": "print('new')"}, yolo=True)
        assert "Written" in out, out
        assert target.read_text() == "print('new')"
        J._CHECKPOINTER.rollback()
        assert target.read_text() == "print('old')"
    finally:
        J._CHECKPOINTER = None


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
