"""Harness² harnessing-level recursion: the L2 harness library.

The experience library (google-research/harness2 core/library.py
pattern, our shape): when a Penyerang-edited run PASSES, the adopted
diff + a lesson are written under

    memory/L2/harnesses/<domain>/harnesses/<run>/HARNESS.json  the diff
    memory/L2/harnesses/<domain>/EXPERIENCE.md                 why + when

A domain is the mission shape class (v0: the failed gate names —
'has_answer+quality' style, deterministic from the run). Retrieval is
by construction: a domain directory only ever holds same-shape
entries, so lookup is a directory read, not a search.

On run start the engine pre-applies the newest adopted diff for the
run's domain — the improvement harness carried forward, exactly the
Harness² recursion.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:48] or "x"


def domain_key(failed_gate_names: list[str]) -> str:
    """Domain = the gate-set signature that failed (deterministic)."""
    return _slug("+".join(sorted(failed_gate_names or ["ungated"])))


def library_root(memory_root: Path) -> Path:
    return Path(memory_root) / "L2" / "harnesses"


def record(root: Path, domain: str, edit: dict, lesson: str,
           run_id: str) -> dict | None:
    """Write an adopted harness diff + EXPERIENCE.md line. Called ONLY
    after a run that (a) used a Penyerang edit and (b) PASSED."""
    d = library_root(root) / domain
    h_dir = d / "harnesses" / (run_id or _slug(time.strftime("%H%M%S")))
    try:
        h_dir.mkdir(parents=True, exist_ok=True)
        (h_dir / "HARNESS.json").write_text(json.dumps(edit, indent=2))
        with (d / "EXPERIENCE.md").open("a") as f:
            f.write(f"\n## {time.strftime('%Y-%m-%d %H:%M')} — {run_id}\n"
                    f"- edit: {edit.get('component')}/{edit.get('target')}: "
                    f"{str(edit.get('change'))[:120]}\n"
                    f"- lesson: {lesson.strip()[:400]}\n"
                    f"- why: gates {domain} failed twice; the probe passed\n")
        return {"domain": domain, "path": str(h_dir / "HARNESS.json")}
    except OSError:
        return None


def retrieve(root: Path, domain: str) -> dict | None:
    """Newest adopted diff for the domain (by mtime), or None.
    Retrieval by construction — same domain dir, newest file."""
    d = library_root(root) / domain / "harnesses"
    if not d.is_dir():
        return None
    candidates = sorted(d.glob("*/HARNESS.json"), key=lambda p: p.stat().st_mtime)
    if not candidates:
        return None
    try:
        return json.loads(candidates[-1].read_text())
    except (OSError, ValueError):
        return None


def experience(root: Path, domain: str) -> str:
    """The domain's EXPERIENCE.md text (empty when none)."""
    p = library_root(root) / domain / "EXPERIENCE.md"
    try:
        return p.read_text()[:4000]
    except OSError:
        return ""
