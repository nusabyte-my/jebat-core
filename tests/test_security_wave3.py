"""Wave 3 DevSecOps: the findings schema, store, and scanner adapters (all offline)."""

import json
import subprocess

import pytest

from jebat.features.security import scanners
from jebat.features.security.findings import Finding, FindingsStore

pytestmark = pytest.mark.unit


def test_finding_fingerprint_is_stable_across_runs() -> None:
    a = Finding(scanner="bandit", version="1", rule="B602", asset="app.py", location="line 10")
    b = Finding(scanner="bandit", version="2", rule="B602", asset="app.py", location="line 10",
                message="different text", last_seen=0)
    assert a.fingerprint == b.fingerprint  # same rule, same place: one finding
    c = Finding(scanner="bandit", version="1", rule="B602", asset="app.py", location="line 11")
    assert c.fingerprint != a.fingerprint


def test_store_dedupes_and_keeps_a_verdict(tmp_path) -> None:
    store = FindingsStore(tmp_path / "f.db")
    f = Finding(scanner="gitleaks", version="1", rule="aws", asset="x.env", severity="high")
    assert store.upsert([f]) == {"new": 1, "known": 0}
    assert store.triage(f.fingerprint, "false_positive")
    # a re-scan sees the same finding: no duplicate, and the person's verdict survives
    again = Finding(scanner="gitleaks", version="2", rule="aws", asset="x.env", severity="high")
    assert store.upsert([again]) == {"new": 0, "known": 1}
    rows = store.list()
    assert len(rows) == 1 and rows[0]["verdict"] == "false_positive"
    assert store.counts()["severity"]["high"] == 1
    with pytest.raises(ValueError):
        store.triage(f.fingerprint, "maybe")
    store.close()


def test_store_is_bounded(tmp_path) -> None:
    store = FindingsStore(tmp_path / "f.db")
    store.MAX_ROWS = 3
    for n in range(6):
        store.upsert([Finding(scanner="s", version="1", rule=f"r{n}", asset="a")])
    assert len(store.list(limit=10)) == 3
    store.close()


def test_every_adapter_reports_honestly_when_missing(monkeypatch) -> None:
    monkeypatch.setattr(scanners.shutil, "which", lambda name: None)
    monkeypatch.setattr(scanners, "_module", lambda name: False)
    # through the public entry: unknown/absent tools are notes, never exceptions
    out = scanners.run_scans(__import__("pathlib").Path("."), list(scanners.ADAPTERS) + ["nope"])
    by_name = {o.scanner: o for o in out}
    assert by_name["nope"].ran is False and "unknown scanner" in by_name["nope"].note
    for name in scanners.ADAPTERS:
        assert by_name[name].ran is False
        assert "not installed" in by_name[name].note


def test_gitleaks_adapter_parses_json(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(scanners.shutil, "which", lambda name: "/usr/bin/gitleaks")
    report = {
        "RuleID": "aws-access-token", "File": "conf.env", "StartLine": 3,
        "Description": "AWS Access Token", "Match": "AKIAIOSFODNN7EXAMPLE",
    }

    def fake_run(cmd, cwd, timeout=300):
        path = cmd[cmd.index("--report-path") + 1]
        __import__("pathlib").Path(path).write_text(json.dumps([report]))
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(scanners, "_run", fake_run)
    outcome = scanners.gitleaks(tmp_path)
    assert outcome.ran and len(outcome.findings) == 1
    f = outcome.findings[0]
    assert f.rule == "aws-access-token" and f.severity == "high"
    assert "AKIAIOSFODNN7EXAMPLE" not in f.evidence  # the secret itself is never kept
    assert "…redacted" in f.evidence


def test_bandit_adapter_maps_severity(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(scanners, "_module", lambda name: True)
    monkeypatch.setattr(scanners.shutil, "which", lambda name: None)

    def fake_run(cmd, cwd, timeout=300):
        payload = {"results": [
            {"test_id": "B105", "filename": "a.py", "issue_severity": "HIGH",
             "issue_confidence": "MEDIUM", "issue_text": "hardcoded password",
             "code": "pw = 'hunter2'", "line_number": 4,
             "issue_cwe": {"id": 259}},
        ]}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")

    monkeypatch.setattr(scanners, "_run", fake_run)
    outcome = scanners.bandit(tmp_path)
    assert outcome.ran
    f = outcome.findings[0]
    assert (f.severity, f.confidence, f.cwe) == ("high", "medium", "CWE-259")


def test_bandit_adapter_runs_the_binary_when_module_is_absent(monkeypatch, tmp_path) -> None:
    """pipx installs a shim without making the module importable in our venv."""
    monkeypatch.setattr(scanners, "_module", lambda name: False)
    monkeypatch.setattr(scanners.shutil, "which",
                        lambda name: "/home/u/.local/bin/bandit" if name == "bandit" else None)
    seen = []

    def fake_run(cmd, cwd, timeout=300):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"results": []}), "")

    monkeypatch.setattr(scanners, "_run", fake_run)
    outcome = scanners.bandit(tmp_path)
    assert seen[0][0] == "/home/u/.local/bin/bandit"  # the shim, not `sys.executable -m`
    assert outcome.ran and outcome.findings == []


def test_bandit_adapter_never_claims_a_run_without_json(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(scanners, "_module", lambda name: False)
    monkeypatch.setattr(scanners.shutil, "which", lambda name: "/usr/bin/bandit")
    monkeypatch.setattr(scanners, "_run",
                        lambda cmd, cwd, timeout=300: subprocess.CompletedProcess(cmd, 1, "", "boom"))
    outcome = scanners.bandit(tmp_path)
    assert not outcome.ran and "no JSON report" in outcome.note


def test_semgrep_adapter_uses_whichever_cli_is_there(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(scanners.shutil, "which", lambda name: "/usr/bin/opengrep" if name == "opengrep" else None)

    def fake_run(cmd, cwd, timeout=300):
        assert cmd[0] == "opengrep"
        payload = {"version": "1.2", "results": [
            {"check_id": "py.sqli", "path": "db.py",
             "start": {"line": 7},
             "extra": {"message": "SQL injection", "lines": "query = f'...'",
                       "metadata": {"impact": "HIGH", "confidence": "HIGH", "cwe": ["CWE-89"]}}},
        ]}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")

    monkeypatch.setattr(scanners, "_run", fake_run)
    outcome = scanners.semgrep(tmp_path)
    assert outcome.scanner == "opengrep" and outcome.findings[0].severity == "high"
