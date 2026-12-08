"""Wave 4: the signed scope record and the gate every active tool calls."""

import time

import pytest

from jebat.features.security import scope as sc

pytestmark = pytest.mark.unit


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "scopes_dir", lambda: tmp_path / "scopes")
    monkeypatch.setattr(sc, "SCOPE_KEY", tmp_path / "signing.key")
    return tmp_path


def test_signed_scope_is_stored_verified_and_covers_its_asset(home) -> None:
    s = sc.create_scope("https://jebat.online/docs", owner="Jack", methods=("passive", "active"), hours=1)
    assert s.asset == "jebat.online"
    loaded = sc.load_scope(s.id)
    assert loaded.digest() == s.digest()
    assert sc.require_scope("jebat.online", "active").id == s.id
    assert sc.require_scope("api.jebat.online", "passive").id == s.id  # a subdomain is covered


def test_the_gate_denies_by_default(home) -> None:
    with pytest.raises(sc.ScopeRefused, match="no signed scope"):
        sc.require_scope("example.com", "passive")
    s = sc.create_scope("jebat.online", owner="Jack", methods=("passive",), hours=1)
    with pytest.raises(sc.ScopeRefused, match="not covered"):
        sc.require_scope("other.test", "passive")
    with pytest.raises(sc.ScopeRefused, match="not allowed"):
        sc.require_scope("jebat.online", "active")
    with pytest.raises(sc.ScopeRefused, match="unknown method"):
        sc.require_scope("jebat.online", "warp")
    with pytest.raises(sc.ScopeRefused):
        sc.require_scope("jebat.online", "passive", scope_id="nope")


def test_an_edited_scope_is_refused(home) -> None:
    s = sc.create_scope("jebat.online", owner="Jack", hours=1)
    path = sc.scopes_dir() / f"{s.id}.json"
    text = path.read_text().replace('"jebat.online"', '"someone-else.test"', 1)
    path.write_text(text)
    with pytest.raises(sc.ScopeRefused, match="signature does not match"):
        sc.load_scope(s.id)


def test_expiry_and_exclusions(home) -> None:
    s = sc.create_scope("jebat.online", owner="Jack", hours=1, exclusions=("admin.jebat.online",))
    with pytest.raises(sc.ScopeRefused, match="excluded"):
        sc.require_scope("admin.jebat.online", "passive")
    loaded = sc.load_scope(s.id)
    why = loaded.covers("jebat.online", "passive", now=time.time() + 7200)
    assert "expired" in why
    why = loaded.covers("jebat.online", "passive", now=time.time() - 60)
    assert "not valid before" in why


def test_list_states_and_revoke(home) -> None:
    s = sc.create_scope("jebat.online", owner="Jack", hours=1)
    states = {row["id"]: row["state"] for row in sc.list_scopes()}
    assert states[s.id] == "open"
    assert sc.revoke_scope(s.id) is True
    assert sc.list_scopes() == []
    assert sc.revoke_scope(s.id) is False
    with pytest.raises(sc.ScopeRefused):
        sc.load_scope(s.id)


def test_a_pentest_tool_refuses_without_a_scope(home, monkeypatch) -> None:
    import asyncio

    from jebat.features.pentest import pentest_tools

    monkeypatch.setattr(pentest_tools, "_validate_scan_target", lambda target: None)
    out = asyncio.run(pentest_tools.pentest_scan("example.com"))
    assert out["status"] == "refused"
    assert "no signed scope" in out["error"]
    assert "harness sec scope new" in out["next"]


def test_a_pentest_tool_runs_inside_a_scope(home, monkeypatch) -> None:
    import asyncio

    from jebat.features.pentest import pentest_tools
    from jebat.features.pentest import pentest_core

    sc.create_scope("example.com", owner="Jack", methods=("passive",), hours=1)
    monkeypatch.setattr(pentest_tools, "_validate_scan_target", lambda target: None)

    class Engine:
        async def run_scan(self, target, scan_type="standard"):
            class R:
                def to_dict(self):
                    return {"target": target, "ok": True}
            return R()

    monkeypatch.setattr(pentest_core, "PentestEngine", Engine)
    out = asyncio.run(pentest_tools.pentest_scan("example.com"))
    assert out == {"target": "example.com", "ok": True}
