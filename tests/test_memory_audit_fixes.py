"""Regression tests for the memory-layer audit fixes.

Each test pins one failure that was found by probing the real code:
cross-process write loss, an unbounded legacy layer, unsaved retrieval
reinforcement, a racy dream counter, a non-deduping sync store, and
retrieve() returning more than the limit.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import textwrap

import pytest

from jebat.features.memory import EnhancedMemorySystem, MemoryType

pytestmark = pytest.mark.unit


@pytest.fixture
def mem_sys(tmp_path):
    return EnhancedMemorySystem(storage_path=tmp_path)


def test_cross_process_writers_all_survive(tmp_path):
    # 6 processes, each loading the store before any saves: without the file
    # lock only one write survived.
    script = textwrap.dedent(f"""
        import asyncio, sys
        from pathlib import Path
        import jebat.features.memory as M
        em = M.EnhancedMemorySystem(storage_path=Path({str(tmp_path)!r}))
        asyncio.run(em.encode(sys.argv[1], memory_type=M.MemoryType.SEMANTIC))
    """)
    procs = [subprocess.Popen([sys.executable, "-c", script, f"writer {i} fact"]) for i in range(6)]
    assert [p.wait() for p in procs] == [0] * 6
    contents = {t.content for t in EnhancedMemorySystem(storage_path=tmp_path).traces.values()}
    assert sum(1 for c in contents if c.startswith("writer")) == 6


def test_retrieval_reinforcement_is_persisted(mem_sys, tmp_path):
    asyncio.run(mem_sys.encode("reinforce me", memory_type=MemoryType.SEMANTIC))
    before = next(iter(mem_sys.traces.values())).access_count
    asyncio.run(mem_sys.retrieve("reinforce me"))
    reloaded = EnhancedMemorySystem(storage_path=tmp_path)
    assert next(iter(reloaded.traces.values())).access_count > before


def test_retrieve_returns_exactly_the_limit(mem_sys):
    for i in range(6):
        asyncio.run(mem_sys.encode(f"common word {i}", memory_type=MemoryType.SEMANTIC))
    assert len(asyncio.run(mem_sys.retrieve("common word", limit=2))) == 2


def test_sync_store_dedups(mem_sys):
    first = mem_sys.store("same fact")
    second = mem_sys.store("same fact")
    assert first.trace_id == second.trace_id
    assert len(mem_sys.traces) == 1


def test_legacy_layer_is_bounded():
    from jebat.core.memory.layers import MemoryLayer
    from jebat.core.memory.manager import MemoryManager

    manager = MemoryManager(config={"legacy_layer_capacity": 10})
    for i in range(25):
        asyncio.run(manager.store(f"fact {i}"))
    assert len(manager.memories[MemoryLayer.M1_EPISODIC]) == 10


def test_dream_counter_loses_no_increments(tmp_path):
    state = tmp_path / "dream-state.json"
    script = textwrap.dedent(f"""
        from pathlib import Path
        import time
        import jebat.features.memory as M
        from jebat.features.memory import automimpi
        automimpi.DREAM_STATE_FILE = Path({str(state)!r})
        with M.EnhancedMemorySystem._process_file_lock(automimpi.DREAM_STATE_FILE):
            n = automimpi.load_dream_state()["dream_count"]
            time.sleep(0.2)
            automimpi.save_dream_state({{"dream_count": n + 1}})
    """)
    procs = [subprocess.Popen([sys.executable, "-c", script]) for _ in range(4)]
    assert [p.wait() for p in procs] == [0] * 4
    assert json.loads(state.read_text())["dream_count"] == 4
