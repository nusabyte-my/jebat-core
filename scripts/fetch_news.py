#!/usr/bin/env python3
"""Fetch latest AI / cybersecurity / CVE news and write assets/news.json.

Sources (all public, no auth):
  - CISA Known Exploited Vulnerabilities (KEV) — actively exploited CVEs.
  - Hacker News (Algolia API) — recent AI + security stories.

Run on a schedule (cron) to keep the landing page's news section fresh.
The landing page loads assets/news.json client-side and renders it.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import sys
import urllib.parse
import urllib.request

UA = "JEBAT-news-fetcher/1.0 (https://jebat.online)"

CISA_KEV = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
HN_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def fetch_cisa_kev(n: int = 6) -> list[dict]:
    """Top `n` most-recently-added actively-exploited CVEs."""
    try:
        d = fetch_json(CISA_KEV)
    except Exception as exc:  # noqa: BLE001 — degrade, never crash the site
        print(f"cisa kev failed: {exc}", file=sys.stderr)
        return []
    vulns = sorted(d.get("vulnerabilities", []), key=lambda v: v.get("dateAdded", ""), reverse=True)
    out = []
    for v in vulns[:n]:
        out.append({
            "id": v.get("cveID", ""),
            "product": f"{v.get('vendorProject', '')} {v.get('product', '')}".strip(),
            "name": v.get("vulnerabilityName", ""),
            "added": v.get("dateAdded", ""),
            "desc": (v.get("shortDescription", "") or "")[:240],
        })
    return out


def fetch_hn(query: str, n: int = 4) -> list[dict]:
    try:
        d = fetch_json(f"{HN_SEARCH}?query={urllib.parse.quote(query)}&tags=story&hitsPerPage={n}")
    except Exception as exc:  # noqa: BLE001
        print(f"hn '{query}' failed: {exc}", file=sys.stderr)
        return []
    out = []
    for h in d.get("hits", []):
        title = h.get("title") or h.get("story_title") or ""
        if not title:
            continue
        out.append({
            "title": title,
            "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
            "date": (h.get("created_at") or "")[:10],
            "points": h.get("points", 0),
        })
    return out


def main() -> int:
    data = {
        "updated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "cve": fetch_cisa_kev(6),
        "ai": fetch_hn("AI artificial intelligence LLM", 4),
        "cyber": fetch_hn("cybersecurity vulnerability breach", 4),
    }
    out = pathlib.Path(__file__).resolve().parents[1] / "assets" / "news.json"
    out.write_text(json.dumps(data, indent=2) + "\n")
    print(f"wrote {out}: {len(data['cve'])} CVE, {len(data['ai'])} AI, {len(data['cyber'])} cyber")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
