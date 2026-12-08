"""Pendekar Mission intake gate — ask everything BEFORE the mission starts.

Thin CLI over harness.py (shared contracts, trajectory, registry).
No mission runs without a contracted brief. Refusals exit 2 with a reason.
`--dry-run` prints the plan and writes nothing. A GitHub token VALUE is never
accepted here (ps/history leak) — only `--token-present` attests the user
holds one; the brief records SUPPLIED-NOT-STORED, never the secret.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import (  # noqa: E402
    RECOMMENDED_OBJECTIVE,
    ask,
    check_auth,
    common_args,
    fail,
    new_brief,
    utc_ts,
    validate_target,
    write_mission,
)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pendekar Mission intake gate")
    common_args(ap)
    ap.add_argument("--objective", default="")
    ap.add_argument("--recommended", action="store_true")
    ap.add_argument("--target-type", choices=["website", "github"], default="")
    ap.add_argument("--target", default="")
    ap.add_argument("--visibility", choices=["public", "private", "unknown"], default="")
    ap.add_argument("--token-present", action="store_true")
    ns = ap.parse_args(argv)
    inter = not ns.non_interactive

    path = ns.path or (ask("Mission path (project root)", "D:/Jebat") if inter else "")
    if not path or not Path(path).expanduser().is_dir():
        fail(f"path is not a directory: {path!r}")

    if ns.recommended:
        objective = RECOMMENDED_OBJECTIVE
    else:
        objective = ns.objective or (ask("Objective", "RECOMMENDED=best-practice loop") if inter else "")
        if objective in ("", "RECOMMENDED=best-practice loop", "recommended", "best"):
            objective = RECOMMENDED_OBJECTIVE if (inter or ns.objective == "") else ns.objective
    if not objective.strip():
        fail("objective is required (or pass --recommended)")

    target_type = ns.target_type or (ask("Target type (website/github)", "website") if inter else "")
    if target_type not in ("website", "github"):
        fail("target_type must be website or github")
    target = ns.target or (ask("Target URL", "http://127.0.0.1:3100") if inter else "")
    if not target:
        fail("target URL is required")
    tinfo = validate_target(target_type, target)

    visibility = ns.visibility or (ask("Repo visibility public/private (github only, else -)", "public" if target_type == "github" else "-") if inter else "")
    auth = check_auth(target_type, visibility, ns.token_present, "intake")

    authority = ns.authority or (ask("Authority owned/explicit (none aborts)", "owned") if inter else "")
    if authority not in ("owned", "explicit"):
        fail("authority must be owned or explicit — no mission without scope")

    ts = utc_ts()
    brief = new_brief(scenario=None, path=path, objective=objective, target_type=target_type,
                      target=target, repo=tinfo.get("repo"), auth=auth, authority=authority,
                      mode="auto", expected=[], ts=ts)
    if ns.dry_run:
        print(json.dumps(brief, indent=2, ensure_ascii=False))
        print("DRY-RUN: nothing written.")
        return 0
    mdir = write_mission(brief)
    print(f"CONTRACTED: {mdir}")
    print(f"NEXT: mend_plan(objective={objective.strip()[:60]!r}, target_url={target!r}, target_type={target_type!r})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
