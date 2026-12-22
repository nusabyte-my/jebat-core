"""Retest verdicts, duplicate merge, and the coverage graph.

Run: python -m pytest tests/test_coverage_graph.py -q
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.features.pentest.coverage import CoverageGraph  # noqa: E402
from jebat.features.pentest.pentest_core import (  # noqa: E402
    PentestResult, compare_vulnerabilities, dedupe_vulnerabilities, vuln_fingerprint,
)

pytestmark = pytest.mark.unit


def _v(sev, typ="xss", loc="/a", **kw):
    return {"type": typ, "severity": sev, "target": "t", "location": loc, **kw}


# ── fingerprint + merge ──────────────────────────────────────────────────

def test_fingerprint_ignores_severity_and_wording():
    a = vuln_fingerprint(_v("low", description="one wording"))
    b = vuln_fingerprint(_v("critical", description="other wording"))
    assert a == b  # same defect, same place
    assert a != vuln_fingerprint(_v("low", loc="/b"))


def test_dedupe_keeps_the_worst_severity_and_counts_occurrences():
    merged = dedupe_vulnerabilities([_v("low"), _v("high"), _v("medium")])
    assert len(merged) == 1
    assert merged[0]["severity"] == "high"
    assert merged[0]["merged"] == 3
    assert "fingerprint" in merged[0]


def test_dedupe_keeps_distinct_defects_apart():
    merged = dedupe_vulnerabilities([_v("low", typ="xss"), _v("low", typ="sqli")])
    assert {m["type"] for m in merged} == {"xss", "sqli"}


# ── retest ──────────────────────────────────────────────────────────────

def test_compare_fixed_still_open_new():
    before = [_v("high"), _v("low", typ="sqli", loc="/q")]
    after = [_v("medium"), _v("high", typ="rce", loc="/r")]
    out = compare_vulnerabilities(before, after)
    assert [v["type"] for v in out["fixed"]] == ["sqli"]
    assert [v["type"] for v in out["still_open"]] == ["xss"]
    assert [v["type"] for v in out["new"]] == ["rce"]
    assert out["counts"] == {"before": 2, "after": 2, "fixed": 1, "still_open": 1, "new": 1}


def test_a_scan_merges_duplicates_into_its_result():
    r = PentestResult(target="t", scan_type="standard", start_time="", end_time="",
                      duration_seconds=0.0, score=0, severity="INFO",
                      vulnerabilities=dedupe_vulnerabilities([_v("low"), _v("high")]))
    assert len(r.vulnerabilities) == 1 and r.vulnerabilities[0]["severity"] == "high"
    assert r.retest == {}


# ── coverage graph ─────────────────────────────────────────────────────

def _scan():
    return PentestResult(
        target="example.com", scan_type="standard", start_time="", end_time="",
        duration_seconds=0.0, score=50, severity="MEDIUM",
        subdomains=["api.example.com", "www.example.com"],
        dns_results={"A": [{"value": "1.2.3.4"}]}, nmap_result={"error": "nmap not installed"},
        http_audit={"status": 200}, ssl_result={"valid": True},
        vulnerabilities=[_v("high", loc="/admin"), _v("low")],
    )


def test_coverage_records_and_reports(tmp_path):
    with CoverageGraph(tmp_path / "cov.sqlite") as g:
        counts = g.record_scan(_scan())
        assert counts == {"assets": 3, "layers": 4, "findings": 2}
        s = g.summary("example.com")
        # port errored, so it stays untested even though a row exists
        assert s["untested_layers"] == ["port"]
        assert set(s["findings_by_asset"]) == {"example.com"}
        # idempotent: a second scan updates instead of duplicating
        g.record_scan(_scan())
        assert g.summary("example.com")["findings"] == 2
        assert g.summary("example.com")["assets"] == 3


def test_coverage_is_per_target(tmp_path):
    with CoverageGraph(tmp_path / "cov.sqlite") as g:
        g.record_scan(_scan())
        assert g.summary("other.com")["assets"] == 0
