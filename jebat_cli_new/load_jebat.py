"""JEBAT startup loading, release checks, and update guidance."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from jebat_cli_new import __version__

RELEASE_URL = "https://api.github.com/repos/nusabyte-my/jebat-core/releases/latest"
# The runtime is distributed through the npm launcher; the registry is the
# one source that is always current when no GitHub release exists yet.
NPM_URL = "https://registry.npmjs.org/@nusabyte/jebat/latest"
CACHE_TTL = 3600


def cache_path() -> Path:
    return Path.home() / ".jebat" / "latest-release.json"


def _get_json(url: str, timeout: float, headers: Optional[Dict[str, str]] = None) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "JEBAT-CLI", **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_latest_release(timeout: float = 3.0) -> Optional[Dict[str, Any]]:
    """The newest published version, from the first source that answers.

    GitHub releases first (they carry notes and a link), then the npm
    registry (always current for the launcher). No source answering returns
    None and the caller falls back to the cache -- an update notice must never
    be a reason the app fails to start.
    """
    try:
        data = _get_json(RELEASE_URL, timeout, {"Accept": "application/vnd.github+json"})
        return {
            "version": str(data.get("tag_name", "")).lstrip("v"),
            "name": data.get("name") or data.get("tag_name"),
            "url": data.get("html_url"),
            "published_at": data.get("published_at"),
            "body": data.get("body") or "",
            "source": "github",
            "checked_at": time.time(),
        }
    except Exception:
        pass
    data = _get_json(NPM_URL, timeout)
    version = str(data.get("version", ""))
    return {
        "version": version,
        "name": f"@nusabyte/jebat {version}",
        "url": "https://www.npmjs.com/package/@nusabyte/jebat",
        "published_at": None,
        "body": "",
        "source": "npm",
        "checked_at": time.time(),
    }


def latest_release(*, allow_network: bool = True, refresh: bool = False) -> Optional[Dict[str, Any]]:
    path = cache_path()
    cached = None
    if path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            cached = None
    if not isinstance(cached, dict) or not isinstance(cached.get("version"), str):
        cached = None
    if not allow_network:
        return cached
    checked = (cached or {}).get("checked_at")
    if not refresh and isinstance(checked, (int, float)) and time.time() - checked < CACHE_TTL:
        return cached
    try:
        release = fetch_latest_release()
        if not release or not re.fullmatch(r"\d+\.\d+\.\d+", release["version"]):
            raise ValueError("invalid version")
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return dict(cached, cached=True) if cached else None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(release, indent=2), encoding="utf-8")
    except OSError:
        pass
    return release


def update_summary(current: str = __version__, release: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    current_parts = tuple(int(part) for part in current.split(".") if part.isdigit())
    latest = release.get("version") if release else None
    latest_parts = tuple(int(part) for part in latest.split(".") if part.isdigit()) if latest else None
    return {
        "current": current,
        "latest": latest,
        "update_available": bool(latest_parts and latest_parts > current_parts),
        "release": release,
    }


@lru_cache(maxsize=1)
def release_notes() -> dict[str, list[str]]:
    path = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}
    notes = {}
    section = "Overview"
    current = False
    for line in text.splitlines():
        if line.startswith("## "):
            if current:
                break
            current = line[3:].partition(" ")[0].strip("[]v") == __version__
        elif current and line.startswith("### "):
            section = line[4:].strip()
        elif current and line.strip() and not line.startswith("#"):
            clean = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", line)
            note = clean.removeprefix("- ").replace("**", "").replace("`", "")
            notes.setdefault(section, []).append(note)
    return notes


def cli_section(notes):
    return next((title for title in notes if title.partition(" ")[0].lower() == "cli"), None)


def changelog_topics():
    return {re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"): title for title in release_notes()}


class Startup:
    def __init__(self, mcp):
        self.mcp = mcp
        self.invalidate = None
        self.update = "Checking for updates…"
        if os.environ.get("JEBAT_NO_UPDATE_CHECK") == "1":
            self.update = "Update check disabled"
        else:
            threading.Thread(target=self._check, name="update-check", daemon=True).start()

    def _check(self):
        try:
            release = latest_release(refresh=True)
            summary = update_summary(release=release)
            if not release:
                self.update = "Update check unavailable"
            elif release.get("cached"):
                self.update = f"Offline · last known release v{summary['latest']}"
            elif summary["update_available"]:
                self.update = f"Update available: v{summary['latest']} · jebat load-jebat"
            elif summary["latest"] == __version__:
                self.update = "Up to date"
            else:
                self.update = f"Latest published v{summary['latest']}"
        except Exception:
            self.update = "Update check unavailable"
        invalidate = self.invalidate
        if invalidate:
            invalidate()

    def report(self, width: int, *, brief=False) -> str:
        from jebat_cli_new.theme import C, USE_COLOR, _fit_label, theme

        reset = C.RESET if USE_COLOR else ""
        title = f"What's new · v{__version__}"
        if width < len(title) + 19:
            title = f"v{__version__}"
        rows = [f"  {theme.accent}{title}{reset}  {_fit_label(self.update, width - len(title) - 5)}"]
        if not brief:
            notes = release_notes()
            section = cli_section(notes)
            label = "/changelog"
            if section:
                change = notes[section][0]
                count = len(notes[section])
                summary = "1 CLI change" if count == 1 else f"{count} CLI changes"
                if _fit_label(change, width - 17) == change:
                    summary = change
            else:
                summary = "Release notes"
            if width < len(summary) + 17:
                rows.append(f"  {theme.accent}{label}{reset}")
            else:
                rows.append(f"  {summary}  {theme.accent}{label}{reset}")
        rows.append(f"  {theme.accent}MCP{reset}  {_fit_label(self.mcp.summary(), width - 8)}")
        return "\n".join(rows)


def load_jebat(*, check_latest: bool = False, interactive: bool = False) -> Dict[str, Any]:
    """Load startup context and report the latest release without forcing updates."""
    from jebat_cli_new.mcp_bridge import ConsoleMCP

    with ConsoleMCP() as mcp:
        summary = update_summary(__version__, latest_release(refresh=True) if check_latest else None)
        mcp.ready.wait(timeout=8)
        summary["mcp"] = mcp.summary()
    print(f"JEBAT {summary['current']} loaded")
    print(f"MCP: {summary['mcp']}")
    if summary["latest"]:
        release = summary["release"]
        print(f"Latest: {release.get('name')} ({summary['latest']})")
        if release.get("url"):
            print(f"Release: {release['url']}")
        if release.get("cached"):
            print("Offline: showing the last known release.")
        elif summary["update_available"]:
            print(f"Update available: {summary['current']} → {summary['latest']}")
            print("Update: python -m pip install -e .")
            if interactive and sys.stdin.isatty() and sys.stdout.isatty():
                answer = input("Update now? [y/N] ").strip().lower()
                if answer in {"y", "yes"}:
                    result = subprocess.run([sys.executable, "-m", "pip", "install", "-e", "."], check=False)
                    summary["update_exit_code"] = result.returncode
        else:
            print("You are on the latest release.")
    else:
        print("Latest release information unavailable (offline or API unavailable).")
    return summary


def main() -> int:
    load_jebat()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
