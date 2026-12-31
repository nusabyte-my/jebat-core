"""Workbench + background jobs surfaces (T9/T10)."""

from __future__ import annotations

import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jebat.services.webui import webui_server as webui


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("JEBAT_API_KEY", "")
    monkeypatch.setenv("JEBAT_WORKBENCH_HOME", str(tmp_path / "wb"))
    monkeypatch.setattr(webui, "_data_path", lambda name: tmp_path / name)
    app = FastAPI()
    app.include_router(webui.webui_router)
    return TestClient(app)


def test_workbench_overview_reads_cli_records(client, tmp_path):
    wb = tmp_path / "wb"
    runs = wb / "runs"
    runs.mkdir(parents=True)
    (runs / "run-1.json").write_text(json.dumps({"run_id": "run-1", "status": "running", "objective": "x"}))
    payload = client.get("/webui/api/workbench").json()
    assert payload["runs"][0]["run_id"] == "run-1"


def test_jobs_list_and_start_and_stop(client, tmp_path):
    started = client.post("/webui/api/jobs", json={"command": "printf hello"})
    assert started.status_code == 200
    job_id = started.json()["id"]
    for _ in range(50):
        out = client.get(f"/webui/api/jobs/{job_id}/output").json()["output"]
        if "hello" in out:
            break
        time.sleep(0.05)
    assert "hello" in out
    listing = client.get("/webui/api/jobs").json()["jobs"]
    assert any(j["id"] == job_id for j in listing)
    assert client.post(f"/webui/api/jobs/{job_id}/stop").status_code == 200


def test_job_requires_command(client):
    assert client.post("/webui/api/jobs", json={"command": ""}).status_code == 400


def test_unknown_job_is_404(client):
    assert client.get("/webui/api/jobs/nope/output").status_code == 404
