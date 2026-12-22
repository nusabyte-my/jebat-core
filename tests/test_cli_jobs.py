"""Background jobs: a long command runs detached and is read later.

A blocking terminal call freezes the turn. job_start returns an id,
job_output reads the captured log, job_stop kills the process group.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat_cli_new import jobs, tools  # noqa: E402


def _wait_done(job_id, timeout=10):
    job = jobs._JOBS[job_id]
    end = time.time() + timeout
    while job.proc.poll() is None and time.time() < end:
        time.sleep(0.02)


def test_job_start_output_and_list():
    out = tools.execute_tool("job_start", {"command": "echo hello-from-job"})
    assert "Started job-" in out, out
    job_id = out.split()[1].rstrip(":")
    _wait_done(job_id)
    text = tools.execute_tool("job_output", {"id": job_id})
    assert "hello-from-job" in text
    assert "done" in text or "exited(0)" in text
    listing = tools.execute_tool("job_list", {})
    assert job_id in listing


def test_job_stop_kills_a_sleeper():
    out = tools.execute_tool("job_start", {"command": "sleep 60"})
    job_id = out.split()[1].rstrip(":")
    stopped = tools.execute_tool("job_stop", {"id": job_id})
    assert "stopped" in stopped, stopped
    assert jobs._JOBS[job_id].proc.poll() is not None


def test_unknown_job_is_reported():
    assert "No such job" in tools.execute_tool("job_output", {"id": "job-nope"})
    assert "No running job" in tools.execute_tool("job_stop", {"id": "job-nope"})


def test_job_tools_are_registered():
    names = {d["name"] for d in tools.TOOL_DEFINITIONS}
    assert {"job_start", "job_output", "job_stop", "job_list"} <= names
    assert {"job_start", "job_output", "job_stop", "job_list"} <= set(tools.HANDLERS)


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
