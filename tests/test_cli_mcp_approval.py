"""MCP approval gating: a server opts in, the call waits for consent.

The bridge was tested, but not the gate itself: `require_approval: true`
in the server config must force a confirmation, a "no" must block the
call, and the session-wide "always" must skip later prompts. The
prompt is stubbed here, so nothing reads stdin.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import mcp_bridge, tools  # noqa: E402


def _config(require: bool):
    root = Path(tempfile.mkdtemp(prefix="mcp-gate-"))
    path = root / "config.yaml"
    path.write_text(
        "mcp:\n  servers:\n    demo:\n      command: [echo, hi]\n"
        f"      require_approval: {'true' if require else 'false'}\n"
    )
    return path


def _with_env(path, fn):
    import os
    old = os.environ.get("JEBAT_MCP_CONFIG")
    os.environ["JEBAT_MCP_CONFIG"] = str(path)
    try:
        return fn()
    finally:
        if old is None:
            os.environ.pop("JEBAT_MCP_CONFIG", None)
        else:
            os.environ["JEBAT_MCP_CONFIG"] = old


def test_server_requires_approval_reads_config():
    assert _with_env(_config(True), lambda: mcp_bridge.server_requires_approval("demo")) is True
    assert _with_env(_config(False), lambda: mcp_bridge.server_requires_approval("demo")) is False
    assert _with_env(_config(True), lambda: mcp_bridge.server_requires_approval("missing")) is False


def test_approval_gate_blocks_on_no():
    seen = []

    def fake_prompt(tool, preview):
        seen.append((tool, preview))
        return "no"

    original_prompt = tools.prompt_tool_approval
    original_handler = tools.HANDLERS.get("mcp_call")
    tools.prompt_tool_approval = fake_prompt
    tools.HANDLERS["mcp_call"] = lambda args: "CALLED"
    tools._ALWAYS_APPROVED.discard("mcp_call")
    try:
        _with_env(_config(True), lambda: None)
        import os
        os.environ["JEBAT_MCP_CONFIG"] = str(_config(True))
        out = tools.execute_tool("mcp_call", {"server": "demo", "tool": "t", "arguments": {}})
        assert out == "MCP call blocked by user (server requires approval)", out
        assert seen and seen[0][0] == "mcp_call"
    finally:
        tools.prompt_tool_approval = original_prompt
        if original_handler is not None:
            tools.HANDLERS["mcp_call"] = original_handler
        tools._ALWAYS_APPROVED.discard("mcp_call")
        import os
        os.environ.pop("JEBAT_MCP_CONFIG", None)


def test_always_approval_skips_the_prompt():
    calls = []

    def counting_prompt(tool, preview):
        calls.append(tool)
        return "always"

    original_prompt = tools.prompt_tool_approval
    original_handler = tools.HANDLERS.get("mcp_call")
    tools.prompt_tool_approval = counting_prompt
    tools.HANDLERS["mcp_call"] = lambda args: "CALLED"
    tools._ALWAYS_APPROVED.discard("mcp_call")
    import os
    os.environ["JEBAT_MCP_CONFIG"] = str(_config(True))
    try:
        assert tools.execute_tool("mcp_call", {"server": "demo", "tool": "t", "arguments": {}}) == "CALLED"
        assert tools.execute_tool("mcp_call", {"server": "demo", "tool": "t2", "arguments": {}}) == "CALLED"
        assert calls == ["mcp_call"], "always-approval must prompt only once"
    finally:
        tools.prompt_tool_approval = original_prompt
        if original_handler is not None:
            tools.HANDLERS["mcp_call"] = original_handler
        tools._ALWAYS_APPROVED.discard("mcp_call")
        os.environ.pop("JEBAT_MCP_CONFIG", None)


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
