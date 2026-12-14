"""`jebat wiki` — read-only views over the persistent markdown wiki."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Sequence


def run_wiki_command(tokens: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="jebat wiki", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    lint = sub.add_parser("lint", help="Report orphan pages, broken [[wikilinks]] and stale pages; changes nothing")
    lint.add_argument("--stale-days", type=int, default=180)
    search = sub.add_parser("search", help="Search pages (fulltext, semantic or hybrid)")
    search.add_argument("query")
    search.add_argument("--mode", choices=["fulltext", "semantic", "hybrid"], default="hybrid")
    search.add_argument("--top-k", type=int, default=10)
    listing = sub.add_parser("list", help="List pages")
    listing.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(list(tokens))

    from jebat.features.wiki import wiki

    async def invoke():
        if args.action == "lint":
            return await wiki.wiki_lint(stale_days=args.stale_days)
        if args.action == "search":
            return await wiki.wiki_search(args.query, mode=args.mode, top_k=args.top_k)
        return await wiki.wiki_list(limit=args.limit)

    try:
        result = asyncio.run(invoke())
    except (ValueError, TypeError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
    return 0
