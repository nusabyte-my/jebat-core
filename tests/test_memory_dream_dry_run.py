"""`jebat learning dream --dry-run`: the report without the side effects."""

import asyncio
import json

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture()
def tools(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    workspace = tmp_path / "ws"
    workspace.mkdir()
    import jebat.tools.automimpi_tools as m
    from jebat.features.memory import create_self_learning_memory

    memory = asyncio.run(create_self_learning_memory(storage_path=tmp_path / "memory"))
    monkeypatch.setattr(m, "_memory", memory)
    monkeypatch.setattr(m, "_automimpi", None)
    monkeypatch.setattr(m, "_selflearn", None)
    return m, memory, workspace


async def _seed(memory, project):
    await memory.remember("Learned nmap port scanning", tags={"network", "scanning", f"project:{project}"})
    await memory.remember("SQL injection via login form", tags={"web", "sqli", f"project:{project}"})


def test_dry_run_reports_without_mutating(tools):
    m, memory, workspace = tools
    asyncio.run(_seed(memory, workspace.name))

    before_traces = json.dumps({k: v.content for k, v in memory.traces.items()}, sort_keys=True)
    before_strength = {k: v.strength for k, v in memory.traces.items()}
    before_patterns = len(memory.extracted_patterns)
    before_dreams = m._get_automimpi().dream_count

    out = asyncio.run(m.mimpi_dream(force=True, project_root=str(workspace), dry_run=True))

    assert out["dry_run"] is True
    assert out["status"] in ("ok", "skipped")
    assert isinstance(out["would_prune"], list)
    assert out["memories_processed"] >= 2
    assert "kb_record_id" not in out
    assert json.dumps({k: v.content for k, v in memory.traces.items()}, sort_keys=True) == before_traces
    assert {k: v.strength for k, v in memory.traces.items()} == before_strength
    assert len(memory.extracted_patterns) == before_patterns
    assert m._get_automimpi().dream_count == before_dreams


def test_dry_run_honours_the_interval_without_force(tools):
    m, memory, workspace = tools
    asyncio.run(_seed(memory, workspace.name))
    engine = m._get_automimpi()
    from datetime import datetime, timezone
    engine._last_scope_dream[(workspace.name, str(workspace))] = datetime.now(timezone.utc)

    out = asyncio.run(m.mimpi_dream(project_root=str(workspace), dry_run=True))

    assert out["status"] == "skipped"
    assert "interval" in out["reason"]
