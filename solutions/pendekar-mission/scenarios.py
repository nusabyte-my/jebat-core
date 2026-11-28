"""Pendekar Mission scenario generator — pick a scenario, answer its questions, get missions.

Thin CLI over harness.py. Scenarios are plugins (scenarios/*.json): pick one,
answer what it asks, and each contracted brief carries the scenario id plus
`expected` finding kinds so a run can be graded against what was promised.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import (  # noqa: E402
    ask,
    check_auth,
    common_args,
    fail,
    load_scenarios,
    new_brief,
    utc_ts,
    validate_target,
    write_mission,
)


def pick_interactive(scenarios: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    print("Pendekar Mission scenarios:")
    for i, scn in enumerate(scenarios, 1):
        print(f"  {i}. {scn['id']} — {scn['title']}")
    raw = ask("Pick numbers (comma), 'all' for fixture-local, or id", "4")
    if raw.strip().lower() == "all":
        return [s for s in scenarios if s.get("default_target")]
    by_id = {s["id"]: s for s in scenarios}
    picks: List[Dict[str, Any]] = []
    for token in raw.replace(",", " ").split():
        if token.isdigit() and 1 <= int(token) <= len(scenarios):
            picks.append(scenarios[int(token) - 1])
        elif token in by_id:
            picks.append(by_id[token])
        else:
            fail(f"unknown scenario: {token!r} (try --list)")
    if not picks:
        fail("no scenario picked")
    return picks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pendekar Mission scenario generator")
    common_args(ap)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--scenario", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--target", default="")
    ap.add_argument("--visibility", choices=["public", "private", "unknown"], default="")
    ap.add_argument("--token-present", action="store_true")
    ns = ap.parse_args(argv)
    inter = not ns.non_interactive
    scenarios = load_scenarios()

    if ns.list:
        for scn in scenarios:
            print(f"{scn['id']:20s} [{scn['target_type']:7s}] {scn['title']} (expect: {', '.join(scn['expected'])})")
        return 0

    if ns.all:
        picks = [s for s in scenarios if s.get("default_target")]
    elif ns.scenario:
        by_id = {s["id"]: s for s in scenarios}
        if ns.scenario not in by_id:
            fail(f"unknown scenario: {ns.scenario!r} (try --list)")
        picks = [by_id[ns.scenario]]
    elif inter:
        picks = pick_interactive(scenarios)
    else:
        fail("--scenario ID or --all is required in non-interactive mode")

    path = ns.path or (ask("Mission path (project root)", "D:/Jebat") if inter else "")
    if not path or not Path(path).expanduser().is_dir():
        fail(f"path is not a directory: {path!r}")
    authority = ns.authority or (ask("Authority owned/explicit (none aborts)", "owned") if inter else "")
    if authority not in ("owned", "explicit"):
        fail("authority must be owned or explicit — no mission without scope")

    ts = utc_ts()
    briefs: List[Dict[str, Any]] = []
    for scn in picks:
        target = ns.target or scn.get("default_target") or (ask(f"Target for {scn['id']}") if inter else "")
        if not target:
            fail(f"scenario {scn['id']}: target URL is required")
        tinfo = validate_target(scn["target_type"], target)
        visibility = ns.visibility or scn.get("visibility") or ""
        if scn["target_type"] == "github" and not visibility and inter:
            visibility = ask("Repo visibility public/private", "public")
        auth = check_auth(scn["target_type"], visibility, ns.token_present, f"scenario {scn['id']}")
        briefs.append(new_brief(scenario=scn["id"], path=path,
                                objective=f"{scn['title']} — {scn['detail']}",
                                target_type=scn["target_type"], target=target,
                                repo=tinfo.get("repo"), auth=auth, authority=authority,
                                mode=scn["mode"], expected=scn["expected"], ts=ts))
    if ns.dry_run:
        print(json.dumps(briefs, indent=2, ensure_ascii=False))
        print(f"DRY-RUN: {len(briefs)} mission(s), nothing written.")
        return 0
    for brief in briefs:
        mdir = write_mission(brief)
        print(f"CONTRACTED: {mdir} (expect: {', '.join(brief['expected'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
