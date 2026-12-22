"""Session log derived from the ledger.

The ledger already records every durable fact of a run (plan, tool calls,
gate verdicts, the final verdict) in one hash-chained append-only file.
Keeping a second session store meant resume, fork and reports could
disagree about what happened. This module derives the conversation from
the ledger instead:

    derive(run_id)   -> the model-visible history of a run
    fork(run_id)     -> a new workspace whose ledger holds the prefix
    export(run_id)   -> a transcript (markdown) built from the same rows

Nothing here writes to the source ledger: fork copies verified rows into
a fresh chain, so the original evidence stays untouched.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, List

from .ledger import Ledger, canonical, sha

# Ledger actions that carry conversation, in the order the model saw them.
_ROLE_OF_ACTION = {
    "plan": "planner",
    "execute": "worker",
}


def _rows(root: Path) -> List[dict]:
    path = Path(root) / "state" / "ledger.ndjson"
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def _run_rows(root: Path, run_id: str) -> List[dict]:
    return [r for r in _rows(root) if (r.get("metadata") or {}).get("run_id") == run_id]


def derive(root: Path, run_id: str) -> List[Dict[str, Any]]:
    """The model-visible history of one run, oldest first.

    Each entry is {role, action, actor, summary}. The ledger stores hashes,
    not payloads, so this is the *shape* of what happened (who did what,
    in what order), which is what resume needs to rebuild context.
    """
    history = []
    for r in _run_rows(root, run_id):
        action = r.get("action", "")
        actor = r.get("actor", "")
        if action in ("run.start", "run.verdict"):
            continue
        role = _ROLE_OF_ACTION.get(action, "system")
        if action.startswith("gate.") or action == "verdict":
            role = "judge"
        history.append({
            "role": role,
            "action": action,
            "actor": actor,
            "parent": r.get("parent_id"),
            "summary": f"{actor}: {action}",
        })
    return history


def list_runs(root: Path) -> List[dict]:
    """Every run in the ledger with its verdict and row count, newest first."""
    runs: Dict[str, dict] = {}
    for r in _rows(root):
        meta = r.get("metadata") or {}
        run_id = meta.get("run_id")
        if not run_id:
            continue
        entry = runs.setdefault(run_id, {"run_id": run_id, "rows": 0, "verdict": "",
                                        "domain": meta.get("domain", "")})
        entry["rows"] += 1
        if meta.get("verdict"):
            entry["verdict"] = meta["verdict"]
    return sorted(runs.values(), key=lambda e: e["rows"], reverse=True)


def fork(root: Path, run_id: str, dest: Path) -> Dict[str, Any]:
    """Copy a run's prefix into a new workspace, as a valid chain.

    The copied rows keep their content and order but are re-chained from
    genesis, because a prefix of a chain cannot verify against the
    original's first prev_hash. The mission file is copied too, so the fork
    can be resumed immediately. Returns {dest, rows, run_id}.
    """
    source_rows = _run_rows(root, run_id)
    if not source_rows:
        return {"error": f"no ledger rows for run {run_id}"}
    dest = Path(dest)
    ledger = Ledger(dest)
    prev = ledger.last
    copied = 0
    for r in source_rows:
        rec = {k: v for k, v in r.items() if k != "hash"}
        rec["prev_hash"] = prev
        rec["metadata"] = {**(rec.get("metadata") or {}), "forked_from": run_id}
        rec["hash"] = sha(canonical(rec))
        with ledger.path.open("a") as f:
            f.write(canonical(rec) + "\n")
        prev = rec["hash"]
        ledger.last = prev
        copied += 1
    mission = Path(root) / "mission.md"
    if mission.exists():
        shutil.copy2(mission, dest / "mission.md")
    criteria = Path(root) / "eval_criteria.json"
    if criteria.exists():
        shutil.copy2(criteria, dest / "eval_criteria.json")
    ok, broken = Ledger(dest).verify()
    return {"dest": str(dest), "rows": copied, "run_id": run_id,
            "chain_ok": ok, "broken_at": broken}


def export(root: Path, run_id: str) -> str:
    """A markdown transcript for one run, built from the ledger rows."""
    rows = _run_rows(root, run_id)
    if not rows:
        return f"# Run {run_id}\n\n(no ledger rows)\n"
    verdict = next((r["metadata"].get("verdict") for r in rows
                    if r.get("metadata", {}).get("verdict")), "")
    lines = [f"# Run {run_id}", "", f"**Verdict:** {verdict or 'advisory'}", ""]
    lines.append("| # | actor | action | parent |")
    lines.append("|---|---|---|---|")
    for i, r in enumerate(rows, 1):
        lines.append(f"| {i} | {r.get('actor','')} | `{r.get('action','')}` | {r.get('parent_id') or ''} |")
    lines += ["", "Ledger chain:", ""]
    ok, broken = Ledger(root).verify()
    lines.append(f"- verified: {ok}" + ("" if ok else f" (broken at row {broken})"))
    lines.append(f"- hash chain: {rows[-1].get('hash', '')[:16]}…")
    return "\n".join(lines) + "\n"
