"""Record real JEBAT CLI sessions for the site.

Runs each command with this checkout's own CLI (.venv/bin/jebat, so the output shows the version
being released) in a fresh, empty HOME, so no personal config, keys or history can appear.

Writes:
  assets/jebat-session.json       timed events for the terminal replay on the homepage
  assets/jebat-cli-captures.json  the tabbed captures under it (status, workflow, teams, learning)

The replay in assets/jebat-buffer.js shows each command whole, then streams its output with the
recorded timings. It never types.

Run: python3 scripts/site/record_session.py
"""
import json
import os
import selectors
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SESSION_OUT = ROOT / "assets" / "jebat-session.json"
CAPTURES_OUT = ROOT / "assets" / "jebat-cli-captures.json"
REPLAY = ["jebat --version", "jebat status", "jebat workflow list"]
CAPTURES = {"status": "jebat status", "workflow": "jebat workflow list",
            "teams": "jebat agentix teams", "learning": "jebat learning --help"}
ENVIRONMENT = "fresh empty home folder, no providers configured, no network keys"


def run(cmd, env):
    p = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=env["HOME"])
    sel = selectors.DefaultSelector()
    sel.register(p.stdout, selectors.EVENT_READ)
    t0 = time.monotonic()
    events = []
    while True:
        if not sel.select(timeout=0.05):
            if p.poll() is not None:
                break
            continue
        chunk = os.read(p.stdout.fileno(), 4096)
        if not chunk:
            break
        events.append([round(time.monotonic() - t0, 3), chunk.decode("utf-8", "replace")])
    p.wait(timeout=60)
    if p.returncode != 0:
        raise SystemExit(f"{cmd} exited {p.returncode}: {''.join(t for _, t in events)[:300]}")
    return events


def main():
    local = ROOT / ".venv" / "bin" / "jebat"
    jebat = str(local) if local.exists() else shutil.which("jebat")
    if not jebat:
        raise SystemExit("no jebat CLI found")
    home = Path(tempfile.mkdtemp(prefix="jebat-rec-"))
    env = {"HOME": str(home), "PATH": f"{Path(jebat).parent}:/usr/bin:/bin", "TERM": "dumb", "NO_COLOR": "1", "LANG": "C.UTF-8"}
    try:
        steps = [{"cmd": c, "events": run(c, env)} for c in REPLAY]
        caps = {k: {"command": c, "output": "".join(t for _, t in run(c, env)).rstrip("\n")} for k, c in CAPTURES.items()}
    finally:
        shutil.rmtree(home, ignore_errors=True)
    now = datetime.now(timezone.utc)
    SESSION_OUT.write_text(json.dumps({"recorded": now.strftime("%Y-%m-%d %H:%M UTC"), "environment": ENVIRONMENT, "steps": steps},
                                      ensure_ascii=False, indent=1) + "\n")
    CAPTURES_OUT.write_text(json.dumps({"captured_on": now.strftime("%Y-%m-%d"), "environment": ENVIRONMENT, "commands": caps},
                                       ensure_ascii=False, indent=1) + "\n")
    for s in steps:
        print(f"$ {s['cmd']}\n{''.join(t for _, t in s['events'])[:300]}")
    print("captures:", ", ".join(caps))


if __name__ == "__main__":
    main()
