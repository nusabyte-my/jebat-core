"""Render a deterministic mission report (no model involved).

Reads brief.json + trajectory.jsonl + cap-mohor.md (if sealed) and prints a
Full-report markdown: outcome, expectations, approvals, trajectory, Mohor.
`--write` also saves it as REPORT.md in the mission dir.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import RUNS, fail  # noqa: E402


def load_trajectory(mdir: Path) -> list:
    path = mdir / "trajectory.jsonl"
    if not path.is_file():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except Exception:
            continue
    return events


def render(mdir: Path) -> str:
    brief_path = mdir / "brief.json"
    if not brief_path.is_file():
        fail(f"no brief.json in {mdir}")
    brief = json.loads(brief_path.read_text(encoding="utf-8"))
    events = load_trajectory(mdir)
    mohor_path = mdir / "cap-mohor.md"
    mohor = mohor_path.read_text(encoding="utf-8") if mohor_path.is_file() else None
    approved = brief.get("approvals") or []
    lines = [
        f"# Mission report — {brief['mission_id']}",
        "",
        f"- Objective: {brief['objective']}",
        f"- Target ({brief['target_type']}): {brief['target']}",
        f"- Authority: {brief['authority']} · Mode: {brief.get('mode', 'auto')} · Status: {brief.get('status')}",
        f"- Harness: v{brief.get('harness_version', '?')}",
        "",
        "## EXPECT",
        "",
    ]
    for kind in brief.get("expected", []) or ["none declared"]:
        lines.append(f"- [ ] {kind}: observed → repaired → validated")
    lines += ["", "## Approvals (sumpah)", "", ]
    if approved:
        for entry in approved:
            lines.append(f"- {entry.get('at', '?')}: {entry.get('decision', '?')} — digest `{entry.get('scope_digest', '?')}` by {entry.get('approver', 'human')}")
    else:
        lines.append("- none recorded — tempa requires angkat sumpah first")
    lines += ["", "## Trajectory", ""]
    if events:
        lines.append("| at | phase | actor | action | detail |")
        lines.append("|---|---|---|---|---|")
        for event in events:
            detail = json.dumps(event.get("detail", {}), ensure_ascii=False)[:160]
            lines.append(f"| {event.get('at', '?')} | {event.get('phase', '?')} | {event.get('actor', '?')} | {event.get('action', '?')} | {detail} |")
    else:
        lines.append("No trajectory spans recorded yet.")
    lines += ["", "## Cap Mohor", ""]
    lines.append(mohor.strip() if mohor else "_Not sealed yet — write cap-mohor.md at MOHOR._")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Render a deterministic mission report")
    ap.add_argument("mission_id", help="mission-<ts>[-<scenario>] directory under workspace/runs/")
    ap.add_argument("--write", action="store_true", help="also save as REPORT.md in the mission dir")
    ap.add_argument("--runs", default=str(RUNS))
    ns = ap.parse_args(argv)
    mdir = Path(ns.runs) / ns.mission_id
    if not mdir.is_dir():
        fail(f"unknown mission: {ns.mission_id}")
    text = render(mdir)
    if ns.write:
        (mdir / "REPORT.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
