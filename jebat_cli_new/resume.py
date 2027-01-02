"""`/resume` — session picker (codex/claude-code style).

Lists recent sessions from ~/.jebat/sessions/session_*.json with previews and
restores the chosen conversation into the live REPL.
"""

from __future__ import annotations

import json
import hashlib
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

def _sessions_dir() -> Path:
    """Read the live constant: --profile rebinds it after import."""
    from jebat_cli_new import jebat as _jebat

    return _jebat.SESSIONS_DIR


def _location():
    project = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()[:16]
    try:
        head = subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], timeout=1, capture_output=True)
        branch = head.stdout.strip() if head.returncode == 0 else b''
    except (OSError, subprocess.TimeoutExpired):
        branch = b''
    return project, hashlib.sha256(branch).hexdigest()[:16]


def session_path(*, fork=False):
    from datetime import datetime
    project, branch = _location()
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    suffix = '_fork' if fork else ''
    return _sessions_dir() / f'session_{stamp}_{project}_{branch}{suffix}.json'


def _sessions() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    files = sorted(_sessions_dir().glob("session_*.json"), reverse=True)
    if not files:
        return []
    project, branch = _location()

    def rank(path):
        if f'_{project}_{branch}' in path.stem:
            return 0
        return 1 if f'_{project}_' in path.stem else 2

    for f in sorted(files, key=rank):
        if len(out) == 10:
            break
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, list):
            continue
        first_user = next(
            (m.get("content", "") for m in data if isinstance(m, dict) and m.get("role") == "user"),
            "",
        )
        preview = " ".join(str(first_user).split())[:64] or "(no user turns)"
        out.append(
            {
                "file": f,
                "name": f.stem,
                "age_s": time.time() - f.stat().st_mtime,
                "turns": sum(isinstance(m, dict) and 'role' in m for m in data),
                "scope": ('This branch', 'This project', 'Other or older')[rank(f)],
                "preview": preview,
            }
        )
    return out


def _age_label(seconds: float) -> str:
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


def pick() -> Optional[Tuple[Path, List[Dict[str, str]]]]:
    """Render the picker; returns (path, messages) or None."""
    sessions = _sessions()
    if not sessions:
        print("  No saved sessions found.")
        return None
    print("  Recent sessions:")
    for i, s in enumerate(sessions, 1):
        print(f"   {i:>2}. [{_age_label(s['age_s']):>7}] {s['turns']:>3} turns · {s['preview']}")
    try:
        raw = input("  resume # (blank = cancel): ").strip()
    except (KeyboardInterrupt, EOFError):
        print()
        return None
    if not raw.isdigit() or not (1 <= int(raw) <= len(sessions)):
        print("  Cancelled.")
        return None
    chosen = sessions[int(raw) - 1]
    try:
        data = json.loads(chosen["file"].read_text(encoding="utf-8"))
        return chosen["file"], [m for m in data if isinstance(m, dict) and "role" in m]
    except Exception as exc:
        print(f"  Failed to load session: {exc}")
        return None


def load_by_id(session_id: str) -> Optional[Tuple[Path, List[Dict[str, str]]]]:
    """Partial-match load without the interactive picker."""
    for f in sorted(_sessions_dir().glob("session_*.json"), reverse=True):
        if session_id in f.name or session_id in f.stem:
            data = json.loads(f.read_text(encoding="utf-8"))
            return f, [m for m in data if isinstance(m, dict) and "role" in m]
    return None


def model_of(path: Path) -> str:
    """The model a session ran with ("" for older sessions without one)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return ""
    for row in data:
        if isinstance(row, dict) and row.get("meta") == "model":
            return str(row.get("model") or "")
    return ""
