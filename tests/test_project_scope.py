"""Regression tests for per-call project scoping.

The IDE talks to one long-lived streamable-http JEBAT server, and that server is
launched from D:\\Jebat. `Path.cwd()` therefore names the hub, not the caller's
workspace, so every memory written through HTTP was tagged `project:Jebat`.
These tests pin the fix: the caller's `project_root` decides the scope, and cwd
is only the fallback for stdio clients.
"""

from pathlib import Path

import pytest

from jebat.features.memory import EnhancedMemorySystem
from jebat.tools import automimpi_tools

pytestmark = pytest.mark.unit


@pytest.fixture
def scoped_store(tmp_path, monkeypatch):
    """A memory store whose "server cwd" is deliberately not the workspace."""
    enhanced = EnhancedMemorySystem(storage_path=tmp_path / "store")
    monkeypatch.setattr(automimpi_tools, "_memory", enhanced)

    server_cwd = tmp_path / "JebatHub"
    server_cwd.mkdir()
    monkeypatch.chdir(server_cwd)

    workspace = tmp_path / "CetakTshirt"
    workspace.mkdir()
    return enhanced, workspace


@pytest.mark.asyncio
async def test_remember_scopes_to_caller_workspace(scoped_store):
    _, workspace = scoped_store

    stored = await automimpi_tools.project_remember(
        "deploy with pm2 restart cetaktshirt",
        category="command",
        importance=0.8,
        project_root=str(workspace),
    )

    assert stored["project"] == "CetakTshirt"
    assert stored["project_root"] == str(workspace.resolve())

    scoped = await automimpi_tools.project_recall(project_root=str(workspace))
    assert scoped["count"] == 1
    assert scoped["project"] == "CetakTshirt"
    assert "pm2 restart" in scoped["facts"][0]["content"]

    # The server's own cwd must not see the caller's fact.
    hub = await automimpi_tools.project_recall()
    assert hub["project"] == "JebatHub"
    assert hub["count"] == 0


@pytest.mark.asyncio
async def test_explicit_project_name_overrides_directory_name(tmp_path, monkeypatch):
    enhanced = EnhancedMemorySystem(storage_path=tmp_path / "store")
    monkeypatch.setattr(automimpi_tools, "_memory", enhanced)
    hub = tmp_path / "JebatHub"
    hub.mkdir()
    monkeypatch.chdir(hub)
    repo = tmp_path / "repo"
    repo.mkdir()

    await automimpi_tools.project_remember(
        "brand locked to Cetaktshirt",
        project="CetakTshirt",
        project_root=str(repo),
    )

    by_name = await automimpi_tools.project_recall(project="CetakTshirt", project_root=str(repo))
    assert by_name["count"] == 1

    by_directory = await automimpi_tools.project_recall(project_root=str(repo))
    assert by_directory["project"] == "repo"
    assert by_directory["count"] == 0


@pytest.mark.asyncio
async def test_scopes_do_not_leak_between_workspaces(tmp_path, monkeypatch):
    enhanced = EnhancedMemorySystem(storage_path=tmp_path / "store")
    monkeypatch.setattr(automimpi_tools, "_memory", enhanced)
    hub = tmp_path / "JebatHub"
    hub.mkdir()
    monkeypatch.chdir(hub)
    alpha = tmp_path / "Alpha"
    beta = tmp_path / "Beta"
    alpha.mkdir()
    beta.mkdir()

    await automimpi_tools.project_remember("alpha only fact", project_root=str(alpha))

    assert (await automimpi_tools.project_recall(project_root=str(alpha)))["count"] == 1
    assert (await automimpi_tools.project_recall(project_root=str(beta)))["count"] == 0


@pytest.mark.asyncio
async def test_recall_returns_scoped_root(scoped_store):
    _, workspace = scoped_store

    result = await automimpi_tools.project_recall(project_root=str(workspace))

    assert result["project_root"] == str(workspace.resolve())
    assert Path(result["project_root"]).name == result["project"]
