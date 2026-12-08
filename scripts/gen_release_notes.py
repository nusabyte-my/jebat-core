#!/usr/bin/env python3
"""Write release notes for the README from git's own record.

Run from the repo root:

    python scripts/gen_release_notes.py            # since the last tag (or whole history)
    python scripts/gen_release_notes.py --since v8.5.0
    python scripts/gen_release_notes.py --limit 40  # how many commits at most

It groups commits by their conventional prefix into what a reader cares about
(Added / Fixed / Changed / Docs / Other), drops merges and noise, and prints
Markdown ready to paste under the README's release-notes heading. It reads git
only -- no network, no build.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import OrderedDict

GROUPS = OrderedDict(
    [
        ("feat", ("Added", "### Added")),
        ("fix", ("Fixed", "### Fixed")),
        ("refactor", ("Changed", "### Changed")),
        ("perf", ("Changed", "### Changed")),
        ("docs", ("Docs", "### Docs")),
    ]
)
OTHER = ("Other", "### Other")


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def last_tag() -> str | None:
    try:
        return _git("describe", "--tags", "--abbrev=0") or None
    except subprocess.CalledProcessError:
        return None


def commits(since: str | None, limit: int) -> list[str]:
    rev = f"{since}..HEAD" if since else "HEAD"
    raw = _git("log", rev, "--no-merges", f"-n{limit}", "--pretty=format:%s")
    return [line for line in raw.splitlines() if line.strip()]


def group(subjects: list[str]) -> OrderedDict[str, list[str]]:
    buckets: dict[str, list[str]] = OrderedDict((title, []) for _, (title, _) in GROUPS.items())
    buckets[OTHER[0]] = []
    for subject in subjects:
        subject = subject.strip().rstrip('"')  # git subjects can end on a quote from a revert
        head, _, rest = subject.partition(":")
        kind = head.split("(")[0].strip().lower()
        text = rest.strip() or subject
        if kind == "revert":
            text = "reverted: " + text.strip().strip('"')
            kind = "revert"
        title = GROUPS.get(kind, None)
        bucket = buckets[title[0] if title else OTHER[0]]
        if text not in bucket:  # repeats (the news bot's refreshes) say nothing twice
            bucket.append(text)
    return OrderedDict((k, v) for k, v in buckets.items() if v)


def markdown(groups: OrderedDict[str, list[str]], since: str | None) -> str:
    heading_of = {title: heading for _, (title, heading) in GROUPS.items()}
    heading_of[OTHER[0]] = OTHER[1]
    range_note = f" since {since}" if since else ""
    lines = [f"## Release notes{range_note}", ""]
    for title, items in groups.items():
        lines.append(heading_of[title])
        lines.extend(f"- {item}" for item in items)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", help="git rev to start after (default: the last tag)")
    parser.add_argument("--limit", type=int, default=200, help="most commits to read")
    parser.add_argument("--out", help="write here instead of stdout")
    args = parser.parse_args(argv)

    since = args.since or last_tag()
    subjects = commits(since, args.limit)
    text = markdown(group(subjects), since)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {len(subjects)} commits to {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
