"""Pendekar Mission harness core — shared contracts for intake, scenarios, reports, evals.

v2 combines three sources:
- DeepSeek Harness: everything-is-a-plugin (scenario JSON plugins), per-step
  trajectory trace, explicit approvals, scheduled re-runs.
- Arize harness doctrine: deterministic checks first; trace → evaluate →
  smallest change → regression. Runtime controls, not prompt wishes.
- ai-magister 5 contracts: append-only session log, loop policy, tool
  gateway (narrow allowlist), sandbox boundaries, versioned state store.

Layout per mission (workspace/runs/<mission-id>/):
  brief.json        contract: path, objective, target, auth, authority, expected
  mission.md        human checklist (LOOP TERTIB + EXPECT)
  trajectory.jsonl  trace-level append-only event log (phase/actor/action/timing)
  sumpah.md         approval record (written at angkat sumpah, never before)
  cap-mohor.md      sealed receipt (written at MOHOR)
  REPORT.md         rendered by report.py (deterministic, no model involved)
Registry (session level): workspace/runs/registry.jsonl, one line per mission.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, NoReturn, Optional
from urllib.parse import urlparse

# Windows pipes (Next.js execFile, CI logs) default to a locale codec that
# cannot encode the Adat arrows. Force UTF-8 once, here, so every CLI that
# imports this core prints safely wherever its stdout goes.
if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "workspace" / "runs"
SCENARIO_DIRS = (ROOT / "scenarios",)
REGISTRY = RUNS / "registry.jsonl"

HARNESS_VERSION = "2.0.0"

RECOMMENDED_OBJECTIVE = (
    "Recommended best-practice loop: inspect (Kasturi) → map (Lekir) → "
    "sumpah scope (Jebat) → tempa (Lekiu) → hukum (Tuah) → Cap Mohor."
)

LOOP_TERTIB = [
    "PERCEIVE → PLAN (`mend_plan`) → SUMPAH → TEMPA → HUKUM → MOHOR",
]

FORBIDDEN_PATTERNS = [
    re.compile(r"\bghp_[A-Za-z0-9_]{10,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{10,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]

SCENARIO_REQUIRED = {"id", "title", "detail", "target_type", "mode", "visibility", "expected"}
SCENARIO_OPTIONAL_DEFAULTS = {"default_target": ""}


def fail(msg: str) -> NoReturn:
    print(f"INTAKE REJECTED: {msg}", file=sys.stderr)
    raise SystemExit(2)


def ask(prompt: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    try:
        val = input(f"{prompt}{hint}: ").strip()
    except EOFError:
        return default
    return val or default


def utc_ts() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")


def validate_target(target_type: str, target: str) -> Dict[str, Any]:
    parsed = urlparse(target)
    if target_type == "website":
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            fail("website target must be an http(s) URL with a host")
        return {"url": target}
    parts = [p for p in parsed.path.split("/") if p]
    if parsed.scheme not in ("http", "https") or parsed.hostname != "github.com" or len(parts) < 2:
        fail("github targets must look like https://github.com/owner/repo")
    repo = f"{parts[0]}/{parts[1]}"
    if repo.endswith(".git"):
        repo = repo[:-4]
    return {"url": target, "repo": repo}


def check_auth(target_type: str, visibility: str, token_present: bool, where: str) -> Dict[str, Any]:
    """GitHub token policy: public needs none, private needs a user-held ghp_.

    The token VALUE is never accepted here (attestation flag only). Returns an
    auth block; fails closed when a private repo lacks attestation.
    """
    if target_type != "github":
        return {"token": "NOT-REQUIRED", "visibility": "n/a"}
    visibility = (visibility or "unknown").strip().lower()
    if visibility == "public":
        return {"token": "NOT-REQUIRED", "visibility": "public"}
    if visibility == "private" and token_present:
        return {"token": "SUPPLIED-NOT-STORED", "visibility": "private"}
    if visibility == "private":
        fail(f"{where}: private repo needs a scoped ghp_ first (public needs none). Re-run with --token-present once held.")
    fail(f"{where}: confirm visibility public|private (public needs no token, private needs ghp_).")
    raise AssertionError("unreachable")


def load_scenarios(dirs=SCENARIO_DIRS) -> List[Dict[str, Any]]:
    """Load scenario plugins: one JSON file per scenario, validated on load."""
    scenarios: List[Dict[str, Any]] = []
    seen: set = set()
    for d in dirs:
        d = Path(d)
        if not d.is_dir():
            continue
        for path in sorted(d.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                fail(f"scenario plugin {path.name} is not valid JSON: {exc}")
            missing = SCENARIO_REQUIRED - set(data)
            if missing:
                fail(f"scenario plugin {path.name} missing keys: {sorted(missing)}")
            if data["id"] in seen:
                fail(f"duplicate scenario id: {data['id']!r} (in {path.name})")
            if data["target_type"] not in ("website", "github"):
                fail(f"scenario {path.name}: bad target_type {data['target_type']!r}")
            if data["mode"] not in ("inspect", "plan", "auto"):
                fail(f"scenario {path.name}: bad mode {data['mode']!r}")
            if not isinstance(data["expected"], list):
                fail(f"scenario {path.name}: expected must be a list")
            seen.add(data["id"])
            for key, default in SCENARIO_OPTIONAL_DEFAULTS.items():
                data.setdefault(key, default)
            scenarios.append(data)
    if not scenarios:
        fail("no scenario plugins found (scenarios/*.json)")
    return scenarios


def new_brief(*, scenario: Optional[str], path: str, objective: str, target_type: str,
              target: str, repo: Optional[str], auth: Dict[str, Any],
              authority: str, mode: str, expected: List[str], ts: str) -> Dict[str, Any]:
    brief: Dict[str, Any] = {
        "harness_version": HARNESS_VERSION,
        "mission_id": f"mission-{ts}" + (f"-{scenario}" if scenario else ""),
        "ts": ts,
        "path": str(Path(path).expanduser()),
        "objective": objective.strip(),
        "target_type": target_type,
        "target": target,
        "authority": authority,
        "mode": mode,
        "adat": "Adat Pendekar (jebat→kasturi,lekir,lekiu,tuah; kasturi→jebat,lekir; lekir→jebat,lekiu; lekiu→tuah,jebat; tuah→jebat)",
        "approvals": [],
        "status": "contracted",
    }
    if scenario:
        brief["scenario"] = scenario
    if repo:
        brief["repo"] = repo
    brief["auth"] = auth
    brief["expected"] = list(expected)
    return brief


def mission_dir(brief: Dict[str, Any]) -> Path:
    return RUNS / brief["mission_id"]


def write_mission(brief: Dict[str, Any]) -> Path:
    """Persist brief + checklist + registry + contracted trajectory event."""
    mdir = mission_dir(brief)
    mdir.mkdir(parents=True, exist_ok=False)
    (mdir / "brief.json").write_text(json.dumps(brief, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    scenario_line = f"Scenario: `{brief['scenario']}`\n" if brief.get("scenario") else ""
    expect = "\n".join(f"- [ ] {kind}: observed → repaired → validated" for kind in brief.get("expected", [])) or "- [ ] none declared"
    repo_line = ""
    if brief.get("target_type") == "github":
        repo_line = f"- Repo: {brief.get('repo')} ({brief['auth']['visibility']}, token {brief['auth']['token']})\n"
    (mdir / "mission.md").write_text(
        f"# {brief['mission_id']}\n\n{scenario_line}"
        f"- Path: `{brief['path']}`\n- Objective: {brief['objective']}\n"
        f"- Target ({brief['target_type']}): {brief['target']}\n{repo_line}"
        f"- Authority: {brief['authority']}\n- Status: contracted\n\n"
        f"## EXPECT\n\n{expect}\n\n## LOOP TERTIB\n\n"
        + "".join(f"- [ ] {line}\n" for line in LOOP_TERTIB),
        encoding="utf-8",
    )
    RUNS.mkdir(parents=True, exist_ok=True)
    with REGISTRY.open("a", encoding="utf-8") as f:
        f.write(json.dumps({k: brief.get(k) for k in ("mission_id", "ts", "scenario", "target", "authority") if brief.get(k) is not None}) + "\n")
    log_event(brief["mission_id"], "intake", "harness", "contracted",
              {"target": brief["target"], "authority": brief["authority"]})
    return mdir


def log_event(mission_id: str, phase: str, actor: str, action: str, detail: Optional[Dict[str, Any]] = None, started_at: Optional[float] = None) -> Dict[str, Any]:
    """Append one trajectory span. Never raises: the trace must not kill the run."""
    event = {
        "mission_id": mission_id, "phase": phase, "actor": actor, "action": action,
        "detail": detail or {},
        "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "duration_ms": round((time.monotonic() - started_at) * 1000, 1) if started_at is not None else None,
        "harness_version": HARNESS_VERSION,
    }
    try:
        mdir = RUNS / mission_id
        mdir.mkdir(parents=True, exist_ok=True)
        with (mdir / "trajectory.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return event


REQUIRED_BRIEF_KEYS = {"harness_version", "mission_id", "ts", "path", "objective", "target_type", "target", "authority", "mode", "status"}


def validate_brief(brief: Dict[str, Any]) -> List[str]:
    """Deterministic brief checks. Returns error strings (empty = valid)."""
    errors: List[str] = []
    missing = REQUIRED_BRIEF_KEYS - set(brief)
    if missing:
        errors.append(f"missing keys: {sorted(missing)}")
        return errors
    if not brief["objective"].strip():
        errors.append("objective is empty")
    if brief["target_type"] not in ("website", "github"):
        errors.append(f"bad target_type: {brief['target_type']!r}")
    else:
        parsed = urlparse(brief["target"])
        if brief["target_type"] == "website" and (parsed.scheme not in ("http", "https") or not parsed.hostname):
            errors.append("website target must be an http(s) URL with a host")
        if brief["target_type"] == "github" and (parsed.hostname != "github.com" or len([p for p in parsed.path.split('/') if p]) < 2):
            errors.append("github target must look like https://github.com/owner/repo")
    auth = brief.get("auth", {})
    if brief["target_type"] == "github" and auth.get("token") not in ("NOT-REQUIRED", "SUPPLIED-NOT-STORED"):
        errors.append("github auth.token must be NOT-REQUIRED or SUPPLIED-NOT-STORED (never a secret value)")
    if brief.get("authority") not in ("owned", "explicit"):
        errors.append("authority must be owned or explicit")
    return errors


def scan_forbidden(root: Path) -> List[str]:
    """Fail-closed secret scan over mission artifacts. Returns hit descriptions."""
    hits: List[str] = []
    if not Path(root).is_dir():
        return hits
    for path in sorted(Path(root).rglob("*")):
        if not path.is_file() or path.suffix in {".png", ".jpg", ".jpeg", ".db", ".db-shm", ".db-wal"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="strict")
        except Exception:
            continue
        for pattern in FORBIDDEN_PATTERNS:
            if pattern.search(text):
                hits.append(f"{path}:{pattern.pattern[:24]}...")
                break
    return hits


def common_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--path", default="")
    ap.add_argument("--authority", choices=["owned", "explicit", "none"], default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--non-interactive", action="store_true")
