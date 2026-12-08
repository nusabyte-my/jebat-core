"""JEBAT DevSecOps MCP Tools (Wave 3 of the jebat.online plan).

The CLI and MCP face of the security pipeline in
`jebat.features.security`:

- sec_scan: run the installed scanners over a path, normalize every result
  into one findings schema, store them (deduplicated) and answer a summary.
  A scanner that is not installed is a note, never an error.
- sec_findings: query the stored findings (severity/verdict/scanner), and
  triage one (a person's verdict: confirmed, false_positive, fixed, accepted).
- sec_sbom: write a CycloneDX SBOM with syft (when it is installed).

The store is one SQLite file per person (~/.jebat/findings.db), so a scan
today and its retest tomorrow are compared, not guessed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from jebat.tools import register_tool


@register_tool(
    "sec_scan",
    schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Directory or repo to scan", "default": "."},
            "scanners": {"type": "string", "description": "Comma-separated: gitleaks, bandit, pip-audit, semgrep, trivy (default: all installed)", "default": ""},
        },
    },
    safety_tier="auto",
    timeout=900,
    description="Run the installed security scanners over a path, normalize results into one findings schema, store them deduplicated, and summarize by severity. Missing scanners are reported as notes.",
)
async def sec_scan(path: str = ".", scanners: str = "") -> Dict[str, Any]:
    from jebat.features.security.findings import default_store
    from jebat.features.security.scanners import ADAPTERS, run_scans

    root = Path(path or ".").expanduser().resolve()
    if not root.exists():
        return {"status": "error", "error": f"no such path: {root}"}
    names = [s.strip() for s in scanners.split(",") if s.strip()] or list(ADAPTERS)
    outcomes = run_scans(root, names)

    store = default_store()
    try:
        counts = store.upsert(f for o in outcomes for f in o.findings)
        summary = store.counts()
    finally:
        store.close()
    return {
        "status": "ok",
        "path": str(root),
        "scanners": [
            {"name": o.scanner, "ran": o.ran, "findings": len(o.findings), "note": o.note}
            for o in outcomes
        ],
        "counts": counts,
        "by_severity": summary["severity"],
        "installed_any": any(o.ran for o in outcomes),
        "next": "sec_findings lists them; triage with sec_findings triage=<fingerprint> verdict=<...>",
    }


@register_tool(
    "sec_findings",
    schema={
        "type": "object",
        "properties": {
            "severity": {"type": "string", "description": "critical, high, medium, low or info"},
            "verdict": {"type": "string", "description": "open, confirmed, false_positive, fixed or accepted"},
            "scanner": {"type": "string", "description": "Filter by scanner name"},
            "limit": {"type": "integer", "description": "Rows (default 25, max 200)", "default": 25},
            "triage": {"type": "string", "description": "A finding's fingerprint to set a verdict on"},
            "new_verdict": {"type": "string", "description": "With triage: confirmed, false_positive, fixed or accepted"},
        },
    },
    safety_tier="auto",
    timeout=20,
    description="List stored security findings by severity/verdict/scanner, or set a person's verdict on one (triage + new_verdict).",
)
async def sec_findings(
    severity: str = "",
    verdict: str = "",
    scanner: str = "",
    limit: int = 25,
    triage: str = "",
    new_verdict: str = "",
) -> Dict[str, Any]:
    from jebat.features.security.findings import default_store

    store = default_store()
    try:
        if triage:
            if not new_verdict:
                return {"status": "error", "error": "triage needs new_verdict (confirmed, false_positive, fixed, accepted)"}
            ok = store.triage(triage, new_verdict)
            return {"status": "ok" if ok else "error",
                    "error": "" if ok else f"no finding {triage}",
                    "fingerprint": triage, "verdict": new_verdict}
        return {
            "status": "ok",
            "counts": store.counts(),
            "findings": store.list(
                severity=severity or None, verdict=verdict or None,
                scanner=scanner or None, limit=limit,
            ),
        }
    finally:
        store.close()


@register_tool(
    "sec_sbom",
    schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Tree to inventory", "default": "."},
            "out": {"type": "string", "description": "Where to write the CycloneDX JSON", "default": ""},
        },
    },
    safety_tier="auto",
    timeout=600,
    description="Generate a CycloneDX SBOM of a tree with syft (reported plainly when syft is not installed).",
)
async def sec_sbom(path: str = ".", out: str = "") -> Dict[str, Any]:
    from jebat.features.security.scanners import syft

    root = Path(path or ".").expanduser().resolve()
    target = Path(out).expanduser() if out else None
    try:
        written = syft(root, target)
    except FileNotFoundError as e:
        return {"status": "unavailable", "error": str(e)}
    except Exception as e:  # a scanner failure is reported, never raised
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    return {"status": "ok", "sbom": str(written)}


__all__ = ["sec_findings", "sec_scan", "sec_sbom"]
