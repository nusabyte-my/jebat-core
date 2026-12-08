"""The sandbox RPC surface: the compute plane is reachable from the runtime.

The app's /vm goes through this method, so the surface is pinned here rather
than only exercised by hand.
"""

from __future__ import annotations

import argparse

import pytest

from jebat_cli_new.rpc import RPCServer


def _server() -> RPCServer:
    return RPCServer(argparse.Namespace())


def test_sandbox_status_reports_the_compute_plane() -> None:
    out = _server().sandbox({"action": "status"})
    assert set(out) >= {"compute", "backends", "leases"}
    assert {"local", "ssh"} <= set(out["backends"])


def test_sandbox_unknown_action_is_a_value_error() -> None:
    # The dispatcher turns ValueError into JSON-RPC -32602 (invalid params).
    with pytest.raises(ValueError, match="unknown sandbox action"):
        _server().sandbox({"action": "nope"})


def test_sandbox_run_needs_a_lease_and_a_command() -> None:
    with pytest.raises(ValueError, match="lease and command"):
        _server().sandbox({"action": "run", "lease": "x"})
    with pytest.raises(ValueError, match="lease and command"):
        _server().sandbox({"action": "run", "command": "echo hi"})


def test_approval_payload_names_the_agent(monkeypatch) -> None:
    """The desktop can only judge an approval per agent if the request says which."""
    import threading
    import time

    import jebat_cli_new.rpc as rpc_mod

    srv = RPCServer(argparse.Namespace(yolo=False))
    srv._prompt_agent = "researcher"
    sent: dict = {}
    monkeypatch.setattr(rpc_mod, "_emit", lambda msg: sent.update(msg))
    verdict: dict = {}

    t = threading.Thread(target=lambda: verdict.update(ok=srv._request_approval("terminal", "make test")))
    t.start()
    while srv._approval_pending is None:
        time.sleep(0.005)
    srv._approval_pending["approved"] = True
    srv._approval_pending["event"].set()
    t.join(timeout=5)

    assert verdict["ok"] is True
    assert sent["params"] == {"action": "terminal", "details": "make test", "agent": "researcher"}
