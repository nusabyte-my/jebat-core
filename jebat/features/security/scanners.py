"""Scanner adapters: one per tool, all speaking the same findings.

A scanner is never trusted to be installed, never trusted to succeed, and
never parsed into anything but `Finding` records. Each adapter:

- runs the tool only if it is on PATH (or the module is importable),
- passes a bounded, non-interactive command line,
- parses the tool's own JSON (never scraped text),
- redacts every evidence string before it becomes a record.

Adding a scanner is adding an adapter here; nothing downstream changes.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .findings import Finding


@dataclass
class ScanOutcome:
    """What one scanner run produced: findings, and a truthful note on what it could not do."""

    scanner: str
    ran: bool
    findings: list[Finding] = field(default_factory=list)
    note: str = ""
    duration_s: float = 0.0


def _run(cmd: list[str], cwd: Path, timeout: int = 300) -> subprocess.CompletedProcess:
    """Run a scanner non-interactively. Never raises on a scanner's own exit code."""
    env = {**os.environ, "NO_COLOR": "1", "CI": "1"}
    return subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env,
    )


def _redact(text: str) -> str:
    from jebat.repl.redact import redact

    return redact(text or "")


def _sev(value: Any, default: str = "info") -> str:
    """A scanner's severity word as ours."""
    word = str(value or "").strip().lower()
    if word in ("critical", "crit", "blocker"):
        return "critical"
    if word in ("high", "error", "major"):
        return "high"
    if word in ("medium", "moderate", "warning", "warn", "minor"):
        return "medium"
    if word in ("low", "note", "info") and word != "info":
        return "low"
    return default if word not in ("info", "informational", "none", "unknown") else "info"


# ── gitleaks: secrets ────────────────────────────────────────────────────────

def gitleaks(root: Path) -> ScanOutcome:
    """Secrets in a tree, from `gitleaks detect --report-format json`."""
    if not shutil.which("gitleaks"):
        return ScanOutcome("gitleaks", False, note="gitleaks not installed")
    report = root / ".jebat-gitleaks.json"
    try:
        proc = _run(
            ["gitleaks", "detect", "--source", ".", "--no-git", "--no-banner",
             "--report-format", "json", "--report-path", str(report)],
            root, timeout=300,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        return ScanOutcome("gitleaks", False, note=f"gitleaks failed: {type(e).__name__}")
    findings: list[Finding] = []
    try:
        entries = json.loads(report.read_text(encoding="utf-8") or "[]")
        for e in entries:
            findings.append(Finding(
                scanner="gitleaks", version="cli", rule=str(e.get("RuleID", "secret")),
                asset=str(e.get("File", "")), severity="high", confidence="high",
                message=f"{e.get('Description', 'secret')} in {e.get('File', '')}",
                # The secret itself is never kept, only where it is.
                evidence=_redact(f"match: {e.get('Match', '')[:60]}"),
                location=f"line {e.get('StartLine', '?')}",
                remediation="Remove the secret, rotate it, and read it from a secret store.",
            ))
    except (OSError, ValueError) as e:
        return ScanOutcome("gitleaks", True, findings, note=f"report unreadable: {type(e).__name__}")
    finally:
        report.unlink(missing_ok=True)
    return ScanOutcome("gitleaks", True, findings)


# ── bandit: Python SAST ──────────────────────────────────────────────────────

def bandit(root: Path) -> ScanOutcome:
    """Python security issues, from `bandit -f json`."""
    cli = shutil.which("bandit")
    if not (cli or _module("bandit")):
        return ScanOutcome("bandit", False, note="bandit not installed")
    # Prefer the installed binary: a pipx shim runs under its own interpreter,
    # where `sys.executable -m bandit` would silently find nothing.
    cmd = [cli, "-r", ".", "-f", "json", "-q"] if cli else [
        sys.executable, "-m", "bandit", "-r", ".", "-f", "json", "-q"]
    try:
        proc = _run(cmd, root, timeout=300)
        data = json.loads(proc.stdout or "{}")
    except (subprocess.TimeoutExpired, OSError, ValueError) as e:
        return ScanOutcome("bandit", False, note=f"bandit failed: {type(e).__name__}")
    if not data:
        return ScanOutcome("bandit", False, note=f"bandit produced no JSON report (exit {proc.returncode})")
    findings = [
        Finding(
            scanner="bandit", version="cli", rule=str(r.get("test_id", "")),
            asset=str(r.get("filename", "")), severity=_sev(r.get("issue_severity")),
            confidence={"HIGH": "high", "MEDIUM": "medium", "LOW": "low"}.get(
                str(r.get("issue_confidence", "")).upper(), "medium"),
            message=str(r.get("issue_text", ""))[:200],
            evidence=_redact(str(r.get("code", ""))[:200]),
            location=f"line {r.get('line_number', '?')}",
            remediation="Fix the flagged pattern; bandit's rule id names it.",
            cwe=f"CWE-{r.get('issue_cwe', {}).get('id', '')}" if isinstance(r.get("issue_cwe"), dict) else "",
        )
        for r in data.get("results", [])
    ]
    return ScanOutcome("bandit", True, findings)


# ── pip-audit / osv: dependencies ────────────────────────────────────────────

def pip_audit(root: Path) -> ScanOutcome:
    """Known-vulnerable Python dependencies, from `pip-audit -f json`."""
    cli = shutil.which("pip-audit")
    if not (cli or _module("pip_audit")):
        return ScanOutcome("pip-audit", False, note="pip-audit not installed")
    cmd = ([cli] if cli else [sys.executable, "-m", "pip_audit"]) + ["-f", "json", "--progress-spinner", "off"]
    try:
        proc = _run(cmd, root, timeout=300)
        data = json.loads(proc.stdout or "{}")
    except (subprocess.TimeoutExpired, OSError, ValueError) as e:
        return ScanOutcome("pip-audit", False, note=f"pip-audit failed: {type(e).__name__}")
    if not data:
        return ScanOutcome("pip-audit", False, note=f"pip-audit produced no JSON report (exit {proc.returncode})")
    findings = []
    for dep in data.get("dependencies", []):
        for vuln in dep.get("vulns", []):
            findings.append(Finding(
                scanner="pip-audit", version="cli", rule=str(vuln.get("id", "")),
                asset=f"{dep.get('name', '')} {dep.get('version', '')}", severity="high",
                message=str(vuln.get("description", ""))[:200],
                evidence=_redact(", ".join(v for v in vuln.get("fix_versions", [])) or "no fix listed"),
                cve=str(vuln.get("id", "")) if str(vuln.get("id", "")).startswith("CVE") else "",
                remediation=f"Upgrade {dep.get('name', '')} past {', '.join(vuln.get('fix_versions', [])) or 'the vulnerable range'}.",
            ))
    return ScanOutcome("pip-audit", True, findings)


# ── semgrep / opengrep: multi-language SAST ──────────────────────────────────

def semgrep(root: Path) -> ScanOutcome:
    """Code patterns, from `semgrep --config auto --json` (opengrep is the same CLI)."""
    binary = "semgrep" if shutil.which("semgrep") else ("opengrep" if shutil.which("opengrep") else None)
    if binary is None:
        return ScanOutcome("semgrep", False, note="semgrep/opengrep not installed")
    try:
        proc = _run([binary, "--config", "auto", "--json", "--quiet", "--metrics", "off", "."], root, timeout=600)
        data = json.loads(proc.stdout or "{}")
    except (subprocess.TimeoutExpired, OSError, ValueError) as e:
        return ScanOutcome("semgrep", False, note=f"{binary} failed: {type(e).__name__}")
    findings = []
    for r in data.get("results", []):
        meta = r.get("extra", {}).get("metadata", {}) or {}
        findings.append(Finding(
            scanner=binary, version=str(data.get("version", "cli")), rule=str(r.get("check_id", "")),
            asset=str(r.get("path", "")), severity=_sev(meta.get("impact") or meta.get("severity")),
            confidence="high" if meta.get("confidence", "").upper() == "HIGH" else "medium",
            message=str(r.get("extra", {}).get("message", ""))[:200],
            evidence=_redact(str(r.get("extra", {}).get("lines", ""))[:200]),
            location=f"line {r.get('start', {}).get('line', '?')}",
            remediation=str(meta.get("fix", ""))[:200] or "Review the matched pattern and fix it.",
            cwe=", ".join(meta.get("cwe", []))[:60] if isinstance(meta.get("cwe"), list) else str(meta.get("cwe", ""))[:60],
        ))
    return ScanOutcome(binary, True, findings)


# ── trivy: SBOM / vulns / config ─────────────────────────────────────────────

def trivy(root: Path) -> ScanOutcome:
    """Vulnerabilities and misconfigurations, from `trivy fs --format json`."""
    if not shutil.which("trivy"):
        return ScanOutcome("trivy", False, note="trivy not installed")
    try:
        proc = _run(["trivy", "fs", "--format", "json", "--quiet", "--no-progress", "."], root, timeout=600)
        data = json.loads(proc.stdout or "{}")
    except (subprocess.TimeoutExpired, OSError, ValueError) as e:
        return ScanOutcome("trivy", False, note=f"trivy failed: {type(e).__name__}")
    findings = []
    for result in data.get("Results", []):
        target = str(result.get("Target", ""))
        for v in result.get("Vulnerabilities", []) or []:
            findings.append(Finding(
                scanner="trivy", version=str(data.get("Metadata", {}).get("Version", "cli")),
                rule=str(v.get("VulnerabilityID", "")), asset=f"{target}: {v.get('PkgName', '')}",
                severity=_sev(v.get("Severity")), message=str(v.get("Title", ""))[:200],
                evidence=_redact(f"{v.get('InstalledVersion', '')} -> {v.get('FixedVersion', '') or 'no fix'}"),
                cve=str(v.get("VulnerabilityID", "")) if str(v.get("VulnerabilityID", "")).startswith("CVE") else "",
                remediation=f"Upgrade {v.get('PkgName', '')} to {v.get('FixedVersion', 'a fixed version')}.",
            ))
        for m in result.get("Misconfigurations", []) or []:
            findings.append(Finding(
                scanner="trivy", version="cli", rule=str(m.get("ID", "")), asset=target,
                severity=_sev(m.get("Severity")), message=str(m.get("Title", ""))[:200],
                evidence=_redact(str(m.get("Message", ""))[:200]),
                remediation=str(m.get("Resolution", ""))[:200],
            ))
    return ScanOutcome("trivy", True, findings)


# ── syft: the SBOM ──────────────────────────────────────────────────────────

def syft(root: Path, out: Optional[Path] = None) -> Path:
    """A CycloneDX SBOM of the tree at [out] (default: .jebat-sbom.json). Raises if syft is missing."""
    if not shutil.which("syft"):
        raise FileNotFoundError("syft not installed (SBOM generation needs it)")
    out = out or (root / ".jebat-sbom.json")
    proc = _run(["syft", ".", "-o", f"cyclonedx-json={out}"], root, timeout=600)
    if not out.exists():
        raise RuntimeError(f"syft produced no SBOM: {_redact(proc.stderr)[:200]}")
    return out


ADAPTERS: dict[str, Callable[..., Any]] = {
    "gitleaks": gitleaks,
    "bandit": bandit,
    "pip-audit": pip_audit,
    "semgrep": semgrep,
    "trivy": trivy,
}


def _module(name: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(name) is not None


def run_scans(root: Path, scanners: Optional[list[str]] = None) -> list[ScanOutcome]:
    """Run every requested adapter (default: all), each isolated from the others' failures."""
    out: list[ScanOutcome] = []
    for name in scanners or list(ADAPTERS):
        adapter = ADAPTERS.get(name)
        if adapter is None:
            out.append(ScanOutcome(name, False, note=f"unknown scanner {name!r} (have: {', '.join(ADAPTERS)})"))
            continue
        try:
            out.append(adapter(root))
        except Exception as e:  # one adapter's bug is never the run's
            out.append(ScanOutcome(name, False, note=f"{name} crashed: {type(e).__name__}: {e}"))
    return out


__all__ = ["ADAPTERS", "ScanOutcome", "run_scans", "syft"]
