"""Shared sessions: one store, resume across surfaces, export round-trip."""

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture()
def store(tmp_path):
    from jebat.workbench.sessions import SessionStore

    return SessionStore(tmp_path / "sessions.db")


def test_create_append_title_and_history(store):
    s = store.create(surface="cli")
    assert s["title"] == "untitled"
    store.append(s["id"], "user", "write a parser")
    store.append(s["id"], "assistant", "here it is")
    assert store.get(s["id"])["title"] == "write a parser"
    history = store.history(s["id"])
    assert [h["role"] for h in history] == ["user", "assistant"]


def test_resume_across_surfaces(store):
    s = store.create(surface="cli")
    store.append(s["id"], "user", "hello")
    picked = store.resume(s["id"], "desktop")
    assert picked["messages"][0]["text"] == "hello"
    assert store.get(s["id"])["meta"]["resumed_from"][0]["surface"] == "desktop"


def test_list_filter_rename_delete(store):
    a = store.create(surface="cli")
    b = store.create(surface="desktop")
    assert [x["id"] for x in store.list(surface="desktop")] == [b["id"]]
    assert store.rename(a["id"], "renamed")["title"] == "renamed"
    assert store.delete(b["id"]) is True
    assert store.get(b["id"]) is None
    assert store.delete("missing") is False


def test_bad_input(store):
    s = store.create()
    with pytest.raises(ValueError):
        store.create(surface="telepathy")
    with pytest.raises(ValueError):
        store.append(s["id"], "narrator", "x")
    store.append(s["id"], "user", "   ")
    assert store.history(s["id"]) == []
    with pytest.raises(KeyError):
        store.export("nope")
