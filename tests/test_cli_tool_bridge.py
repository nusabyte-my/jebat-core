"""Contracts for exposing the shared JEBAT tool registry to the CLI agent."""

import subprocess
import sys

import pytest


@pytest.mark.unit
def test_cli_tool_definitions_include_shared_registry_tools() -> None:
    """Given the canonical CLI tools, shared registry tools are discoverable."""
    from jebat_cli_new.tools import TOOL_DEFINITIONS

    names = {definition["name"] for definition in TOOL_DEFINITIONS}

    assert {"file_read", "memory_search", "browser_snapshot"} <= names


def test_empty_shell_exec_does_not_prompt_or_run(monkeypatch):
    from jebat_cli_new import safety
    from jebat_cli_new.tool_bridge import execute_shared_tool, shared_tool_definitions
    monkeypatch.setattr(safety, 'CONFIRM_HOOK', lambda *_: pytest.fail('empty command requested approval'))
    shell = next(tool for tool in shared_tool_definitions() if tool['name'] == 'shell_exec')
    assert 'command' in shell['parameters']['required']
    assert 'nonempty command' in execute_shared_tool('shell_exec', {}, yolo=False)


@pytest.mark.unit
def test_tool_registry_bootstrap_is_silent_for_machine_consumers() -> None:
    """Given a clean interpreter, loading shared tools writes no protocol noise."""
    completed = subprocess.run(
        [sys.executable, "-c", "from jebat_cli_new.tool_bridge import shared_tool_definitions; shared_tool_definitions()"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert completed.returncode == 0
    assert completed.stdout == ""
