"""Compute plane: sandbox_create / command_run / file_edit / preview_create.

The BoxCompute answer, sovereign edition (WARKAH-GTM.md §3): a clean
four-tool surface over pluggable backends —

- local    : the bot-box (bubblewrap) on this host — default, $0
- ssh      : BYO-VPS over SSH (MausBot hardening: key-only, no stored
             passwords, operator's own host; persistence = the VM stays)
- (post-launch: E2B/Daytona/Crabbox burst adapters)

Every operation returns the verdict-shaped record and is recorded by
the caller into the hash-chained ledger. The plane owns NO state
beyond the box directories; a lease is a directory + a note, and the
bot-box's walls (own PID/net namespace, env allowlist) are the
isolation.
"""
from __future__ import annotations

import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import bot_box

LEASES_DIR = "compute"
LEASE_TTL_S = 6 * 3600  # v0: leases expire in the registry, not enforced


def _lease_dir(root: Path, lease_id: str) -> Path:
    safe = "".join(c for c in lease_id if c.isalnum() or c in "-_")[:48]
    if not safe:
        raise ValueError("bad lease id")
    return root / LEASES_DIR / safe


class ComputePlane:
    """Four-tool sandbox surface over local + ssh backends."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.leases: dict[str, dict[str, Any]] = {}

    def status(self) -> dict:
        st = bot_box.status()
        return {
            "compute": "bwrap" if st.ok else "off",
            "reason": st.reason,
            "backends": ["local", "ssh"],
            "leases": len(self.leases),
        }

    # ── sandbox_create ───────────────────────────────────────────────
    def sandbox_create(self, name: str | None = None, backend: str = "local",
                       **kwargs: Any) -> dict:
        """Create a sandbox lease. Local = a bot-box context directory."""
        import secrets

        lease_id = name or f"sbx{secrets.token_hex(3)}"
        if backend not in ("local", "ssh"):
            return {"error": f"unknown backend: {backend}"}
        if backend == "local":
            st = bot_box.status()
            if not st.ok:
                return {"error": f"local backend off: {st.reason}"}
            box = bot_box.Box(self.root, lease_id)
            box._prepare()
            self.leases[lease_id] = {
                "id": lease_id, "backend": "local",
                "created": time.time(), "box": box,
                "home": str(box.home), "work": str(box.work),
            }
            return {"ok": True, "lease": lease_id, "backend": "local",
                    "work": str(box.work)}
        # ssh backend: the lease records the target; the operator's key
        # does the auth (never stored here).
        host = kwargs.get("host", "")
        user = kwargs.get("user", "root")
        if not host:
            return {"error": "ssh backend needs host="}
        self.leases[lease_id] = {
            "id": lease_id, "backend": "ssh", "created": time.time(),
            "host": host, "user": user,
        }
        return {"ok": True, "lease": lease_id, "backend": "ssh",
                "host": f"{user}@{host}"}

    def _lease(self, lease_id: str) -> dict:
        lease = self.leases.get(lease_id)
        if not lease:
            return {"error": f"unknown lease: {lease_id}"}
        return lease

    # ── command_run ──────────────────────────────────────────────────
    def command_run(self, lease_id: str, command: str, timeout: int = 60) -> dict:
        lease = self._lease(lease_id)
        if "error" in lease:
            return lease
        if lease["backend"] == "local":
            return lease["box"].shell(command, timeout=timeout)
        # ssh: run on the operator's host. StrictHostKeyChecking=accept-new
        # (first-use TOFU); keys come from the operator's ssh-agent/config.
        cmd = ["ssh", "-o", "StrictHostKeyChecking=accept-new",
               "-o", "BatchMode=yes",
               f"{lease['user']}@{lease['host']}", command]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout,
                                  text=True, errors="replace")
            return {"ok": proc.returncode == 0, "rc": proc.returncode,
                    "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:],
                    "timed_out": False}
        except subprocess.TimeoutExpired:
            return {"ok": False, "rc": 124, "stdout": "", "stderr":
                    f"ssh timeout after {timeout}s", "timed_out": True}
        except OSError as exc:
            return {"ok": False, "rc": 255, "stdout": "", "stderr":
                    f"ssh failed: {exc}", "timed_out": False}

    # ── file_edit ────────────────────────────────────────────────────
    def file_edit(self, lease_id: str, path: str, content: str) -> dict:
        """Write a file INSIDE the lease's work dir only.

        Path traversal out of the sandbox workspace is refused — the
        host filesystem is not writable through the plane.
        """
        lease = self._lease(lease_id)
        if "error" in lease:
            return lease
        if lease["backend"] != "local":
            return {"error": "file_edit over ssh: use command_run with a heredoc"}
        work = Path(lease["work"])
        target = (work / path).resolve()
        if not str(target).startswith(str(work.resolve())):
            return {"error": f"path escapes sandbox: {path}"}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        return {"ok": True, "path": str(target), "bytes": len(content)}

    def file_read(self, lease_id: str, path: str) -> dict:
        lease = self._lease(lease_id)
        if "error" in lease:
            return lease
        if lease["backend"] != "local":
            return {"error": "file_read over ssh: use command_run"}
        work = Path(lease["work"])
        target = (work / path).resolve()
        if not str(target).startswith(str(work.resolve())):
            return {"error": f"path escapes sandbox: {path}"}
        if not target.exists():
            return {"error": f"no such file: {path}"}
        return {"ok": True, "path": str(target),
                "content": target.read_text(errors="replace")[:10000]}

    # ── preview_create ───────────────────────────────────────────────
    def preview_create(self, lease_id: str, html: str) -> dict:
        """Write a preview HTML file into the lease work dir.

        v0 delivers a file path (served later by the web client's static
        route); no port is opened, nothing is exposed — the preview is
        an artifact, not a listener.
        """
        lease = self._lease(lease_id)
        if "error" in lease:
            return lease
        if lease["backend"] != "local":
            return {"error": "preview_create is local-only in v0"}
        work = Path(lease["work"])
        preview = work / "preview.html"
        preview.write_text(html)
        return {"ok": True, "path": str(preview)}

    def destroy(self, lease_id: str) -> dict:
        lease = self.leases.pop(lease_id, None)
        if not lease:
            return {"error": f"unknown lease: {lease_id}"}
        if lease["backend"] == "local":
            import shutil as _sh
            _sh.rmtree(lease["box"].box_dir, ignore_errors=True)
        return {"ok": True, "destroyed": lease_id}
