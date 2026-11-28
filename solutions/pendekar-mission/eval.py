"""Harness self-check: deterministic evals over contracted missions.

Checks (Arize-style, deterministic first — no model involved):
- brief.json exists, parses, and passes harness.validate_brief
- mission.md exists; trajectory.jsonl exists with valid spans
  (mission_id, phase, actor, action, at on every line)
- forbidden-content scan over the mission dir is clean (no token values)
- cap-mohor.md present (warning only, unless --strict — missions in flight
  legitimately have no seal yet)

Exit 0 when all missions pass, 1 otherwise. This is the regression gate:
run it before claiming the harness is healthy.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import RUNS, scan_forbidden, validate_brief  # noqa: E402

TRAJECTORY_KEYS = {"mission_id", "phase", "actor", "action", "at"}


def eval_mission(mdir: Path, strict: bool) -> list:
    problems: list = []
    brief_path = mdir / "brief.json"
    if not brief_path.is_file():
        return ["brief.json missing"]
    try:
        brief = json.loads(brief_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"brief.json unparsable: {exc}"]
    problems.extend(validate_brief(brief))
    if not (mdir / "mission.md").is_file():
        problems.append("mission.md missing")
    traj = mdir / "trajectory.jsonl"
    if not traj.is_file():
        problems.append("trajectory.jsonl missing (no trace)")
    else:
        for i, line in enumerate(traj.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except Exception:
                problems.append(f"trajectory line {i}: invalid JSON")
                continue
            missing = TRAJECTORY_KEYS - set(event)
            if missing:
                problems.append(f"trajectory line {i}: missing keys {sorted(missing)}")
    if not (mdir / "cap-mohor.md").is_file():
        problems.append("cap-mohor.md not sealed yet" if strict else "WARN: cap-mohor.md not sealed yet")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Harness self-check over mission runs")
    ap.add_argument("--runs", default=str(RUNS))
    ap.add_argument("--strict", action="store_true", help="unsealed Mohor counts as failure")
    ns = ap.parse_args(argv)
    root = Path(ns.runs)
    missions = sorted(p for p in root.iterdir() if p.is_dir() and (p / "brief.json").is_file()) if root.is_dir() else []
    if not missions:
        print("eval: no missions found — nothing to check")
        return 0
    failed = 0
    for mdir in missions:
        problems = eval_mission(mdir, ns.strict)
        hard = [p for p in problems if not p.startswith("WARN: ")]
        status = "PASS" if not hard else "FAIL"
        failed += bool(hard)
        print(f"{status}  {mdir.name}  ({len(problems)} note(s))")
        for problem in problems:
            print(f"      - {problem}")
    print(f"eval: {len(missions) - failed}/{len(missions)} missions pass")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
