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

# The pages use the same Neovim shell as the rest of the site (scripts/site/build.py), so a
# refreshed feed never brings back the old look.
import sys as _sys  # noqa: E402
_sys.path.insert(0, str(ROOT / "scripts" / "site"))
import build as site  # noqa: E402

LANE_FILE = {"news": "news", "ai": "ai", "tools": "tools", "ideas": "ideas", "hands_on": "hands_on", "cve": "cve"}


# Emoji in third-party headlines would show up as icons in the editor chrome; the words stay.
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\U0001F000-\U0001F2FF\uFE0F\u200d]")


def esc(text) -> str:
    return html.escape(EMOJI.sub("", str(text or "")).strip())


def slug(title: str, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")
    return (s[:60].rstrip("-") or fallback)


def page(title: str, body: str, canonical: str = "", depth: int = 1, file: str = "news/README.md",
         desc: str = "Security news, exploited CVEs, AI, tools and ideas, refreshed on a schedule and linked to the source.",
         jsonld: str = "") -> str:
    """One page in the site shell. [depth] is how many folders below the repo root it lives in:
    1 for news/index.html, 2 for news/<lane>/... ."""
    P = "../" * depth
    return site.SHELL.format(
        title=esc(title), desc=esc(desc), url=esc(canonical or "https://jebat.online/news/"), ogtype="article", P=P, jsonld=jsonld,
        tabline=site.tabline("news", P), tree=site.tree_html(P, "news", None), crumb="/" + file.rsplit("/", 1)[0],
        file=esc(file), content=body, footer=site.footer(P), chrome=site.chrome(f"~/jebat/{file}", P),
    ).replace("<title>" + esc(title) + " | JEBAT</title>", "<title>" + esc(title) + "</title>")


def buf(sid: str, file: str, inner: str, label: str = "") -> str:
    lab = f' aria-labelledby="{sid}-title"' if label else ""
    return (f'    <section class="buf" id="{sid}" data-file="{esc(file)}"{lab}>\n      <div class="md">\n{inner}\n      </div>\n    </section>')


def mk(text: str) -> str:
    return f'<span class="mk" aria-hidden="true">{text}</span>'


def ld_script(obj: dict) -> str:
    return '<script type="application/ld+json">\n' + json.dumps(obj, ensure_ascii=False, indent=1) + "\n</script>\n"


def collection_ld(feed: dict, lane_filter: str) -> str:
    """CollectionPage + ItemList for the news index and each lane index (AEO/rich results)."""
    lanes = [(k, l, feed.get(k) or []) for k, l in LANES if (not lane_filter or k == lane_filter)]
    url = f"https://jebat.online/news/{lane_filter}/index.html" if lane_filter else "https://jebat.online/news/index.html"
    name = f"JEBAT news: {dict(LANES).get(lane_filter, lane_filter).lower()}" if lane_filter else "JEBAT news: security, CVEs, AI, tools, ideas"
    items = []
    for key, label, its in lanes:
        for n, it in enumerate(its[:15], 1):
            if key == "cve":
                items.append({"@type": "ListItem", "url": f"https://nvd.nist.gov/vuln/detail/{it.get('id','')}",
                              "name": f"{it.get('id','')} {it.get('product','')} {it.get('name','')}".strip()})
            else:
                items.append({"@type": "ListItem", "position": len(items) + 1,
                              "url": f"https://jebat.online/news/{key}/{item_slug(key, it, n)}.html",
                              "name": it.get("title", "")})
    return ld_script({"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "name": name, "url": url, "inLanguage": "en",
         "isPartOf": {"@type": "WebSite", "name": "JEBAT", "url": "https://jebat.online/"},
         "dateModified": (feed.get("updated") or "")[:10]},
        {"@type": "ItemList", "name": name, "url": url, "itemListElement": items[:60]}]})


def lens_link(canonical: str) -> str:
    return f'<link rel="canonical" href="{esc(canonical)}" />\n' if canonical else ""


def item_slug(lane: str, item: dict, n: int) -> str:
    return slug(item.get("title", ""), f"{lane}-{n}")


def lane_bar(feed: dict, lane_filter: str, up: str) -> str:
    """The lanes as a bufferline: real pages, because ?lane=x filters nothing on a static site."""
    items = [f'<li><a href="{up}index.html"' + ("" if lane_filter else ' aria-current="page"') + ">all</a></li>"]
    for key, label in LANES:
        cur = ' aria-current="page"' if key == lane_filter else ""
        items.append(f'<li><a href="{up}{key}/index.html"{cur}>{esc(label.lower())}<span class="count">{len(feed.get(key) or [])}</span></a></li>')
    return '<nav class="lane-bar" aria-label="News lanes"><ul>' + "".join(items) + "</ul></nav>"


def index_page(feed: dict, lane_filter: str = "") -> str:
    """The index (or one lane's index), one buffer per day so / and the tree can jump to a date."""
    up = "../" if lane_filter else ""
    depth = 2 if lane_filter else 1
    lanes = [(key, label, feed.get(key) or []) for key, label in LANES]
    label_of = dict(LANES)
    title = f"JEBAT news: {label_of.get(lane_filter, lane_filter)}" if lane_filter else "JEBAT news: security, CVEs, AI, tools, ideas"
    updated = esc(feed.get("updated", "").replace("T", " ")[:16])
    folder = f"news/{lane_filter}" if lane_filter else "news"
    head = [f'        <h1 id="top-title">{mk("#")}{esc(label_of.get(lane_filter, "News") if lane_filter else "News")}</h1>',
            f'        <p class="meta">Updated {updated} UTC by <code>scripts/fetch_news.py</code>. Every item links to its source. RSS: <a href="{"feed.xml" if lane_filter and lane_filter != "cve" else ("../feed.xml" if lane_filter else "feed.xml")}">{"this lane" if lane_filter and lane_filter != "cve" else "all lanes"}</a>. Press <kbd>\\</kbd><kbd>x</kbd> for the intel panel.</p>',
            "        " + lane_bar(feed, lane_filter, up)]
    sections = [buf("top", f"{folder}/README.md", "\n".join(head), "top")]
    shown = 0
    for key, label, items in lanes:
        if lane_filter and key != lane_filter:
            continue
        if key == "cve":
            rows = []
            for item in items:
                cid = esc(item.get("id"))
                rows.append(f'<tr><th scope="row"><a href="https://nvd.nist.gov/vuln/detail/{cid}" target="_blank" rel="noopener">{cid}</a></th>'
                            f'<td>{esc(item.get("product"))}<span class="sub">{esc(item.get("name"))}</span></td>'
                            f'<td><time datetime="{esc(item.get("added"))}">{esc(item.get("added"))}</time></td></tr>')
                shown += 1
            if rows:
                inner = (f'        <h2 id="cve-title">{mk("##")}Exploited CVEs</h2>\n'
                         '        <p>From the CISA Known Exploited Vulnerabilities catalogue: CVEs with evidence of exploitation in the wild. Each links to its NVD record.</p>\n'
                         '        <div class="table-wrap"><table class="rules cve-table"><thead><tr><th scope="col">CVE</th><th scope="col">Product</th><th scope="col">Added</th></tr></thead><tbody>'
                         + "".join(rows) + "</tbody></table></div>")
                sections.append(buf("cve", f"{folder}/cve.md", inner, "cve"))
            continue
        by_day: dict[str, list[str]] = {}
        for n, item in enumerate(items, 1):
            href = f'{"" if lane_filter else key + "/"}{item_slug(key, item, n)}.html'
            day = (item.get("date") or "")[:10] or "undated"
            by_day.setdefault(day, []).append(
                f'<li><a href="{href}"><strong>{esc(item.get("title"))}</strong></a>'
                f'<span class="news-meta">{esc(label.lower())} <span aria-hidden="true">|</span> {esc(item.get("source"))}</span>'
                f'<span class="news-sum">{esc(item.get("summary"))}</span></li>')
            shown += 1
        for day in sorted(by_day, reverse=True):
            sid = f"{key}-{day}"
            inner = (f'        <h2 id="{sid}-title">{mk("##")}{esc(day)} <span class="h-sub">{esc(label.lower())}</span></h2>\n'
                     f'        <ul class="news-list">{"".join(li.replace("<li>", "<li>" + mk("-"), 1) for li in by_day[day])}</ul>')
            sections.append(buf(sid, f"{folder}/{key}/{day}.md", inner, sid))
    if not shown:
        sections.append(buf("empty", f"{folder}/empty.md", "        <p>Nothing in this lane yet.</p>"))
    body = "\n".join(sections)
    canonical = f"https://jebat.online/news/{lane_filter}/index.html" if lane_filter else "https://jebat.online/news/index.html"
    return page(title, body, canonical, depth=depth, file=f"{folder}/README.md", jsonld=collection_ld(feed, lane_filter))


def entry_page(lane: str, label: str, item: dict, n: int) -> str:
    slugged = item_slug(lane, item, n)
    href = f"{lane}/{slugged}.html"
    parts = [
        f'        <p class="meta"><a href="index.html">{esc(label.lower())}</a> <span aria-hidden="true">|</span> '
        f'<time datetime="{esc(item.get("date"))}">{esc((item.get("date") or "").replace("T", " ")[:16])}</time> '
        f'<span aria-hidden="true">|</span> {esc(item.get("source"))}</p>',
        f'        <h1 id="top-title" class="h1-long">{mk("#")}{esc(item.get("title"))}</h1>',
    ]
    if item.get("summary"):
        parts.append(f'        <p class="lead">{esc(item["summary"])}</p>')
    if item.get("quote"):
        parts.append('        <div class="callout callout-note"><p class="callout-label" aria-hidden="true">&gt; [!QUOTE]</p>'
                     f'<p><span class="sr-only">Quote from the source: </span>{esc(item["quote"])}</p></div>')
    if item.get("url"):
        parts.append(f'        <p class="source">Source: <a href="{esc(item["url"])}" target="_blank" rel="noopener">{esc(item.get("source") or item["url"])}</a>. '
                     'The summary is written from the article; read the source before you act on it.</p>')
    parts.append('        <p class="meta"><a href="../index.html">All news</a></p>')
    body = buf("top", f"news/{lane}/{slugged}.md", "\n".join(parts), "top")
    art_ld = ld_script({"@context": "https://schema.org", "@graph": [
        {"@type": "NewsArticle", "headline": (item.get("title") or "")[:110],
         "url": f"https://jebat.online/news/{href}", "inLanguage": "en",
         "datePublished": item.get("date") or None,
         "dateModified": (item.get("date") or None),
         "description": (item.get("summary") or "")[:300],
         "publisher": {"@type": "Organization", "name": "NusaByte IT Solutions", "url": "https://nusabyte.my/"},
         "isPartOf": {"@type": "WebSite", "name": "JEBAT", "url": "https://jebat.online/"}},
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "JEBAT", "item": "https://jebat.online/"},
            {"@type": "ListItem", "position": 2, "name": "News", "item": "https://jebat.online/news/"},
            {"@type": "ListItem", "position": 3, "name": label, "item": f"https://jebat.online/news/{lane}/"},
            {"@type": "ListItem", "position": 4, "name": (item.get("title") or "")[:110], "item": f"https://jebat.online/news/{href}"}]}]})
    return page(f'{item.get("title", "JEBAT news")} | JEBAT news', body,
                f"https://jebat.online/news/{href}", depth=2, file=f"news/{lane}/{slugged}.md",
                desc=(item.get("summary") or item.get("title") or "")[:155], jsonld=art_ld)


def rss(feed: dict, only: str = "") -> str:
    """RSS 2.0 for the editorial lanes (or one lane), newest first, 40 items at most."""
    items: list[tuple[str, dict, str, str]] = []
    for key, label in LANES:
        if key == "cve" or (only and key != only):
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
        f"  <title>JEBAT news{': ' + dict(LANES)[only] if only else ''}</title>\n"
        f"  <link>https://jebat.online/news/{only + '/' if only else ''}index.html</link>\n"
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
    return dt.astimezone(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S %z")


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
    for key, _label in LANES:
        if key != "cve":
            (OUT / key / "feed.xml").write_text(rss(feed, only=key), encoding="utf-8")
    (OUT / "sitemap.xml").write_text(news_sitemap(feed), encoding="utf-8")
    print(f"wrote news/index.html, six lane indexes, news/feed.xml and {written} entry page(s) under {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
