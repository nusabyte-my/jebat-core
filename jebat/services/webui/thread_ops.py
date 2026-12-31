"""Thread metadata and per-thread workspace actions for the WebUI.

A *thread* is the WebUI's conversation record with the control-plane fields a
remote session needs: which workspace it is bound to, which model/role and
harness config it uses, and whether it is pinned or archived.

Workspace actions (diff, commit, rollback) run against ``thread["cwd"]`` when
it is set, otherwise the server's current directory. Commit and rollback are
explicit calls only — nothing here auto-commits or auto-pushes, and ``pr`` is
a separate explicit call that never pushes by itself.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Fields a thread carries beyond the conversation's id/title/messages. Old
# conversations gain these lazily on first write, so the JSON stays readable.
THREAD_FIELDS = {
    "cwd": "",
    "worktree_id": "",
    "provider": "",
    "model": "",
    "role": "",
    "harness": "",
    "pinned": False,
    "archived": False,
    "no_tools": False,
    "plan_mode": False,
    "tools": [],
}


def ensure_thread_fields(conversation: Dict[str, Any]) -> Dict[str, Any]:
    for key, default in THREAD_FIELDS.items():
        if key not in conversation:
            conversation[key] = list(default) if isinstance(default, list) else default
    return conversation


def thread_summary(conversation: Dict[str, Any]) -> Dict[str, Any]:
    """The list-view record: everything the sidebar needs, no messages."""
    ensure_thread_fields(conversation)
    return {
        "id": conversation["id"],
        "title": conversation.get("title") or "New conversation",
        "created_at": conversation.get("created_at", ""),
        "updated_at": conversation.get("updated_at", ""),
        "message_count": len(conversation.get("messages", [])),
        "cwd": conversation.get("cwd", ""),
        "worktree_id": conversation.get("worktree_id", ""),
        "provider": conversation.get("provider", ""),
        "model": conversation.get("model", ""),
        "role": conversation.get("role", ""),
        "harness": conversation.get("harness", ""),
        "pinned": bool(conversation.get("pinned")),
        "archived": bool(conversation.get("archived")),
        "user_id": conversation.get("user_id", "webui"),
    }


# ── workspace actions ──────────────────────────────────────────────────────

def _cwd(cwd: str | None) -> Path:
    return Path(cwd) if cwd else Path.cwd()


def _git(cwd: Path, args: List[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=timeout
    )


def workspace_diff(cwd: str | None) -> Dict[str, Any]:
    """Status + unified diff, including untracked files (intent-to-add first)."""
    root = _cwd(cwd)
    if not (root / ".git").exists() and not (root.is_dir() and (root / ".git")).exists():
        # Still allow a repo whose .git lives in a parent (a subdirectory).
        if _git(root, ["rev-parse", "--is-inside-work-tree"]).returncode != 0:
            return {"is_repo": False, "cwd": str(root), "status": [], "diff": ""}
    changed = _git(root, ["status", "--porcelain=v1", "-z"])
    entries: List[Dict[str, str]] = []
    if changed.returncode == 0:
        for item in changed.stdout.split("\0"):
            if not item:
                continue
            code, name = item[:2], item[3:]
            entries.append({"status": code.strip(), "path": name})
    # Untracked files do not appear in `git diff`; intent-to-add makes them
    # show up without staging content.
    untracked = [e["path"] for e in entries if e["status"] == "??"]
    if untracked:
        _git(root, ["add", "--intent-to-add", "--", *untracked])
    diff = _git(root, ["diff"])
    return {
        "is_repo": True,
        "cwd": str(root),
        "status": entries,
        "diff": diff.stdout if diff.returncode == 0 else "",
        "diff_error": "" if diff.returncode == 0 else diff.stderr.strip(),
    }


def workspace_commit(cwd: str | None, message: str) -> Dict[str, Any]:
    """Commit the staged/working changes. Never pushes."""
    root = _cwd(cwd)
    message = (message or "").strip()
    if not message:
        return {"ok": False, "error": "commit_message_required"}
    add = _git(root, ["add", "-A"])
    if add.returncode != 0:
        return {"ok": False, "error": add.stderr.strip() or "git_add_failed"}
    commit = _git(root, ["commit", "-m", message])
    if commit.returncode != 0:
        return {"ok": False, "error": commit.stderr.strip() or "git_commit_failed"}
    head = _git(root, ["rev-parse", "--short", "HEAD"])
    return {"ok": True, "commit": head.stdout.strip()}


def workspace_pr(cwd: str | None, title: str, body: str = "") -> Dict[str, Any]:
    """Open a PR with `gh` if present. Never pushes on its own."""
    import shutil

    gcd = shutil.which("gh")
    if not gcd:
        return {"ok": False, "error": "gh_not_installed"}
    root = _cwd(cwd)
    args = ["pr", "create", "--title", title or "JEBAT change"]
    if body:
        args += ["--body", body]
    proc = _git(root, args)
    if proc.returncode != 0:
        return {"ok": False, "error": proc.stderr.strip() or "gh_pr_failed"}
    return {"ok": True, "url": proc.stdout.strip()}


def workspace_rollback(cwd: str | None, checkpoint_id: str = "") -> Dict[str, Any]:
    """Restore a checkpoint recorded by the CLI's checkpoint manager.

    Checkpoints live under the CLI home (``~/.jebat/checkpoints/<session>``);
    ``checkpoint_id`` may be a session id or a checkpoint name within the most
    recently modified session. Explicit action only.
    """
    root = _cwd(cwd)
    try:
        from jebat_cli_new.checkpoints import CheckpointManager, list_checkpoints
    except Exception as exc:  # noqa: BLE001 -- report, never crash the request
        return {"ok": False, "error": f"checkpoints unavailable: {exc}"}
    base = Path(os.environ.get("JEBAT_HOME") or Path.home() / ".jebat") / "checkpoints"
    if not base.is_dir():
        return {"ok": False, "error": "no_checkpoints"}
    sessions = [p for p in base.iterdir() if p.is_dir()]
    if checkpoint_id:
        preferred = [p for p in sessions if p.name == checkpoint_id or checkpoint_id in p.name]
        sessions = preferred or sessions
    if not sessions:
        return {"ok": False, "error": "no_checkpoints"}
    sessions.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    session = sessions[0]
    if not list_checkpoints(session.parent, session.name):
        return {"ok": False, "error": "no_checkpoints"}
    manager = CheckpointManager(session.parent, session.name)
    which = checkpoint_id if checkpoint_id and checkpoint_id != session.name else None
    try:
        result = manager.rollback(which)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    if isinstance(result, dict) and result.get("error"):
        return {"ok": False, "error": result["error"]}
    return {"ok": True, "restored": result}


# ── host registry (saved workspaces) ───────────────────────────────────────

def _hosts_path() -> Path:
    return Path.home() / ".jebat" / "webui-hosts.json"


def list_hosts() -> List[Dict[str, Any]]:
    """Saved, allowlisted host/workspace entries. Metadata only, no secrets."""
    import json

    try:
        data = json.loads(_hosts_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or not isinstance(data.get("hosts"), list):
        return []
    return [h for h in data["hosts"] if isinstance(h, dict) and h.get("id")]


def register_host(host_id: str, kind: str, host: str, path: str, label: str = "") -> Dict[str, Any]:
    """Add or replace a host by id. Only http(s) URLs and absolute paths."""
    import json
    import urllib.parse

    host_id = (host_id or "").strip()[:64]
    if not host_id:
        raise ValueError("host id is required")
    kind = (kind or "local").strip().lower()
    if kind not in ("local", "ssh", "tailscale", "http"):
        raise ValueError(f"unknown host kind: {kind}")
    entry = {"id": host_id, "kind": kind, "host": (host or "").strip(),
             "path": (path or "").strip(), "label": (label or "").strip()}
    if kind in ("http",):
        parsed = urllib.parse.urlsplit(entry["host"])
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("http hosts must be an http(s) URL")
    hosts = [h for h in list_hosts() if h.get("id") != host_id]
    hosts.append(entry)
    _hosts_path().parent.mkdir(parents=True, exist_ok=True)
    _hosts_path().write_text(json.dumps({"hosts": hosts}), encoding="utf-8")
    return entry


def host_probe(entry: Dict[str, Any], timeout: float = 2.0) -> Dict[str, Any]:
    """Reachability of a saved host. Never shells out: http is a GET /health,
    ssh/tailscale are checked with a bounded socket connect."""
    import socket
    import urllib.request

    kind = entry.get("kind", "local")
    target = entry.get("host", "")
    if kind == "local":
        import os

        return {"ok": os.path.isdir(entry.get("path") or "") or os.path.isdir("."), "detail": "path"}
    if kind == "http":
        try:
            with urllib.request.urlopen(target + "/health", timeout=timeout) as resp:
                return {"ok": resp.status == 200, "detail": f"http {resp.status}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": str(exc)}
    if kind in ("ssh", "tailscale"):
        hostname = target.split(":", 1)[0]
        if not hostname:
            return {"ok": False, "detail": "empty host"}
        try:
            socket.create_connection((hostname, 22), timeout=timeout).close()
            return {"ok": True, "detail": "tcp 22"}
        except OSError as exc:
            return {"ok": False, "detail": str(exc)}
    return {"ok": False, "detail": "unknown kind"}


# ── Thread search + backend tool-policy enforcement (T6/T15) ───────────────

def search_threads(conversations: dict, query: str = "", cwd: str = "",
                   model: str = "", pinned: bool = False,
                   include_archived: bool = False) -> List[Dict[str, Any]]:
    """Filter threads by title, message text, workspace, model or pin state."""
    needle = (query or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for conversation in conversations.values():
        ensure_thread_fields(conversation)
        if not include_archived and conversation.get("archived"):
            continue
        if pinned and not conversation.get("pinned"):
            continue
        if cwd and conversation.get("cwd") != cwd:
            continue
        if model and conversation.get("model") != model:
            continue
        if needle:
            haystack = " ".join([
                str(conversation.get("title") or ""),
                " ".join(str(m.get("content") or "") for m in conversation.get("messages", []) if isinstance(m, dict)),
            ]).lower()
            if needle not in haystack:
                continue
        out.append(thread_summary(conversation))
    return out


def thread_tool_policy(conversation: Dict[str, Any]) -> Tuple[bool, Optional[List[str]]]:
    """The backend's answer to "may this thread call this tool".

    Returns (plan_mode, allowlist) where the allowlist is None for
    unrestricted, [] for no tools, or an explicit list. ``plan_mode`` is
    read-only: callers that write must be refused by the caller.
    """
    ensure_thread_fields(conversation)
    if conversation.get("no_tools"):
        return bool(conversation.get("plan_mode")), []
    tools = conversation.get("tools")
    if isinstance(tools, list) and tools:
        return bool(conversation.get("plan_mode")), [str(t) for t in tools]
    return bool(conversation.get("plan_mode")), None


def check_tool_call(conversation: Dict[str, Any], tool_name: str) -> Tuple[bool, str]:
    """(allowed, denial_reason) for one tool invocation in a thread."""
    plan_mode, allowlist = thread_tool_policy(conversation)
    if allowlist is None:
        return True, ""
    if tool_name not in allowlist:
        return False, (
            f"TOOL_DENIED[{tool_name}]: not in this thread's tool policy. "
            f"Allowed: {', '.join(allowlist) or 'none'}."
        )
    if plan_mode and tool_name.split("_")[0] in ("write", "edit", "commit", "delete", "run"):
        return False, f"TOOL_DENIED[{tool_name}]: plan mode is read-only."
    return True, ""


def load_workspace_bundle(cwd: str) -> Dict[str, Any]:
    """AGENTS.md + skill hints a workspace brings to a thread (backend)."""
    root = Path(cwd) if cwd else Path.cwd()
    agents_md = ""
    for name in ("AGENTS.md", "CLAUDE.md"):
        candidate = root / name
        try:
            if candidate.is_file():
                agents_md = candidate.read_text(encoding="utf-8", errors="replace")[:8000]
                break
        except OSError:
            continue
    skills: List[str] = []
    skills_dir = root / "skills"
    if skills_dir.is_dir():
        try:
            skills = sorted(p.name for p in skills_dir.iterdir() if p.is_dir())[:100]
        except OSError:
            skills = []
    return {"cwd": str(root), "agents_md": agents_md, "agents_md_present": bool(agents_md),
            "skills_dir": skills}
