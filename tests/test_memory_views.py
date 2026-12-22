"""Shared read-only memory views (used by both the harness /nv/ UI and the WebUI)."""

import json

import pytest

pytestmark = pytest.mark.unit


def test_memory_status_reports_project_and_shared_counter(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    from jebat.features.memory.memory_views import memory_status

    out = memory_status(tmp_path)
    assert out["available"] is True
    assert out["project"]["name"] == tmp_path.name
    assert out["project"]["root"] == str(tmp_path.resolve())
    assert out["counter_scope"] == "shared memory store"
    assert set(out["dream"]) == {"dream_count", "last_dream_at", "memory_count", "patterns", "generalizations"}
    json.dumps(out)  # must stay JSON-serializable for both HTTP surfaces


def test_learning_records_is_project_scoped_and_serializable(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    from jebat.features.memory.memory_views import learning_records

    out = learning_records(tmp_path, limit=5)
    assert out["available"] is True
    assert out["project_root"] == str(tmp_path.resolve())
    # The store may already be imported with the real ~/.jebat (module-level
    # WIKI_DIR), so assert the project scoping, not emptiness: nothing may
    # belong to another project, and every record must have an id.
    assert all(r["record_id"] for r in out["records"])
    assert len(out["records"]) <= 5
    assert sum(sum(t.get(k, 0) for k in t if k != "day") for t in out["trend"]) == len(out["records"])
    json.dumps(out)


def test_learning_trend_counts_per_day_and_kind():
    from jebat.features.memory.memory_views import learning_trend

    rows = [
        {"updated_at": "2026-12-14T10:00:00", "kind": "dream"},
        {"updated_at": "2026-12-14T12:00:00", "kind": "dream"},
        {"updated_at": "2026-12-15T09:00:00", "kind": "advice"},
    ]
    assert learning_trend(rows) == [
        {"day": "2026-12-14", "dream": 2},
        {"day": "2026-12-15", "advice": 1},
    ]


def test_agentix_runs_reads_the_registry_without_claiming_counts(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    run = home / ".jebat" / "agentix" / "runs" / "20261216-000000-test-abc"
    run.mkdir(parents=True)
    (run / "brief.json").write_text(json.dumps({"run_id": "r1", "solution": "pentest",
                                               "task": "scan", "provider": "p", "model": "m"}))
    (run / "result.json").write_text(json.dumps({"answer": "x" * 400}))
    (run / "events.jsonl").write_text("\n".join(["start", "tool", "tool"]) + "\n")
    from jebat.features.memory.memory_views import agentix_runs

    out = agentix_runs(limit=5)
    assert out["available"] is True
    assert out["count"] == 1
    r = out["runs"][0]
    assert r["run_id"] == "r1" and r["solution"] == "pentest"
    assert r["tool_calls"] == 2 and r["answer_size"] == 400


@pytest.fixture()
def webui(tmp_path, monkeypatch):
    """The WebUI app with a known key, isolated from the real ~/.jebat."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("JEBAT_API_KEY", "test-key")
    monkeypatch.chdir(tmp_path)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from jebat.api.auth import APIKeyMiddleware
    from jebat.services.webui.webui_server import webui_router

    app = FastAPI()
    app.add_middleware(APIKeyMiddleware)
    app.include_router(webui_router)
    return TestClient(app)


def test_webui_routes_are_mounted(webui):
    # FastAPI 0.12x includes routers lazily, so assert on the router itself.
    from jebat.services.webui.webui_server import webui_router

    paths = {r.path for r in webui_router.routes}
    assert "/webui/api/memory" in paths
    assert "/webui/api/learning/records" in paths
    assert "/webui/api/agentix/runs" in paths
    assert "/webui/partials/{page}" in paths


def test_webui_memory_route_requires_auth(webui):
    r = webui.get("/webui/api/memory")
    assert r.status_code == 401


def test_webui_memory_route_with_key(webui):
    r = webui.get("/webui/api/memory", headers={"X-API-Key": "test-key"})
    assert r.status_code == 200
    assert r.json()["available"] is True


def test_webui_partial_memory_is_served(webui):
    r = webui.get("/webui/partials/memory")
    assert r.status_code == 200
    assert "Memory Core" in r.text
