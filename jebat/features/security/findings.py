"""One finding, one store -- the shape every scanner's output becomes.

Each scanner speaks its own JSON; nothing downstream should. An adapter turns
a scanner's report into `Finding` records, and this module keeps them:

- one schema (tenant, asset, scanner+version, rule, evidence ref, severity,
  confidence, fingerprint, remediation, verification status);
- deduplication by fingerprint (the same rule on the same asset stays one
  finding, with its evidence kept, not discarded);
- a bounded SQLite store, so a scan's results survive the process and a
  retest can say fixed / still there.

No secrets: the evidence text is redacted by the caller's redactor before it
reaches a record, and a record never keeps a raw file's whole content.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

SEVERITIES = ("critical", "high", "medium", "low", "info")
_VERDICTS = ("open", "confirmed", "false_positive", "fixed", "accepted")

EVIDENCE_MAX = 500


@dataclass
class Finding:
    """One issue one scanner found in one place."""

    scanner: str
    version: str
    rule: str
    asset: str
    severity: str = "info"
    confidence: str = "medium"
    message: str = ""
    evidence: str = ""
    location: str = ""
    remediation: str = ""
    cwe: str = ""
    cve: str = ""
    tenant: str = ""
    verdict: str = "open"
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    fingerprint: str = ""

    def __post_init__(self) -> None:
        self.severity = self.severity if self.severity in SEVERITIES else "info"
        self.verdict = self.verdict if self.verdict in _VERDICTS else "open"
        self.evidence = (self.evidence or "")[:EVIDENCE_MAX]
        if not self.fingerprint:
            h = hashlib.sha256()
            for part in (self.scanner.split("-")[0], self.rule, self.asset, self.location):
                h.update(part.encode())
                h.update(b"\x00")
            self.fingerprint = h.hexdigest()[:20]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FindingsStore:
    """A bounded SQLite table of findings, deduplicated by fingerprint."""

    MAX_ROWS = 50_000

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS findings (
                fingerprint TEXT PRIMARY KEY,
                scanner TEXT, version TEXT, rule TEXT, asset TEXT,
                severity TEXT, confidence TEXT, message TEXT, evidence TEXT,
                location TEXT, remediation TEXT, cwe TEXT, cve TEXT, tenant TEXT,
                verdict TEXT, first_seen REAL, last_seen REAL
            );
            CREATE INDEX IF NOT EXISTS idx_findings_last ON findings(last_seen);
            """
        )

    def upsert(self, findings: Iterable[Finding]) -> dict[str, int]:
        """Add findings, keeping the first sighting and updating the last. Counts new/known."""
        new = known = 0
        for f in findings:
            row = self.conn.execute(
                "SELECT first_seen, verdict FROM findings WHERE fingerprint = ?", (f.fingerprint,)
            ).fetchone()
            if row is None:
                self._insert(f)
                new += 1
            else:
                f.first_seen = row["first_seen"]
                f.verdict = row["verdict"]  # a person's verdict is never overwritten by a scan
                self._insert(f, replace=True)
                known += 1
        self.conn.commit()
        self._prune()
        return {"new": new, "known": known}

    def _insert(self, f: Finding, replace: bool = False) -> None:
        d = f.to_dict()
        self.conn.execute(
            f"INSERT {'OR REPLACE ' if replace else ''}INTO findings "
            "(fingerprint, scanner, version, rule, asset, severity, confidence, message, evidence, "
            " location, remediation, cwe, cve, tenant, verdict, first_seen, last_seen) "
            "VALUES (:fingerprint, :scanner, :version, :rule, :asset, :severity, :confidence, :message, "
            " :evidence, :location, :remediation, :cwe, :cve, :tenant, :verdict, :first_seen, :last_seen)",
            {k: d[k] for k in (
                "fingerprint", "scanner", "version", "rule", "asset", "severity", "confidence",
                "message", "evidence", "location", "remediation", "cwe", "cve", "tenant",
                "verdict", "first_seen", "last_seen",
            )},
        )

    def _prune(self) -> None:
        count = self.conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
        if count > self.MAX_ROWS:
            self.conn.execute(
                "DELETE FROM findings WHERE fingerprint IN ("
                " SELECT fingerprint FROM findings ORDER BY last_seen ASC LIMIT ?)",
                (count - self.MAX_ROWS,),
            )
            self.conn.commit()

    def list(
        self,
        severity: Optional[str] = None,
        verdict: Optional[str] = None,
        scanner: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        where, params = [], []
        for column, value in (("severity", severity), ("verdict", verdict), ("scanner", scanner)):
            if value:
                where.append(f"{column} = ?")
                params.append(value)
        sql = "SELECT * FROM findings"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 " \
               "WHEN 'low' THEN 3 ELSE 4 END, last_seen DESC LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        return [dict(r) for r in self.conn.execute(sql, params)]

    def triage(self, fingerprint: str, verdict: str) -> bool:
        """A person's verdict on one finding: confirmed, false_positive, fixed, accepted."""
        if verdict not in _VERDICTS:
            raise ValueError(f"unknown verdict {verdict!r} (have: {', '.join(_VERDICTS)})")
        cur = self.conn.execute(
            "UPDATE findings SET verdict = ? WHERE fingerprint = ?", (verdict, fingerprint)
        )
        self.conn.commit()
        return cur.rowcount > 0

    def counts(self) -> dict[str, Any]:
        """How many findings by severity and by verdict."""
        by_sev = {r[0]: r[1] for r in self.conn.execute(
            "SELECT severity, COUNT(*) FROM findings GROUP BY severity")}
        by_verdict = {r[0]: r[1] for r in self.conn.execute(
            "SELECT verdict, COUNT(*) FROM findings GROUP BY verdict")}
        return {"severity": by_sev, "verdict": by_verdict}

    def close(self) -> None:
        self.conn.close()


def default_store() -> FindingsStore:
    """The store the CLI and MCP share: one per person, under ~/.jebat."""
    return FindingsStore(Path.home() / ".jebat" / "findings.db")


__all__ = ["Finding", "FindingsStore", "SEVERITIES", "default_store"]
