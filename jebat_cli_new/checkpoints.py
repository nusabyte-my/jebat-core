"""Session checkpoints: snapshot files before an agent mutates them.

`file_write` overwrote in place with no backup, and `/fork` copied the
transcript but not the workspace, so a bad edit was unrecoverable. A
Checkpoint records the pre-edit content of each file touched in a session,
and /rollback restores the newest checkpoint (or a named one).

Layout, under the profile home:

    checkpoints/<session>/<n>-<name>/manifest.json
    checkpoints/<session>/<n>-<name>/files/<path with slashes flattened>

Manifest entries keep the absolute path, whether the file existed, and
its content hash, so a rollback can recreate deleted files and delete
files the edit created.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")[-80:] or "file"


class Checkpoint:
    """One snapshot: the pre-edit state of every file touched so far."""

    def __init__(self, root: Path, name: str):
        self.dir = Path(root) / name
        self.files = self.dir / "files"
        self.manifest_path = self.dir / "manifest.json"
        self.entries: list[dict] = []

    # ── capture ────────────────────────────────────────────────────────
    def capture(self, path: str | Path) -> bool:
        """Record a file's current state once. Returns False if already
        captured or unreadable (directories and binary-ish files skip)."""
        p = Path(path).expanduser().resolve()
        if any(e["path"] == str(p) for e in self.entries):
            return False
        if p.is_dir():
            return False
        existed = p.is_file()
        data = b""
        if existed:
            try:
                data = p.read_bytes()
            except OSError:
                return False
        entry = {
            "path": str(p),
            "existed": existed,
            "sha256": hashlib.sha256(data).hexdigest() if existed else "",
            "saved": "",
        }
        if existed:
            self.files.mkdir(parents=True, exist_ok=True)
            saved = self.files / _slug(str(p))
            saved.write_bytes(data)
            entry["saved"] = str(saved)
        self.entries.append(entry)
        self._write_manifest()
        return True

    def _write_manifest(self) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps({
            "name": self.dir.name,
            "created": getattr(self, "created", time.strftime("%Y-%m-%dT%H:%M:%S")),
            "entries": self.entries,
        }, indent=2))

    # ── restore ────────────────────────────────────────────────────────
    def restore(self) -> dict:
        """Put every captured file back. Newest entry wins (a file
        edited twice keeps its FIRST pre-edit state, one per path)."""
        restored, deleted, errors = 0, 0, []
        for e in self.entries:
            p = Path(e["path"])
            try:
                if e["existed"]:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(Path(e["saved"]).read_bytes())
                    restored += 1
                elif p.exists():
                    p.unlink()
                    deleted += 1
            except OSError as exc:
                errors.append(f"{p}: {exc}")
        return {"restored": restored, "deleted": deleted, "errors": errors,
                "checkpoint": self.dir.name}


def _session_dir(root: Path, session_id: str) -> Path:
    return Path(root) / _slug(session_id)


def list_checkpoints(root: Path, session_id: str) -> list[Path]:
    d = _session_dir(root, session_id)
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_dir() and (p / "manifest.json").exists())


class CheckpointManager:
    """One live checkpoint per session, created lazily on first capture."""

    def __init__(self, root: Path, session_id: str):
        self.root = Path(root)
        self.session_id = session_id
        self.current: Checkpoint | None = None

    def _next_name(self) -> str:
        n = len(list_checkpoints(self.root, self.session_id)) + 1
        return f"{n:03d}-{time.strftime('%H%M%S')}"

    def capture(self, path: str | Path) -> bool:
        """Snapshot a file before it is mutated. Cheap after the first
        capture of the same path (a no-op)."""
        if self.current is None:
            self.current = Checkpoint(_session_dir(self.root, self.session_id),
                                      self._next_name())
        return self.current.capture(path)

    def commit(self) -> Path | None:
        """Seal the live checkpoint (it is already on disk). Returns its
        directory when it holds at least one file."""
        cur = self.current
        self.current = None
        if cur is None or not cur.entries:
            return None
        return cur.dir

    def rollback(self, which: str | None = None) -> dict:
        """Restore the newest checkpoint (or one whose name matches)."""
        checkpoints = list_checkpoints(self.root, self.session_id)
        if not checkpoints:
            return {"error": "no checkpoints in this session"}
        target = checkpoints[-1]
        if which:
            matches = [c for c in checkpoints if which in c.name]
            if not matches:
                return {"error": f"no checkpoint matching {which!r}",
                        "available": [c.name for c in checkpoints]}
            target = matches[-1]
        manifest = json.loads((target / "manifest.json").read_text())
        cp = Checkpoint(target.parent, target.name)
        cp.entries = manifest.get("entries", [])
        out = cp.restore()
        # A rolled-back checkpoint is consumed: the next rollback goes one
        # step further back instead of replaying the same restore.
        try:
            (target / "manifest.json").rename(target / "manifest.restored.json")
        except OSError:
            pass
        return out
