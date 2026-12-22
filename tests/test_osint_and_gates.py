"""OSINT tooling and the structured findings gate.

- cybersec OSINT helpers parse real-format answers and degrade to notes.
- pentest_shodan / pentest_osint_recon / pentest_breach_check are registered
  and honest about missing keys and scopes.
- the harness `findings_*` gate kinds judge evidence, never absence of it.

Run: python -m pytest tests/test_osint_and_gates.py -q
"""

import asyncio
import json
from pathlib import Path

import pytest

from jebat.features.cybersec import cybersec
from jebat.harness.evaluate import check_gate

pytestmark = pytest.mark.unit


def _fake_dig(mapping):
    async def fake(name, rtype):
        return mapping.get((name, rtype), "")

    return fake


def test_asn_lookup_parses_cymru(monkeypatch):
    monkeypatch.setattr(cybersec, "validate_outbound_host", lambda h: h)
    monkeypatch.setattr(cybersec, "_dig_text", _fake_dig({
        ("example.com", "A"): "93.184.216.34\n",
        ("34.216.184.93.origin.asn.cymru.com", "TXT"): '"15133 | 93.184.216.34 | 93.184.216.0/24 | US | arin | 2008-06-30"\n',
        ("15133.asn.cymru.com", "TXT"): '"15133 | US | arin | 2008-06-30 | EDGECAST - Edgecast, Inc, US"\n',
    }))
    out = asyncio.run(cybersec.asn_lookup("example.com"))
    assert out["ip"] == "93.184.216.34"
    assert out["asn"].startswith("AS15133")
    assert out["prefix"] == "93.184.216.0/24"
    assert "EDGECAST" in out["holder"]


def test_whois_degrades_without_binary(monkeypatch):
    monkeypatch.setattr(cybersec, "validate_outbound_host", lambda h: h)

    async def no_whois(*a, **k):
        raise FileNotFoundError("whois")

    monkeypatch.setattr(cybersec.asyncio, "create_subprocess_exec", no_whois)
    out = asyncio.run(cybersec.whois_lookup("example.com"))
    assert out["note"] == "whois not installed"


def test_url_history_parses_cdx(monkeypatch):
    monkeypatch.setattr(cybersec, "validate_outbound_host", lambda h: h)

    class Resp:
        status_code = 200

        def json(self):
            return [["original"], ["https://example.com/b"], ["https://example.com/a"], ["https://example.com/a"]]

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return Resp()

    monkeypatch.setattr(cybersec.httpx, "AsyncClient", lambda **k: Client())
    assert asyncio.run(cybersec.url_history("example.com")) == [
        "https://example.com/a", "https://example.com/b"]


def test_breach_lookup_without_key_is_a_note():
    out = asyncio.run(cybersec.breach_lookup("a@example.com", api_key=""))
    assert out["breaches"] == [] and "HIBP_API_KEY" in out["note"]


def test_shodan_tool_rejects_non_ip():
    from jebat.features.pentest import pentest_tools

    out = asyncio.run(pentest_tools.pentest_shodan("example.com"))
    assert "not an IP address" in out["error"]


def test_shodan_tool_without_key_is_a_note(monkeypatch):
    from jebat.features.pentest import pentest_tools

    async def no_key(ip, api_key=None):
        raise ValueError("SHODAN_API_KEY not set")

    monkeypatch.setattr(cybersec, "shodan_lookup", no_key)
    out = asyncio.run(pentest_tools.pentest_shodan("93.184.216.34"))
    assert "SHODAN_API_KEY" in out["note"]


def test_osint_tools_are_registered():
    from jebat.features.pentest import pentest_tools
    from jebat.tools import TOOL_REGISTRY

    for name in ("pentest_shodan", "pentest_osint_recon", "pentest_breach_check",
                 "pentest_identity_footprint", "pentest_harvester"):
        assert hasattr(pentest_tools, name) and name in TOOL_REGISTRY


def test_new_domain_tools_are_registered():
    from jebat.features.pentest import pentest_tools
    from jebat.tools import TOOL_REGISTRY

    for name in ("pentest_web_fingerprint", "pentest_web_content", "pentest_cms_scan",
                 "pentest_dns_deep", "pentest_takeover", "pentest_screenshot",
                 "pentest_git_secrets", "pentest_seo_attack_surface"):
        assert hasattr(pentest_tools, name) and name in TOOL_REGISTRY


def test_host_of_normalizes():
    from jebat.features.pentest.pentest_tools import _host_of

    assert _host_of("https://Sub.Example.com/x") == "sub.example.com"
    assert _host_of("http://127.0.0.1:8080") == "127.0.0.1"
    assert _host_of("not a url") == ""


def test_dns_recon_reports_wildcard_and_axfr(monkeypatch):
    """A wildcard answer and an open zone transfer both surface as keys."""
    from jebat.features.cybersec import cybersec

    async def fake_lookup(name, rtype="A"):
        if "jebat-wildcard" in name:
            return [{"domain": name, "type": "A", "value": "1.2.3.4"}]
        if rtype == "NS":
            return [{"domain": "example.com", "type": "NS", "value": "ns1.example.com."}]
        return [] if rtype != "A" else [{"domain": name, "type": "A", "value": "1.2.3.4"}]

    class Proc:
        returncode = 0

        async def communicate(self):
            return (b"; zone\nwww.example.com. 300 IN A 1.2.3.4\n; XSS abuse\n"
                    b"; XFR size: 2 records\n"), b""

    async def fake_exec(*args, **kwargs):
        return Proc()

    monkeypatch.setattr(cybersec, "dns_lookup", fake_lookup)
    monkeypatch.setattr(cybersec.asyncio, "create_subprocess_exec", fake_exec)
    out = asyncio.run(cybersec.dns_recon("example.com"))
    assert "WILDCARD" in out
    assert out["AXFR"][0]["value"].startswith("OPEN at ns1.example.com")
    assert len(out["AXFR_RECORDS"]) == 1  # only real records, comment lines dropped


def test_seo_surface_flags_foreign_and_spam(monkeypatch, tmp_path):
    from jebat.features.pentest import pentest_tools
    from jebat.features.security import scope as sc

    monkeypatch.setattr(sc, "scopes_dir", lambda: tmp_path / "scopes")
    monkeypatch.setattr(sc, "SCOPE_KEY", tmp_path / "key")
    sc.create_scope("example.com", owner="t", methods=("passive",), hours=1)
    monkeypatch.setattr(pentest_tools, "validate_outbound_host", lambda h: h)

    pages = {
        "https://example.com/robots.txt": (200, "Sitemap: https://example.com/sitemap.xml\n"),
        "http://example.com/robots.txt": (200, "Sitemap: https://example.com/sitemap.xml\n"),
        "https://example.com/": (200, ""),
        "https://example.com/sitemap.xml": (200, (
            "<urlset><url><loc>https://example.com/ok</loc></url>"
            "<url><loc>https://example.com/casino-bonus</loc></url>"
            "<url><loc>https://spam.example/pills</loc></url></urlset>")),
    }

    class Resp:
        def __init__(self, code, text):
            self.status_code, self.text, self.headers = code, text, {}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return Resp(*pages.get(url, (404, "")))

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: Client())

    async def no_archive(domain):
        return []

    monkeypatch.setattr(pentest_tools, "_cybersec_url_history", no_archive)
    out = asyncio.run(pentest_tools.pentest_seo_attack_surface("example.com"))
    assert [e["to"] for e in out["foreign_redirects"]] == ["https://spam.example/pills"]
    assert out["suspicious_paths"] == ["https://example.com/casino-bonus"]


def test_url_diff_lists_archived_only(monkeypatch, tmp_path):
    from jebat.features.pentest import pentest_tools
    from jebat.features.security import scope as sc
    from jebat.features.cybersec import cybersec

    monkeypatch.setattr(sc, "scopes_dir", lambda: tmp_path / "scopes")
    monkeypatch.setattr(sc, "SCOPE_KEY", tmp_path / "key")
    sc.create_scope("example.com", owner="t", methods=("passive",), hours=1)
    archived = ["https://example.com/old-admin", "https://example.com/live"]

    async def fake_urls(domain, limit=100):
        return archived

    async def fake_live(urls):
        return {"https://example.com/live"}

    for name in ("dns_recon", "subdomain_discovery", "whois_lookup", "asn_lookup"):
        async def empty(*a, **k):
            return {}
        monkeypatch.setattr(cybersec, name, empty)
    monkeypatch.setattr(cybersec, "url_history", fake_urls)
    monkeypatch.setattr(pentest_tools, "_live_urls", fake_live)
    out = asyncio.run(pentest_tools.pentest_osint_recon("example.com"))
    assert out["url_diff"]["archived_only"] == ["https://example.com/old-admin"]


def test_harvester_refuses_without_scope(tmp_path, monkeypatch):
    from jebat.features.pentest import pentest_tools
    from jebat.features.security import scope as sc

    monkeypatch.setattr(sc, "scopes_dir", lambda: tmp_path / "scopes")
    out = asyncio.run(pentest_tools.pentest_harvester("example.com"))
    assert out["status"] == "refused"


def test_harvester_parses_its_json_export(tmp_path, monkeypatch):
    from jebat.features.pentest import pentest_tools
    from jebat.features.security import scope as sc

    monkeypatch.setattr(sc, "scopes_dir", lambda: tmp_path / "scopes")
    monkeypatch.setattr(sc, "SCOPE_KEY", tmp_path / "key")
    sc.create_scope("example.com", owner="t", methods=("passive",), hours=1)

    async def fake_run(cmd, cwd=".", timeout=300):
        base = Path(cmd[cmd.index("-f") + 1])
        base.with_suffix(".json").write_text(json.dumps({"hosts": ["a.example.com"], "emails": []}))
        return {"ran": True, "exit": 0, "output": "", "stderr": ""}

    monkeypatch.setattr(pentest_tools, "_run_tool", fake_run)
    out = asyncio.run(pentest_tools.pentest_harvester("example.com"))
    assert out["results"]["hosts"] == ["a.example.com"]


def test_osint_recon_refuses_without_scope(tmp_path, monkeypatch):
    from jebat.features.pentest import pentest_tools
    from jebat.features.security import scope as sc

    monkeypatch.setattr(sc, "scopes_dir", lambda: tmp_path / "scopes")
    out = asyncio.run(pentest_tools.pentest_osint_recon("example.com"))
    assert out["status"] == "refused"


def test_identity_footprint_reports_missing_tools(monkeypatch):
    from jebat.features.pentest import pentest_tools

    # Never run the real sherlock: it probes dozens of sites (slow, online).
    async def _fake_run(cmd, timeout=0):
        return {"note": "sherlock not installed (stubbed)", "output": ""}

    monkeypatch.setattr(pentest_tools, "_run_tool", _fake_run)
    out = asyncio.run(pentest_tools.pentest_identity_footprint(username="someone"))
    assert "not installed" in out["username"]["note"] or out["username"]["accounts"]


# ── structured findings gates ─────────────────────────────────────────────

FINDINGS = [
    {"rule": "B602", "severity": "medium", "scanner": "bandit"},
    {"rule": "generic-api-key", "severity": "high", "scanner": "gitleaks"},
]


def test_findings_max_severity():
    ok = check_gate({"name": "g", "type": "findings_max_severity", "severity": "high"}, "", findings=FINDINGS)
    assert ok["passed"]
    bad = check_gate({"name": "g", "type": "findings_max_severity", "severity": "low"}, "", findings=FINDINGS)
    assert not bad["passed"] and "2 finding(s) above low" in bad["reason"]


def test_findings_absent():
    hit = check_gate({"name": "g", "type": "findings_absent", "field": "rule",
                      "pattern": "generic-*"}, "", findings=FINDINGS)
    assert not hit["passed"]
    clean = check_gate({"name": "g", "type": "findings_absent", "field": "rule",
                        "pattern": "B1*"}, "", findings=FINDINGS)
    assert clean["passed"]


def test_findings_min_count():
    assert check_gate({"name": "g", "type": "findings_min_count", "count": 2}, "", findings=FINDINGS)["passed"]
    assert not check_gate({"name": "g", "type": "findings_min_count", "count": 3}, "", findings=FINDINGS)["passed"]


def test_structured_gate_without_findings_fails():
    """Absence of evidence is never a pass."""
    out = check_gate({"name": "g", "type": "findings_max_severity", "severity": "critical"}, "")
    assert not out["passed"] and "no findings supplied" in out["reason"]


def test_structured_gate_on_empty_findings_passes_the_ceiling():
    out = check_gate({"name": "g", "type": "findings_max_severity", "severity": "medium"}, "",
                     findings=[])
    assert out["passed"]
