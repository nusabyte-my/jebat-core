"""Cross-platform project roots remain isolated and retain legacy learning."""

import os

import pytest

from jebat.features.memory import AutoMimpi, EnhancedMemorySystem
from jebat.features.wiki.wiki_core import WikiStore
from jebat.tools import automimpi_tools

pytestmark = pytest.mark.skipif(os.name == "nt", reason="exercise a Linux server receiving Windows paths")


@pytest.mark.asyncio
async def test_foreign_root_recalls_legacy_and_new_memories_without_leaking(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(automimpi_tools, "_memory", EnhancedMemorySystem(storage_path=tmp_path / "memory-store"))
    root = "E:/AI-Dev/nusabyte-project/Erawan-QSys"
    legacy = str(tmp_path / root)
    await automimpi_tools.project_remember("legacy fact", project="Erawan-QSys", project_root=legacy)
    saved = await automimpi_tools.project_remember("new fact", project_root=root)
    assert saved["project_root"] == root
    assert saved["project"] == "Erawan-QSys"
    result = await automimpi_tools.project_recall(project_root=root)
    assert {f["content"] for f in result["facts"]} == {"legacy fact", "new fact"}
    assert (await automimpi_tools.project_recall(project_root="F:/other/Erawan-QSys"))["count"] == 0
    assert automimpi_tools._mirror_dream_state_to_workspace(root) is None
    assert not (tmp_path / root).exists()


@pytest.mark.asyncio
async def test_session_and_failure_use_foreign_scope(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    memory = EnhancedMemorySystem(storage_path=tmp_path / "store")
    engine = AutoMimpi(memory)
    monkeypatch.setattr(automimpi_tools, "_automimpi", engine)
    root = "E:/AI-Dev/nusabyte-project/Erawan-QSys"
    session = await automimpi_tools.session_learning_commit("fixed", project_root=root)
    failure = await automimpi_tools.mimpi_record_failure("sample", "failed", project_root=root)
    assert session["project"] == "Erawan-QSys"
    assert memory.traces[session["memory_ids"][0]].context["project_root"] == root
    assert memory.traces[failure["memory_id"]].context["project_root"] == root
    assert not (tmp_path / root).exists()


def test_foreign_kb_scope_reads_legacy_records_and_feedback(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = WikiStore(tmp_path / "wiki")
    root = "E:/AI-Dev/nusabyte-project/Erawan-QSys"
    legacy = str(tmp_path / root)
    record = store.record_learning(legacy, "advice", "same", "Review", "review scope", {}, [])
    store.learning_feedback(legacy, record, "helpful", "verified")
    assert store.record_learning(root, "advice", "same", "Review", "review scope", {}, []) == record
    assert store.search_learning(root, "scope", "advice")["records"][0]["record_id"] == record
    assert store.learning_status(root)["records_by_kind"] == {"advice": 1}
    assert store.learning_status(root)["feedback_counts"] == {"helpful": 1}
    assert store.advice_feedback(root)["by_record"][record] == "helpful"
    assert store.learning_status("F:/other/Erawan-QSys")["records_by_kind"] == {}
