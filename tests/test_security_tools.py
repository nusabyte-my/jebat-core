"""The sec_* tools: they route through the adapters, store deduplicated findings and never raise."""

import asyncio

import pytest

from jebat.features.security import findings as findings_mod
import jebat.tools.security_tools as sec

pytestmark = pytest.mark.unit


@pytest.fixture
def temp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(findings_mod, "default_store", lambda: findings_mod.FindingsStore(tmp_path / "f.db"))
    return tmp_path


def test_sec_scan_reports_missing_scanners_honestly(temp_store, monkeypatch):
    from jebat.features.security import scanners

    monkeypatch.setattr(scanners.shutil, "which", lambda name: None)
    monkeypatch.setattr(scanners, "_module", lambda name: False)
    out = asyncio.run(sec.sec_scan(".", "gitleaks,bandit"))
    assert out["status"] == "ok" and out["installed_any"] is False
    assert all("not installed" in s["note"] for s in out["scanners"])


def test_sec_scan_stores_what_an_adapter_finds(temp_store, monkeypatch):
    from jebat.features.security import scanners
    from jebat.features.security.findings import Finding

    def fake(root):
        return scanners.ScanOutcome("bandit", True, [Finding(
            scanner="bandit", version="1", rule="B105", asset="a.py", severity="high")])

    monkeypatch.setitem(scanners.ADAPTERS, "bandit", fake)
    out = asyncio.run(sec.sec_scan(".", "bandit"))
    assert out["counts"] == {"new": 1, "known": 0}
    assert out["by_severity"]["high"] == 1


def test_sec_findings_lists_and_triages(temp_store):
    from jebat.features.security.findings import Finding, default_store

    store = default_store()
    f = Finding(scanner="gitleaks", version="1", rule="aws", asset="x.env", severity="high")
    store.upsert([f])
    store.close()

    listed = asyncio.run(sec.sec_findings(severity="high"))
    assert listed["findings"][0]["fingerprint"] == f.fingerprint
    triaged = asyncio.run(sec.sec_findings(triage=f.fingerprint, new_verdict="confirmed"))
    assert triaged["status"] == "ok"
    missing = asyncio.run(sec.sec_findings(triage="nope", new_verdict="confirmed"))
    assert missing["status"] == "error"


def test_sec_findings_triage_needs_a_verdict(temp_store):
    out = asyncio.run(sec.sec_findings(triage="abc"))
    assert out["status"] == "error" and "new_verdict" in out["error"]


def test_sec_sbom_says_so_without_syft(temp_store, monkeypatch):
    from jebat.features.security import scanners

    monkeypatch.setattr(scanners.shutil, "which", lambda name: None)
    out = asyncio.run(sec.sec_sbom("."))
    assert out["status"] == "unavailable" and "syft" in out["error"]
