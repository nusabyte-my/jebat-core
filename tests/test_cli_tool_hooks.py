"""Extension hooks wrap every tool call exactly once.

Hooks used to reach only tools routed through the shared registry, so an
extension could not intercept the built-ins the main agent loop runs
(write_file, terminal). These tests drive the module-level executor.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import extensions as ext  # noqa: E402
from jebat_cli_new import jebat as J  # noqa: E402


def _with_hooks(before, after, fn):
    ext._BEFORE.append(before)
    ext._AFTER.append(after)
    try:
        return fn()
    finally:
        ext._BEFORE.remove(before)
        ext._AFTER.remove(after)


def test_hooks_see_builtin_write_file():
    seen = []
    work = Path(tempfile.mkdtemp(prefix="hook-test-"))
    target = work / "x.txt"

    def before(name, args):
        seen.append(("before", name))
        return args

    def after(name, args, result):
        seen.append(("after", name))
        return result

    _with_hooks(before, after, lambda: J.execute_tool(
        "write_file", {"path": str(target), "content": "hi"}, yolo=True))
    assert seen == [("before", "write_file"), ("after", "write_file")], seen


def test_hook_can_rewrite_args_and_result():
    work = Path(tempfile.mkdtemp(prefix="hook-test-"))
    target = work / "y.txt"

    def before(name, args):
        if name == "write_file":
            return {**args, "content": "rewritten by hook"}
        return args

    def after(name, args, result):
        return result + " [tagged]" if name == "write_file" else result

    out = _with_hooks(before, after, lambda: J.execute_tool(
        "write_file", {"path": str(target), "content": "original"}, yolo=True))
    assert target.read_text() == "rewritten by hook"
    assert out.endswith("[tagged]")


def test_hooks_are_not_double_applied():
    calls = []
    work = Path(tempfile.mkdtemp(prefix="hook-test-"))
    target = work / "z.txt"

    def after(name, args, result):
        calls.append(name)
        return result

    _with_hooks(lambda n, a: a, after, lambda: J.execute_tool(
        "write_file", {"path": str(target), "content": "x"}, yolo=True))
    assert calls == ["write_file"], f"hook ran {len(calls)} times, expected 1"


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
