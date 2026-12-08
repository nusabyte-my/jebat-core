"""Pendekar Jebat bridge — TrustPatch core as a Jebat pendekar system.

Gelar: Pendekar Jebat (Hang Jebat, tukang baikpulih).
MEND = Membaiki · Evisen · Naik taraf · Diakui.
Tool ids stay `mend_status` / `mend_plan` / `mend_handoff` for API stability;
visible strings carry the pendekar identity. Say pendekar names; accept
TrustPatch names on input.

Swarm doctrine (from GitHub swarm research: openai/swarm handoffs +
context variables, LangChain supervisor-vs-swarm benchmark, agency-swarm
directional flows):
- Directional Adat flows only — not every brother talks to every brother.
- Forward evidence verbatim — Panglima never paraphrases; strip routing
  chatter from brother context (telephone-game guard).
- Handoffs are typed envelopes validated here, never free-form authority.

No vendor copy: this module bridges to the TrustPatch checkout via
JEBAT_MEND_ROOT (fallback TRUSTPATCH_ROOT), defaulting to the hackathon
workspace. All tools are read-only: status checks, repair-plan previews,
handoff validation. No mutation, no auto-merge, no deployment. The
worker/UI still run from the TrustPatch root with pnpm.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

from jebat.tools import register_tool

DEFAULT_ROOT = Path("D:/NUSABYTE PROJECT/Hackathon/Meta AI Hackathon")

PASUKAN = {
    "jebat": "Hang Jebat (Panglima — mission command)",
    "kasturi": "Hang Kasturi (Peninjau — surface probe)",
    "lekir": "Hang Lekir (Perisik — AST/repo mapping)",
    "lekiu": "Hang Lekiu (Tukang Besi — patch smith)",
    "tuah": "Hang Tuah (Laksamana Pengadil — independent judge)",
}

# Directional Adat flows: who may hand off to whom. Repair→judge→command
# only; no Repair→probe loops, no judge→smith mutation orders (re-approval
# must pass through Panglima). Mirrors agency-swarm communication_flows.
ADAT_FLOWS: Dict[str, List[str]] = {
    "jebat": ["kasturi", "lekir", "lekiu", "tuah"],
    "kasturi": ["jebat", "lekir"],
    "lekir": ["jebat", "lekiu"],
    "lekiu": ["tuah", "jebat"],
    "tuah": ["jebat"],
}

_ALIASES = {
    "mend": "jebat",
    "hang jebat": "jebat",
    "panglima": "jebat",
    "inspector": "kasturi",
    "hang kasturi": "kasturi",
    "peninjau": "kasturi",
    "recon": "lekir",
    "mapper": "lekir",
    "hang lekir": "lekir",
    "perisik": "lekir",
    "repair": "lekiu",
    "hang lekiu": "lekiu",
    "tukang besi": "lekiu",
    "verifier": "tuah",
    "hang tuah": "tuah",
    "laksamana": "tuah",
    "pengadil": "tuah",
}

REBRAND = {
    "TrustPatch": "Pendekar Jebat",
    "Mend coordinator": "Hang Jebat (Panglima)",
    "Inspector node": "Hang Kasturi (Peninjau)",
    "Recon/Mapper node": "Hang Lekir (Perisik)",
    "Repair node": "Hang Lekiu (Tukang Besi)",
    "Verifier node": "Hang Tuah (Laksamana Pengadil)",
    "@trustpatch/core": "@jebat/mend-core (wire-compatible alias of @trustpatch/core)",
    "@trustpatch/contracts": "@jebat/mend-contracts (wire-compatible alias of @trustpatch/contracts)",
    "TAP-1": "Adat Pendekar (wire-compatible with TAP-1/JAP-1)",
    "TrustPatch workbench :7258": "Gelanggang Jebat :7258 (rebranded UI tokens per DESIGN.md)",
    "Proof Receipt": "Cap Mohor (sealed proof receipt)",
}

CORE_MARKERS = [
    "packages/contracts/src/index.ts",
    "packages/core/src/index.ts",
    "packages/core/src/inspector.ts",
    "packages/core/src/recon.ts",
    "packages/core/src/repair.ts",
    "packages/core/src/jebat.ts",
    "apps/worker/src/orchestrator.ts",
    "apps/web/package.json",
]


def _mend_root() -> Path:
    raw = os.environ.get("JEBAT_MEND_ROOT") or os.environ.get("TRUSTPATCH_ROOT")
    return Path(raw).expanduser() if raw else DEFAULT_ROOT


def _present(root: Path) -> Dict[str, Any]:
    markers: Dict[str, bool] = {m: (root / m).is_file() for m in CORE_MARKERS}
    pkg = root / "package.json"
    name: str | None = None
    if pkg.is_file():
        try:
            name = str(json.loads(pkg.read_text(encoding="utf-8")).get("name"))
        except Exception:
            name = None
    core_src = root / "packages" / "core" / "src"
    core_files = len(list(core_src.glob("*.ts"))) if core_src.is_dir() else 0
    return {"markers": markers, "package_name": name, "core_ts_files": core_files}


def _canon(name: str) -> str:
    key = (name or "").strip().lower()
    return _ALIASES.get(key, key)


@register_tool(
    "mend_status",
    schema={"type": "object", "properties": {}},
    safety_tier="auto",
    timeout=15,
    description="Pendekar Jebat system status: TrustPatch core presence, Node/pnpm availability, Gelanggang reachability, Hang Bersaudara roster with Adat flows, and the TrustPatch→Pendekar rename map. Read-only.",
)
async def mend_status() -> Dict[str, Any]:
    root = _mend_root()
    presence = _present(root)
    node = shutil.which("node")
    pnpm = shutil.which("pnpm")
    workbench: Dict[str, Any] = {"reachable": False, "url": "http://localhost:7258"}
    try:
        import httpx

        try:
            resp = await httpx.AsyncClient(timeout=3).get(str(workbench["url"]))
            workbench["reachable"] = resp.status_code < 500
            workbench["http_status"] = resp.status_code
        except Exception as exc:
            workbench["error"] = str(exc)[:200]
    except Exception:
        workbench["error"] = "httpx unavailable; probe skipped"
    return {
        "system": "pendekar-jebat",
        "alias": "jebat-mend (legacy id, still accepted)",
        "version": "0.3.1",
        "gelar": "Pendekar Jebat — Hang Jebat, tukang baikpulih",
        "upstream": "TrustPatch (Meta hackathon workspace)",
        "root": str(root),
        "exists": root.is_dir(),
        "package_name": presence["package_name"],
        "core_ts_files": presence["core_ts_files"],
        "markers": presence["markers"],
        "node": bool(node),
        "pnpm": bool(pnpm),
        "gelanggang": workbench,
        "pasukan": PASUKAN,
        "adat_flows": ADAT_FLOWS,
        "adat": "Adat Pendekar (wire-compatible with TAP-1/JAP-1)",
        "rebrand": REBRAND,
        "run_from": f"pnpm dev  # in {root}",
    }


@register_tool(
    "mend_plan",
    schema={
        "type": "object",
        "properties": {
            "objective": {"type": "string", "description": "Repair objective in plain words"},
            "target_url": {"type": "string", "description": "Authorized fixture URL, owned domain, or github.com/owner/repo"},
            "target_type": {"type": "string", "enum": ["website", "github"], "default": "website"},
            "repo_visibility": {"type": "string", "enum": ["public", "private", "unknown"], "default": "unknown", "description": "GitHub repo visibility; token needed only when private"},
            "github_token_present": {"type": "boolean", "default": False, "description": "True when the user already supplied a scoped ghp_ for this run"},
        },
        "required": ["objective", "target_url"],
    },
    safety_tier="auto",
    timeout=15,
    description="Preview what Pendekar Jebat would do for an objective: Hang Bersaudara phases, Adat handoff order, approval gate (angkat sumpah), GitHub token policy (public needs none, private needs ghp_), scoped commands, and verification checks. Read-only; executes nothing.",
)
async def mend_plan(objective: str, target_url: str, target_type: str = "website", repo_visibility: str = "unknown", github_token_present: bool = False) -> Dict[str, Any]:
    objective = (objective or "").strip()
    if not objective:
        raise ValueError("objective must not be empty")
    parsed = urlparse(target_url)
    if parsed.scheme not in ("http", "https") and target_type == "website":
        raise ValueError("target_url must be an http(s) URL for website targets")
    auth: Dict[str, Any] | None = None
    if target_type == "github":
        parts = [p for p in parsed.path.split("/") if p]
        if parsed.scheme not in ("http", "https") or parsed.hostname != "github.com" or len(parts) < 2:
            raise ValueError("github targets must look like https://github.com/owner/repo")
        visibility = (repo_visibility or "unknown").strip().lower()
        if visibility not in ("public", "private", "unknown"):
            raise ValueError("repo_visibility must be public, private, or unknown")
        if visibility == "public":
            auth = {"token_required": False, "ready": True, "policy": "Public repo: no token needed. Tree/commit/dependency review via public API."}
        elif visibility == "private" and github_token_present:
            auth = {"token_required": True, "ready": True, "policy": "Private repo: user-supplied ghp_ with minimal scopes (repo read-only), passed per-call, never persisted in memory or logs."}
        elif visibility == "private":
            auth = {"token_required": True, "ready": False, "blocked": "github_token_missing", "policy": "Private repo: REQUEST a scoped ghp_ from the user before proceeding. Do not proceed without it."}
        else:
            auth = {"token_required": "ask-or-probe", "ready": False, "policy": "Visibility unknown: public needs no token, private needs ghp_. Confirm visibility with the user or probe the unauthenticated repo API, then re-plan."}
    root = _mend_root()
    external = parsed.hostname not in (None, "", "localhost", "127.0.0.1")
    phases: List[str] = [
        "Hang Kasturi (Peninjau) captures raw/rendered evidence: headers, indexing, canonical, secrets, OSV CVEs.",
        "Hang Lekir (Perisik) maps findings to source files (AST + repo config), in parallel with Peninjau.",
        "Hang Jebat (Panglima) joins evidence and stages the approval scope with SHA-256 digest; human angkat sumpah.",
        "Hang Lekiu (Tukang Besi) forges the smallest scoped patch in an ephemeral Git worktree (attempt ≤3).",
        "Hang Tuah (Laksamana Pengadil) runs independent checks — indexing, canonical, security header — in a patched preview.",
        "Cap Mohor issued: findings, diff, branch, checks. No merge/deploy without human hand.",
    ]
    return {
        "system": "pendekar-jebat",
        "objective": objective,
        "target_url": target_url,
        "target_type": target_type,
        "auth": auth,
        "read_only": bool(external),
        "external_note": "External domains are inspect-only; code repair targets the authorized local fixture."
        if external
        else "Local fixture: repair allowed inside the approved scope after human approval.",
        "phases": phases,
        "handoff_order": ["jebat→kasturi", "jebat→lekir", "kasturi→lekir", "lekir→lekiu", "lekiu→tuah", "tuah→jebat"],
        "adat_flows": ADAT_FLOWS,
        "forward_rule": "Panglima forwards evidence verbatim (ids + raw excerpts); brothers never paraphrase findings; routing chatter stripped from brother context.",
        "approval_gate": "Exact file scope + SHA-256 digest (sumpah), atomically consumed once; empty scope rejected.",
        "commands": [
            f"cd {root}",
            "pnpm dev  # gelanggang :7258 + worker + fixture :3100",
            "pnpm --filter @trustpatch/core test  # deterministic checks",
            "pnpm test:adversarial  # scope-tamper + unauthorized-file guards",
        ],
        "provenance": "Local runs without Meta credentials are labeled fixture-planner, never meta-model.",
        "design_tokens": "Space Grotesk / Inter / IBM Plex Mono; --canvas #101112, --accent #D1FE17 per DESIGN.md.",
    }


@register_tool(
    "mend_handoff",
    schema={
        "type": "object",
        "properties": {
            "from_agent": {"type": "string", "description": "Sending brother (pendekar or TrustPatch name)"},
            "to_agent": {"type": "string", "description": "Receiving brother (pendekar or TrustPatch name)"},
            "artifact_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Evidence artifact ids forwarded verbatim (no transcripts)",
            },
            "note": {"type": "string", "description": "Handoff summary, max 280 chars — summary, not transcript"},
            "scope_digest": {"type": "string", "description": "SHA-256 approval scope digest; required when handing to lekiu"},
        },
        "required": ["from_agent", "to_agent"],
    },
    safety_tier="auto",
    timeout=15,
    description="Validate a Pendekar Jebat handoff against Adat flows and return the typed envelope. Rejects illegal routes, over-long notes, and tempa without sumpah. Read-only; moves no data.",
)
async def mend_handoff(
    from_agent: str,
    to_agent: str,
    artifact_ids: List[str] | None = None,
    note: str = "",
    scope_digest: str = "",
) -> Dict[str, Any]:
    src, dst = _canon(from_agent), _canon(to_agent)
    if src not in ADAT_FLOWS:
        raise ValueError(f"unknown sender {from_agent!r}; brothers: {sorted(ADAT_FLOWS)}")
    if dst not in ADAT_FLOWS:
        raise ValueError(f"unknown receiver {to_agent!r}; brothers: {sorted(ADAT_FLOWS)}")
    if dst not in ADAT_FLOWS[src]:
        raise ValueError(
            f"Adat forbids {src}→{dst}; {src} may hand off to {ADAT_FLOWS[src]}. "
            "Route via Hang Jebat (Panglima)."
        )
    note = (note or "").strip()
    if len(note) > 280:
        raise ValueError(f"handoff note is {len(note)} chars; cap 280 — summary, never transcript.")
    if dst == "lekiu" and not (scope_digest or "").strip():
        raise ValueError("tempa needs sumpah: handing to lekiu requires scope_digest.")
    return {
        "adat": "Adat Pendekar",
        "from": src,
        "to": dst,
        "artifact_ids": list(artifact_ids or []),
        "note": note,
        "scope_digest": (scope_digest or "").strip() or None,
        "at": datetime.now(timezone.utc).isoformat(),
    }
