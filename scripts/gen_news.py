#!/usr/bin/env python3
"""Generate the news pages from assets/news.json -- one page per item, and the index.

Run from the repo root:

    python scripts/gen_news.py

It writes:

    news/index.html            every lane, newest first, with filters that live in the URL
    news/<lane>/<slug>.html    one page per item (permalink, source, body)
    news/feed.xml              RSS for the editorial lanes (CVE stays on the index)

The bot that refreshes assets/news.json only has to run this after it writes: the
pages are generated, never hand-edited. Lane filters are ?lane=news on the index;
each entry page keeps the same shell so a shared link looks like the rest.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "assets" / "news.json"
OUT = ROOT / "news"

# The lanes of the feed, in the order the index shows them.
LANES = (
    ("news", "News"),
    ("ai", "AI"),
    ("tools", "Tools"),
    ("ideas", "Ideas"),
    ("hands_on", "Hands-on"),
    ("cve", "CVE"),
)

STYLE = """
:root{--paper:#F7F4EE;--card:#FFFFFF;--ink:#141816;--slate:#5B6560;--line:rgba(20,24,22,.10);
--copper:#C97A40;--pucuk:#2F6F55;--mono:'IBM Plex Mono',ui-monospace,monospace;
--display:'Poppins',sans-serif;--body:'Lato',system-ui,sans-serif}
*,*::before,*::after{margin:0;padding:0;box-sizing:border-box}
body{background:var(--paper);color:var(--ink);font-family:var(--body);line-height:1.6}
a{color:inherit}
.wrap{max-width:860px;margin:0 auto;padding:32px 24px 64px}
.top{display:flex;align-items:center;justify-content:space-between;gap:16px;
border-bottom:1px solid var(--line);padding-bottom:16px;margin-bottom:24px}
.brand{font-family:var(--display);font-weight:600;font-size:20px;text-decoration:none;display:flex;align-items:center;gap:8px}
.brand i{font-style:normal;color:var(--copper)}
.top nav a{font-family:var(--mono);font-size:12px;color:var(--slate);text-decoration:none;margin-left:16px}
.top nav a:hover{color:var(--ink)}
.lanes{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:24px}
.lanes a{font-family:var(--mono);font-size:11px;letter-spacing:.06em;text-transform:uppercase;
padding:5px 10px;border:1px solid var(--line);border-radius:999px;text-decoration:none;color:var(--slate);background:var(--card)}
.lanes a.on{background:var(--ink);color:var(--paper);border-color:var(--ink)}
.day{font-family:var(--mono);font-size:11px;letter-spacing:.08em;text-transform:uppercase;
color:var(--slate);padding:18px 0 4px;border-bottom:1px solid var(--line)}
.cve-row a.id{color:var(--ink);text-decoration:none;font-family:var(--mono);font-size:12px}
.cve-row a.id:hover{color:var(--copper);text-decoration:underline}
.entry{border-bottom:1px solid var(--line);padding:16px 0}
.entry h2{font-family:var(--display);font-size:17px;font-weight:600;line-height:1.35}
.entry h2 a{text-decoration:none}
.entry h2 a:hover{color:var(--copper)}
.meta{font-family:var(--mono);font-size:11px;color:var(--slate);margin:4px 0 6px;display:flex;gap:10px;flex-wrap:wrap}
.meta .lane{color:var(--copper);text-transform:uppercase;letter-spacing:.08em}
.summary{font-size:14.5px;color:var(--slate)}
.summary a.more{color:var(--pucuk);text-decoration:none;font-family:var(--mono);font-size:12px;margin-left:4px}
.cve-row{display:grid;grid-template-columns:110px 1fr auto;gap:12px;align-items:baseline;
font-family:var(--mono);font-size:12px;padding:8px 0;border-bottom:1px dotted var(--line)}
.cve-row .id{color:var(--copper)}
.cve-row .prod{color:var(--slate);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cve-row time{color:var(--slate)}
article h1{font-family:var(--display);font-size:26px;line-height:1.3;margin:8px 0 12px}
article .meta{margin-bottom:16px}
blockquote{border-left:3px solid var(--copper);margin:16px 0;padding:4px 0 4px 16px;color:var(--slate)}
.source{font-family:var(--mono);font-size:12px;margin-top:24px}
.source a{color:var(--pucuk);text-decoration:none}
.back{font-family:var(--mono);font-size:12px;text-decoration:none;color:var(--slate);display:inline-block;margin-bottom:8px}
.back:hover{color:var(--ink)}
.nothing{color:var(--slate);padding:24px 0}
footer{margin-top:32px;padding-top:16px;border-top:1px solid var(--line);
font-family:var(--mono);font-size:11px;color:var(--slate);display:flex;justify-content:space-between}
@media(max-width:640px){.cve-row{grid-template-columns:1fr}.top nav a{margin-left:8px}}
"""


def esc(text) -> str:
    return html.escape(str(text or ""))


def slug(title: str, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")
    return (s[:60].rstrip("-") or fallback)


def page(title: str, body: str, canonical: str = "", depth: int = 1) -> str:
    """One page. [depth] is how many folders below the repo root it lives in:
    1 for news/index.html (so ../ is the site root), 2 for news/<lane>/... ."""
    up = "../" * depth
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{esc(title)}</title>
<meta name="description" content="JEBAT news: AI, tools, ideas and CVEs, from the sovereign AI workstation." />
<meta property="og:title" content="{esc(title)}" />
<meta property="og:site_name" content="JEBAT" />
<meta property="og:type" content="website" />
<meta property="og:image" content="https://jebat.online/assets/Jebat-Transparent.png" />
<meta name="twitter:card" content="summary_large_image" />
<link rel="icon" type="image/png" href="{up}assets/favicon.png" />
{lens_link(canonical)}<style>{STYLE}</style>
</head>
<body>
<div class="wrap">
<header class="top">
  <a class="brand" href="{up}index.html"><i>&#9670;</i> JEBAT</a>
  <nav><a href="{up}news/index.html">news</a><a href="{up}docs.html">docs</a><a href="{up}index.html">home</a><a href="{up}news/feed.xml">rss</a></nav>
</header>
{body}
<footer><span>JEBAT &middot; NusaByte</span><span>generated by scripts/gen_news.py</span></footer>
</div>
</body>
</html>
"""


def lens_link(canonical: str) -> str:
    return f'<link rel="canonical" href="{esc(canonical)}" />\n' if canonical else ""


def item_slug(lane: str, item: dict, n: int) -> str:
    return slug(item.get("title", ""), f"{lane}-{n}")


def index_page(feed: dict, lane_filter: str = "") -> str:
    """The index (or one lane's index).

    The chips link to real pages -- news/index.html and news/<lane>/index.html --
    because index.html?lane=x filters nothing on a static page. When
    [lane_filter] is set the page is that lane's own index, one level down.
    """
    up = "../" if lane_filter else ""
    lanes = [(key, label, feed.get(key) or []) for key, label in LANES]
    chips = [f'<a href="{up}index.html" class="' + ("" if lane_filter else "on") + '">All</a>']
    for key, label, items in lanes:
        on = "on" if key == lane_filter else ""
        chips.append(f'<a href="{up}{key}/index.html" class="{on}">{label} ({len(items)})</a>')
    body = ['<main>', f'<h1 style="font-family:var(--display);font-size:24px;margin-bottom:8px">Latest</h1>',
            f'<p class="meta">updated {esc(feed.get("updated", "").replace("T", " ")[:16])} UTC</p>',
            '<div class="lanes">' + "".join(chips) + "</div>"]
    shown = 0
    for key, label, items in lanes:
        if lane_filter and key != lane_filter:
            continue
        if key == "cve":
            for item in items:
                body.append(
                    f'<div class="cve-row"><a class="id" href="https://nvd.nist.gov/vuln/detail/{esc(item.get("id"))}" target="_blank" rel="noopener">{esc(item.get("id"))}</a>'
                    f'<span class="prod" title="{esc(item.get("desc"))}">{esc(item.get("product"))}</span>'
                    f'<time datetime="{esc(item.get("added"))}">{esc(item.get("added"))}</time></div>'
                )
                shown += 1
            continue
        shown_day = ""
        for n, item in enumerate(items, 1):
            # A lane index lives in its lane's folder, so its entries are siblings;
            # the main index is one level up and needs the lane prefix.
            href = f'{"" if lane_filter else key + "/"}{item_slug(key, item, n)}.html'
            day = (item.get("date") or "")[:10]
            if day and day != shown_day:
                shown_day = day
                body.append(f'<h2 class="day">{esc(day)}</h2>')
            body.append(
                f'<article class="entry"><h2><a href="{href}">{esc(item.get("title"))}</a></h2>'
                f'<div class="meta"><span class="lane">{label}</span><time datetime="{esc(item.get("date"))}">{esc(item.get("date"))}</time>'
                f'<span>{esc(item.get("source"))}</span></div>'
                f'<p class="summary">{esc(item.get("summary"))}<a class="more" href="{href}">read &rarr;</a></p></article>'
            )
            shown += 1
    if not shown:
        body.append('<p class="nothing">Nothing in this lane yet.</p>')
    body.append("</main>")
    if lane_filter:
        label = dict(LANES).get(lane_filter, lane_filter)
        return page(
            f"JEBAT news -- {label}",
            "\n".join(body),
            f"https://jebat.online/news/{lane_filter}/index.html",
            depth=2,
        )
    return page("JEBAT news -- AI, tools, ideas, CVEs", "\n".join(body), "https://jebat.online/news/index.html")


def entry_page(lane: str, label: str, item: dict, n: int) -> str:
    href = f"{lane}/{item_slug(lane, item, n)}.html"
    body = [
        '<main><article>',
        '<a class="back" href="../index.html">&larr; all news</a>',
        f'<h1>{esc(item.get("title"))}</h1>',
        f'<div class="meta"><span class="lane">{label}</span><time datetime="{esc(item.get("date"))}">{esc(item.get("date"))}</time>'
        f'<span>{esc(item.get("source"))}</span></div>',
    ]
    if item.get("summary"):
        body.append(f'<p>{esc(item["summary"])}</p>')
    if item.get("quote"):
        body.append(f'<blockquote>{esc(item["quote"])}</blockquote>')
    if item.get("url"):
        body.append(f'<p class="source">source: <a href="{esc(item["url"])}" target="_blank" rel="noopener">{esc(item["source"] or item["url"])} &nearr;</a></p>')
    body += ["</article></main>"]
    return page(f'{item.get("title", "JEBAT news")} -- JEBAT', "\n".join(body),
                f"https://jebat.online/news/{href}", depth=2)


def rss(feed: dict) -> str:
    """RSS 2.0 for the editorial lanes, newest first, 40 items at most."""
    items: list[tuple[str, dict, str, str]] = []
    for key, label in LANES:
        if key == "cve":
            continue
        for n, item in enumerate(feed.get(key) or [], 1):
            items.append((item.get("date", ""), item, key, label))
    items.sort(key=lambda row: row[0], reverse=True)
    entries = []
    for date, item, key, label in items[:40]:
        link = f"https://jebat.online/news/{key}/{item_slug(key, item, (feed.get(key) or []).index(item) + 1)}.html"
        entries.append(
            "  <item>\n"
            f"    <title>{esc(item.get('title'))}</title>\n"
            f"    <link>{esc(link)}</link>\n"
            f"    <guid isPermaLink=\"true\">{esc(link)}</guid>\n"
            f"    <category>{esc(label)}</category>\n"
            f"    <pubDate>{_rfc822(date)}</pubDate>\n"
            f"    <description>{esc(item.get('summary'))}</description>\n"
            "  </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0"><channel>\n'
        "  <title>JEBAT news</title>\n"
        "  <link>https://jebat.online/news/index.html</link>\n"
        "  <description>AI, tools, ideas and CVEs from the sovereign AI workstation.</description>\n"
        f"  <lastBuildDate>{_rfc822(feed.get('updated', ''))}</lastBuildDate>\n"
        + "\n".join(entries)
        + "\n</channel></rss>\n"
    )


def _rfc822(stamp: str) -> str:
    try:
        dt = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    except ValueError:
        dt = datetime.now(timezone.utc)


def news_sitemap(feed: dict) -> str:
    """A sitemap for the news tree: index, lane indexes and every entry page.

    The main sitemap.xml is hand-kept and never listed news/, so the search
    engines only saw the landing. Generated here, the dates stay real.
    """
    def lastmod(item: dict | None) -> str:
        raw = (item or {}).get("date") or (item or {}).get("published") or ""
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            return datetime.now(timezone.utc).date().isoformat()

    today = datetime.now(timezone.utc).date().isoformat()
    urls = [("https://jebat.online/news/index.html", today)]
    for key, _label in LANES:
        urls.append((f"https://jebat.online/news/{key}/index.html", today))
        if key == "cve":
            continue
        for n, item in enumerate(feed.get(key) or [], 1):
            urls.append((f"https://jebat.online/news/{key}/{item_slug(key, item, n)}.html", lastmod(item)))
    entries = "\n".join(
        f"  <url><loc>{html.escape(loc)}</loc><lastmod>{mod}</lastmod></url>" for loc, mod in urls
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n"
        "</urlset>\n"
    )


def main() -> int:
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    written = 0
    for key, label in LANES:
        folder = OUT / key
        folder.mkdir(exist_ok=True)
        if key == "cve":
            continue
        keep = {f"{item_slug(key, item, n)}.html" for n, item in enumerate(feed.get(key) or [], 1)} | {"index.html"}
        for stale in folder.glob("*.html"):
            if stale.name not in keep:
                stale.unlink()  # the item is gone from the feed; its page would rot
        for n, item in enumerate(feed.get(key) or [], 1):
            (folder / f"{item_slug(key, item, n)}.html").write_text(entry_page(key, label, item, n), encoding="utf-8")
            written += 1
    (OUT / "index.html").write_text(index_page(feed), encoding="utf-8")
    for key, _label in LANES:
        (OUT / key / "index.html").write_text(index_page(feed, lane_filter=key), encoding="utf-8")
    (OUT / "feed.xml").write_text(rss(feed), encoding="utf-8")
    (OUT / "sitemap.xml").write_text(news_sitemap(feed), encoding="utf-8")
    print(f"wrote news/index.html, six lane indexes, news/feed.xml and {written} entry page(s) under {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
