"""Staged command approval and dangerous-operation detection.

safety.py gates every shell command and file write the agent makes, and
had no direct tests. These pin the classification, the per-session stage
memory, and the dangerous-pattern checks.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import safety  # noqa: E402


def test_dangerous_commands_detected():
    for cmd in ("rm -rf /", "mkfs.ext4 /dev/sda", "dd if=/dev/zero of=/dev/sda",
                "shutdown now", "reboot"):
        dangerous, reason = safety.is_dangerous_command(cmd)
        assert dangerous, f"{cmd!r} should be dangerous"
        assert reason


def test_ordinary_commands_are_not_dangerous():
    for cmd in ("ls -la", "pytest tests/test_safety.py", "git status"):
        assert not safety.is_dangerous_command(cmd)[0], cmd


def test_dangerous_files_detected():
    assert safety.is_dangerous_file("/etc/passwd")[0]
    assert safety.is_dangerous_file("/etc/sudoers")[0]
    assert not safety.is_dangerous_file("src/app.py")[0]


def test_stage_classification():
    assert safety.classify_command_action("ls -la") == "read"
    assert safety.classify_command_action("git status") == "read"
    assert safety.classify_command_action("curl https://x") == "execute"
    assert safety.classify_command_action("pip install requests") == "execute"
    assert safety.classify_command_action("git commit -m x") == "write"
    # unknown commands are conservatively a write (one prompt per session)
    assert safety.classify_command_action("frobnicate the widget") == "write"


def test_stage_approval_is_remembered_per_session(monkeypatch):
    safety._STAGE_APPROVED.clear()
    try:
        assert not safety._stage_approved("write")
        safety._remember_stage("write", "git commit -m x")
        assert safety._stage_approved("write")
        # read never needs a prompt
        assert safety._stage_approved("read")
        # the execute stage is independent
        assert not safety._stage_approved("execute")
    finally:
        safety._STAGE_APPROVED.clear()


def test_confirm_hook_overrides_stdin(monkeypatch):
    """A host-supplied hook is authoritative: stdin is never read."""
    def no_stdin(*a):
        raise AssertionError("input() must not be called when a hook is set")

    monkeypatch.setattr("builtins.input", no_stdin)
    monkeypatch.setattr(safety, "CONFIRM_HOOK", lambda action, details: True)
    try:
        assert safety.confirm_action("do it") is True
    finally:
        safety.CONFIRM_HOOK = None


def test_confirm_hook_denial_fails_closed(monkeypatch):
    monkeypatch.setattr(safety, "CONFIRM_HOOK", lambda action, details: False)
    try:
        assert safety.confirm_action("do it") is False
    finally:
        safety.CONFIRM_HOOK = None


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
