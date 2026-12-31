"""Contracts for `jebat pair` and `jebat service`.

Everything network- or host-related is monkeypatched: the tests assert the
argv the CLI would run and the URL/metadata it prints, never a live tailnet.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from jebat_cli_new import remote_command as rc


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(rc, "_home", lambda: tmp_path)
    monkeypatch.delenv("JEBAT_API_KEY", raising=False)
    return tmp_path


def _ok(args, **kwargs):
    return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")


def _fail(args, **kwargs):
    return subprocess.CompletedProcess(args=args, returncode=1, stdout="", stderr="boom")


def test_pair_help_has_no_side_effects(_home, capsys):
    assert rc.pair_command(["--help"]) == 0
    out = capsys.readouterr().out
    assert "--tailscale" in out and "--port" in out
    assert not (_home / ".jebat").exists()


def test_service_help_has_no_side_effects(_home, capsys):
    assert rc.service_command(["--help"]) == 0
    out = capsys.readouterr().out
    for verb in ("install", "start", "stop", "logs", "uninstall"):
        assert verb in out
    assert not (_home / ".config").exists()


def test_pair_local_prints_url_and_persists_key(_home, monkeypatch, capsys):
    monkeypatch.setattr(rc, "_health", lambda port: True)
    rc.pair_command(["--no-tailscale", "--port", "8787", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["url"].startswith("http://127.0.0.1:8787/webui/?pair=")
    assert payload["api_key_set"] is True
    assert "api_key" not in payload
    env = _home / ".jebat" / "webui.env"
    assert env.exists() and env.stat().st_mode & 0o777 == 0o600
    assert "JEBAT_API_KEY=" in env.read_text()
    state = _home / ".jebat" / "webui-pairing.json"
    assert state.exists() and state.stat().st_mode & 0o777 == 0o600


def test_pair_show_key_adds_key_to_json(_home, monkeypatch, capsys):
    monkeypatch.setattr(rc, "_health", lambda port: True)
    rc.pair_command(["--no-tailscale", "--show-key", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["api_key"]


def test_pair_missing_tailscale_returns_clear_error(_home, monkeypatch, capsys):
    monkeypatch.setattr(rc, "_which", lambda name: None if name == "tailscale" else f"/usr/bin/{name}")
    assert rc.pair_command(["--no-start"]) == 1
    err = capsys.readouterr().err
    assert "Install Tailscale" in err


def test_pair_tailscale_url_and_serve_argv(_home, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(rc, "_which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(rc, "_health", lambda port: True)

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:3] == ["tailscale", "status", "--json"]:
            return subprocess.CompletedProcess(cmd, 0,
                json.dumps({"Self": {"DNSName": "rog.tailnet.ts.net."}}), "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(rc, "_run", fake_run)
    rc.pair_command(["--tailscale", "--port", "8787", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["url"].startswith("https://rog.tailnet.ts.net/webui/?pair=")
    serve = [c for c in calls if c[:2] == ["tailscale", "serve"]]
    assert serve == [["tailscale", "serve", "--bg", "--https=443", "localhost:8787"]]


def test_pair_tailscale_custom_port_in_url(_home, monkeypatch, capsys):
    monkeypatch.setattr(rc, "_which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(rc, "_health", lambda port: True)

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["tailscale", "status", "--json"]:
            return subprocess.CompletedProcess(cmd, 0,
                json.dumps({"Self": {"DNSName": "rog.tailnet.ts.net"}}), "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(rc, "_run", fake_run)
    rc.pair_command(["--tailscale-serve-port", "8443", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert ":8443/webui/?pair=" in payload["url"]


def test_pair_tailscale_failure_surfaces_stderr(_home, monkeypatch, capsys):
    monkeypatch.setattr(rc, "_which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(rc, "_health", lambda port: True)

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["tailscale", "status", "--json"]:
            return subprocess.CompletedProcess(cmd, 0,
                json.dumps({"Self": {"DNSName": "rog.tailnet.ts.net"}}), "")
        return subprocess.CompletedProcess(cmd, 1, "", "serve is not enabled on this node")

    monkeypatch.setattr(rc, "_run", fake_run)
    assert rc.pair_command([]) == 1
    assert "serve is not enabled" in capsys.readouterr().err


def test_pair_no_start_skips_health_probe(_home, monkeypatch):
    called = []
    monkeypatch.setattr(rc, "_health", lambda port: called.append(port) or True)
    monkeypatch.setattr(rc, "ensure_api_key", lambda: "key")
    assert rc.pair_command(["--no-tailscale", "--no-start", "--json"]) == 0
    assert called == []


def test_service_install_writes_unit_and_enables(_home, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(rc, "_systemctl", lambda *a: calls.append(a) or _ok(["systemctl", *a]))
    monkeypatch.setattr(rc, "_which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(rc, "_run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "Linger=yes", ""))
    assert rc.service_command(["install", "--port", "8788", "--start"]) == 0
    unit = _home / ".config" / "systemd" / "user" / "jebat-webui.service"
    text = unit.read_text()
    assert "ExecStart=" in text and "--port 8788" in text
    assert "Restart=on-failure" in text
    assert "EnvironmentFile=" in text
    assert ("enable", rc.SERVICE_NAME) in calls
    assert ("start", rc.SERVICE_NAME) in calls
    assert ("daemon-reload",) in calls


def test_service_start_stop_restart_pass_through(_home, monkeypatch):
    seen = []
    monkeypatch.setattr(rc, "_systemctl", lambda *a: seen.append(a) or _ok(list(a)))
    for verb in ("start", "stop", "restart"):
        assert rc.service_command([verb]) == 0
    assert seen == [("start", rc.SERVICE_NAME), ("stop", rc.SERVICE_NAME),
                    ("restart", rc.SERVICE_NAME)]


def test_service_uninstall_removes_unit(_home, monkeypatch):
    monkeypatch.setattr(rc, "_systemctl", lambda *a: _ok(list(a)))
    unit = _home / ".config" / "systemd" / "user" / "jebat-webui.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Unit]\n")
    assert rc.service_command(["uninstall"]) == 0
    assert not unit.exists()


def test_ensure_api_key_reuses_env_file(_home):
    key = rc.ensure_api_key()
    assert rc.ensure_api_key() == key
    assert (_home / ".jebat" / "webui.env").stat().st_mode & 0o777 == 0o600
