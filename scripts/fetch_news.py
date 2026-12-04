#!/usr/bin/env python3
"""Fetch latest AI / cybersecurity / CVE news and write assets/news.json.

Sources (all public, no auth):
  - CISA Known Exploited Vulnerabilities (KEV) — actively exploited CVEs.
  - RSS / Atom feeds per lane, each verified reachable from the cron host.
  - Hacker News (Algolia API) — community stories, used as a backfill.

Each story gets:
  summary  one plain sentence written by the local Ollama model
           (LLM_SUMMARY_URL). Empty if the model is unreachable.
  quote    a verbatim excerpt from the feed's own description of the story.
           Nothing is scraped and nothing is invented: if the feed carries no
           text, the field is empty.

The landing page loads assets/news.json client-side and renders it. The cron
(scripts/news_cron.sh) re-stamps the cache tag in index.html in the same
commit, so the CDN never serves a stale feed.
"""
from __future__ import annotations

import datetime
import email.utils
import html
import time
import json
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = "JEBAT-news-fetcher/2.0 (https://jebat.online)"
OUT = pathlib.Path(__file__).resolve().parents[1] / "assets" / "news.json"

LIMIT = 10  # items per lane
MAX_BYTES = 3_000_000  # skip a feed larger than this; the cron must stay fast
SUMMARY_BUDGET = 420  # seconds for all summaries; a slow model host must not stall the cron

CISA_KEV = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
HN_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"

# Per-lane feeds: (source name, url). Every URL was reachable from the cron
# host when chosen. Feeds that answered 403 or timed out from there
# (BleepingComputer, TechCrunch, Google News, Microsoft) are deliberately absent.
# Big advisory dumps (GitHub, GitLab, MSRC, Elastic) are left out: too heavy to
# pull four times a day for ten slots.
FEEDS: dict[str, list[tuple[str, str]]] = {
    "ai": [
        ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
        ("Ars Technica", "https://arstechnica.com/ai/feed/"),
        ("Simon Willison", "https://simonwillison.net/atom/everything/"),
        ("The Decoder", "https://the-decoder.com/feed/"),
        ("MIT Technology Review", "https://www.technologyreview.com/topic/artificial-intelligence/feed"),
        ("Google DeepMind", "https://deepmind.google/blog/rss.xml"),
        ("Google AI", "https://blog.google/technology/ai/rss/"),
        ("Hugging Face", "https://huggingface.co/blog/feed.xml"),
        ("NVIDIA", "https://blogs.nvidia.com/feed/"),
        ("AWS Machine Learning", "https://aws.amazon.com/blogs/machine-learning/feed/"),
    ],
    "news": [
        ("Krebs on Security", "https://krebsonsecurity.com/feed/"),
        ("The Hacker News", "https://feeds.feedburner.com/TheHackersNews"),
        ("Dark Reading", "https://www.darkreading.com/rss.xml"),
        ("Ars Technica", "https://arstechnica.com/security/feed/"),
        ("The Register", "https://www.theregister.com/security/headlines.atom"),
        ("SecurityWeek", "https://www.securityweek.com/feed/"),
        ("Wired", "https://www.wired.com/feed/category/security/rss"),
        ("Schneier on Security", "https://www.schneier.com/feed/atom/"),
        ("NCSC (UK)", "https://www.ncsc.gov.uk/api/1/services/v1/all-rss-feed.xml"),
    ],
    "tools": [
        ("PortSwigger Research", "https://portswigger.net/research/rss"),
        ("PortSwigger Blog", "https://portswigger.net/blog/rss"),
        ("Unit 42", "https://unit42.paloaltonetworks.com/feed/"),
        ("Talos", "https://blog.talosintelligence.com/rss"),
        ("Check Point Research", "https://research.checkpoint.com/feed"),
        ("Volexity", "https://www.volexity.com/feed/"),
        ("Trail of Bits", "https://blog.trailofbits.com/index.xml"),
        ("VirusTotal", "https://blog.virustotal.com/feeds/posts/default"),
        ("Datadog Security Labs", "https://securitylabs.datadoghq.com/rss/feed.xml"),
        ("OALABS", "https://research.openanalysis.net/feed.xml"),
        ("Project Zero", "https://googleprojectzero.blogspot.com/feeds/posts/default"),
    ],
    "ideas": [
        ("Schneier on Security", "https://www.schneier.com/feed/atom/"),
        ("Graham Cluley", "https://grahamcluley.com/feed/"),
        ("Troy Hunt", "https://troyhunt.com/rss/"),
        ("The Citizen Lab", "https://citizenlab.ca/feed"),
        ("EFF", "https://www.eff.org/rss/updates.xml"),
    ],
    "hands_on": [
        ("Didier Stevens", "https://blog.didierstevens.com/feed"),
        ("SANS ISC", "https://isc.sans.edu/rssfeed_full.xml"),
        ("Malware-Traffic-Analysis", "https://www.malware-traffic-analysis.net/blog-entries.rss"),
        ("Pen Test Partners", "https://pentestpartners.com/feed"),
        ("SpecterOps", "https://specterops.io/feed"),
    ],
}


def http_get(url: str, timeout: int = 20, uncapped: bool = False) -> bytes:
    """GET with the project UA; raises on anything that is not a 2xx.

    Reads at most MAX_BYTES + 1 bytes unless `uncapped` is set, so a bloated
    feed cannot be mistaken for a complete document.
    """
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read() if uncapped else r.read(MAX_BYTES + 1)


def parse_date(raw: str | None) -> datetime.datetime | None:
    """Accept RFC 822 (RSS) and ISO 8601 (Atom); return a UTC datetime."""
    if not raw:
        return None
    raw = raw.strip()
    try:
        return email.utils.parsedate_to_datetime(raw).astimezone(datetime.timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


TITLE_SUFFIX_RE = re.compile(r",?\s*\((Mon|Tue|Wed|Thu|Fri|Sat|Sun)[^)]*\)\s*$")
NON_STORY_RE = re.compile(r"donat|fundrais|free match|podcast", re.I)
TAG_RE = re.compile(r"</?[A-Za-z][^>]*>|<!--.*?-->")
WS_RE = re.compile(r"\s+")


def clean(text: str | None) -> str:
    """Strip HTML tags, decode entities and collapse whitespace.

    Decoding and tag-stripping alternate: a feed may entity-encode a tag, and
    some feeds double-encode ("&#x26;#39;" for an apostrophe), so one pass
    leaves either markup or garbage on the page.
    """
    if not text:
        return ""
    for _ in range(3):
        text = html.unescape(TAG_RE.sub(" ", text))
    return WS_RE.sub(" ", text).strip()


def local(tag: str) -> str:
    """Drop the XML namespace, so atom:link and link both match."""
    return tag.rsplit("}", 1)[-1]


def parse_feed(body: bytes, source: str) -> list[dict]:
    """Turn an RSS or Atom document into a list of story dicts, newest first."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        print(f"  parse failed for {source}: {exc}", file=sys.stderr)
        return []
    items = [e for e in root.iter() if local(e.tag) in ("item", "entry")]
    out: list[dict] = []
    for e in items:
        get = lambda name: next((c for c in e if local(c.tag) == name), None)  # noqa: E731
        title_el = get("title")
        link_el = get("link")
        url = ""
        if link_el is not None:
            if link_el.get("href"):
                url = link_el.get("href") or ""
            else:
                url = (link_el.text or "").strip()
        # Atom entries can carry several links; the alternate one is the story.
        for c in e:
            if local(c.tag) == "link" and (c.get("rel") in (None, "alternate")) and c.get("href"):
                url = c.get("href") or ""
        when = None
        for c in e:
            if local(c.tag) in ("pubDate", "published", "updated", "date"):
                when = parse_date(c.text)
                if when:
                    break
        summary_el = get("summary")
        if summary_el is None:
            summary_el = get("description")
        body = clean(summary_el.text if summary_el is not None else "")
        if not url or title_el is None or not (title_el.text or "").strip():
            continue
        out.append({
            "title": TITLE_SUFFIX_RE.sub("", clean(title_el.text)).strip(),
            "url": url,
            "source": source,
            "date": when.isoformat(timespec="minutes") if when else "",
            "text": body,
        })
    return out


# AI category rules: first match wins, checked against title + feed text.
AI_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Research", ("arxiv", "paper", "benchmark", "study", "researchers", "fine-tun", "distill", "reinforcement", "training", "inference")),
    ("Models", ("gpt", "claude", "gemini", "llama", "qwen", "deepseek", "mistral", "open-weight", "open weight", "openai", "anthropic", "deepmind")),
    ("Security & safety", ("prompt inject", "jailbreak", "deepfake", "fraud", "scam", "malware", "vulnerab", "misuse")),
    ("Industry", ("funding", "acquire", "acquisition", "lawsuit", "regulat", "copyright", "ipo", "antitrust", "valuation")),
    ("Products & tools", ("launch", "release", "introduc", "announce", "plugin", "open source")),
]
AI_DEFAULT = "Research"  # the page's tabs: uncategorised analysis reads as research
AI_TITLE_WORDS: dict[str, tuple[str, ...]] = {
    "Research": ("research", "study", "paper", "benchmark", "reasoning"),
    "Security & safety": ("security", "safety", "safe"),
    "Industry": ("billion", "million", "startup", "ceo", "sued", "deal"),
    "Products & tools": ("agent", "tool", "app", "feature", "plugin"),
}


def ai_category(title: str, text: str) -> str:
    """Rule-based tag for an AI story. Deterministic and auditable.

    Two passes: specific terms may match anywhere (title + feed text), while
    generic ones such as "million" or "security" must appear in the title.
    That stops a figure buried in the body from filing a story as Industry.
    """
    title_l, hay = title.lower(), f"{title} {text}".lower()
    for name, words in AI_RULES:
        if any(w in hay for w in words) or any(w in title_l for w in AI_TITLE_WORDS.get(name, ())):
            return name
    return AI_DEFAULT


def spread_by_category(items: list[dict], limit: int, by_date: bool = True) -> list[dict]:
    """Pick `limit` stories so every category that has stories gets a slot.
    Round-robins across categories, newest first within each, so one busy
    category cannot crowd out the others. That order IS the balance: a caller
    that takes a prefix of the result must pass by_date=False, because sorting
    by date afterwards lets whichever category published latest take the prefix
    and drops the others.
    """
    by_cat: dict[str, list[dict]] = {}
    for it in items:
        by_cat.setdefault(it["category"], []).append(it)
    for cards in by_cat.values():
        cards.sort(key=lambda it: it["date"], reverse=True)
    out: list[dict] = []
    # One card per category per turn. Empty categories are removed as they run
    # dry, so leftover slots keep rotating across the ones still holding cards.
    live = list(by_cat)
    while live and len(out) < limit:
        nxt = []
        for cat in live:
            if len(out) >= limit:
                break
            out.append(by_cat[cat].pop(0))
            if by_cat[cat]:
                nxt.append(cat)
        live = nxt
    return sorted(out, key=lambda it: it["date"], reverse=True) if by_date else out




BOILERPLATE_RE = re.compile(r"https?://|Creative Commons|licen[cs]e|All rights reserved", re.I)
MALFORMED_RE = re.compile(r"&#|<[A-Za-z/]")


def pick_quote(text: str, title: str) -> str:
    """First usable sentence of the feed's own description, verbatim.

    Returns "" when the feed carries no usable text, when the description is
    only the headline restated, when it is boilerplate (licence lines, links),
    or when it still holds entity fragments the source mangled beyond repair.
    A missing quote is always preferable to garbage on the page.
    """
    text = text.strip()
    if len(text) < 60 or text.lower().startswith(title.lower()[:40]):
        return ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        sentence = sentence.strip()
        if 40 <= len(sentence) <= 220 and not BOILERPLATE_RE.search(sentence) and not MALFORMED_RE.search(sentence):
            return sentence
    return ""


HN_QUERIES: dict[str, str] = {
    "ai": "AI OR LLM OR GPT OR Claude",
    "news": "cybersecurity OR breach OR ransomware",
    "tools": "pentest OR exploit OR reverse-engineering",
    "ideas": "privacy OR surveillance",
    "hands_on": "writeup OR walkthrough OR tutorial",
}


def fetch_hn(lane: str, n: int = 30) -> list[dict]:
    """Community stories for a lane, used to top it up when feeds run short."""
    try:
        url = f"{HN_SEARCH}?query={urllib.parse.quote(HN_QUERIES[lane])}&tags=story&hitsPerPage={n}"
        d = json.loads(http_get(url))
    except Exception as exc:  # noqa: BLE001
        print(f"  hn '{lane}' failed: {exc}", file=sys.stderr)
        return []
    out = []
    for h in d.get("hits", []):
        title = h.get("title") or h.get("story_title") or ""
        if not title:
            continue
        out.append({
            "title": title,
            "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
            "source": "Hacker News",
            "date": (h.get("created_at") or "")[:10],
            "text": "",
        })
    return out


def fetch_cisa_kev(n: int = LIMIT) -> list[dict]:
    """Top `n` most-recently-added actively-exploited CVEs."""
    try:
        d = json.loads(http_get(CISA_KEV, timeout=30, uncapped=True))
    except Exception as exc:  # noqa: BLE001 — degrade, never crash the site
        print(f"  cisa kev failed: {exc}", file=sys.stderr)
        return []
    vulns = sorted(d.get("vulnerabilities", []), key=lambda v: v.get("dateAdded", ""), reverse=True)
    return [{
        "id": v.get("cveID", ""),
        "product": f"{v.get('vendorProject', '')} {v.get('product', '')}".strip(),
        "name": v.get("vulnerabilityName", ""),
        "added": v.get("dateAdded", ""),
        "desc": (v.get("shortDescription", "") or "")[:240],
    } for v in vulns[:n]]


def summarize(items: list[dict], url: str) -> None:
    """Fill item["summary"] with one sentence from the local model.

    Runs only when a model is reachable; otherwise summaries stay "" and the
    page falls back to the quoted excerpt. A failed or malformed answer leaves
    that one item blank rather than stopping the run.
    """
    todo = [it for it in items if not it["summary"]]
    if not url or not todo:
        return
    base = url.removesuffix("/api/chat")
    try:
        probe = json.loads(http_get(f"{base}/api/tags", timeout=5))
    except Exception as exc:  # noqa: BLE001 — the model is optional
        print(f"  model unreachable, summaries off: {exc}", file=sys.stderr)
        return
    models = [m["name"] for m in probe.get("models", []) if "embed" not in m["name"]]
    if not models:
        print("  no model pulled, summaries off", file=sys.stderr)
        return
    model = os.environ.get("LLM_SUMMARY_MODEL") or models[0]
    system = (
        "You rewrite news stories. Output exactly one plain, factual sentence of at most 30 words "
        "that states what happened. Third person, no hype, no opinion. Output the sentence only."
    )

    # First call after idle pays the model load (a minute on a cold CPU host);
    # pay it here, outside the budget, so it cannot eat the summaries' time.
    try:
        warm = json.dumps({"model": model, "stream": False, "options": {"num_predict": 1},
                          "messages": [{"role": "user", "content": "ok"}]}).encode()
        with urllib.request.urlopen(urllib.request.Request(url, data=warm, headers={"Content-Type": "application/json"}), timeout=120) as resp:
            resp.read()
    except Exception as exc:  # noqa: BLE001 — a failed warm-up just means a cold first call
        print(f"  warm-up failed: {exc}", file=sys.stderr)

    deadline = time.monotonic() + SUMMARY_BUDGET
    for n, it in enumerate(todo):
        body = it["text"][:900] or it["title"]
        left = deadline - time.monotonic()
        if left <= 5:
            print(f"  summary budget spent, {len(todo) - n} left blank", file=sys.stderr)
            break
        payload = json.dumps({
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": f"Title: {it['title']}\n\nBody: {body}"},
            ],
            # 40 tokens fits a 30-word sentence; a 70 cap lets the 1.5B model
            # ramble to the limit on the CPU host, costing ~20s per story for
            # output that is then cut off mid-sentence and dropped.
            "options": {"num_predict": 40, "temperature": 0.2},
        }).encode()
        try:
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=min(90, left)) as resp:
                answer = json.loads(resp.read()).get("message", {}).get("content", "")
        except Exception as exc:  # noqa: BLE001 — leave this one blank, keep going
            print(f"  summary failed: {exc}", file=sys.stderr)
            continue
        line = WS_RE.sub(" ", answer).strip().strip('"')
        # A line that stops short of a full stop was cut off at the token cap;
        # a half sentence on the page is worse than no summary at all.
        it["summary"] = line if 20 <= len(line) <= 200 and line[-1] in ".!?" and grounded(line, body + " " + it["title"]) else ""


def grounded(summary: str, source: str) -> bool:
    """True when every number and proper noun in `summary` also appears in `source`.

    A small model rewriting a story can invent a figure or a name. Neither can
    occur in a faithful rewrite, so anything new is treated as a fabrication and
    the summary is dropped in favour of the source's own quote.

    The sentence's first word is exempt only when it is a grammar word (a
    determiner, pronoun or connector): those are capitalised by grammar, not
    because they name something. Any other first word is treated like a name,
    and every number is checked wherever it stands.
    """
    src = source.lower()
    first = re.match(r"[A-Za-z][\w'-]*", summary)
    head = summary
    if first and first.group(0).lower() in SENTENCE_OPENERS:
        head = summary[first.end():]
    numbers = re.findall(r"\d[\d,.]*%?", summary)
    names = re.findall(r"\b[A-Z][\w'-]+", head)
    return all(t.lower().strip(".,") in src for t in numbers + names)


SENTENCE_OPENERS = frozenset(
    "a an the this that these those it its their there here some any each "
    "every all both few many more most much no nor not one other several "
    "such and but if when while after before during according as at in on "
    "for from with without despite amid under over"
    .split()
)


def fetch_lane(lane: str, exclude: set[str]) -> list[dict]:
    """Stories for one lane: merged feeds, deduped, newest first, HN top-up."""
    pool: list[dict] = []
    for name, url in FEEDS[lane]:
        try:
            body = http_get(url)
        except Exception as exc:  # noqa: BLE001 — one dead feed must not kill the lane
            print(f"  feed failed {name}: {exc}", file=sys.stderr)
            continue
        if len(body) > MAX_BYTES:
            print(f"  feed skipped (too large) {name}: {len(body)} bytes", file=sys.stderr)
            continue
        pool += parse_feed(body, name)
    seen: set[str] = set()
    unique: list[dict] = []
    for it in pool:
        if it["url"] not in exclude and it["url"] not in seen and not NON_STORY_RE.search(it["title"]):
            seen.add(it["url"])
            unique.append(it)
    exclude.update(seen)
    if len(unique) < LIMIT:
        for it in fetch_hn(lane):
            if it["url"] not in exclude and len(unique) < LIMIT:
                exclude.add(it["url"])
                unique.append(it)
    dated = sorted((it for it in unique if it["date"]), key=lambda it: it["date"], reverse=True)
    out = dated + [it for it in unique if not it["date"]]
    for it in out:
        it["category"] = ai_category(it["title"], it["text"]) if lane == "ai" else ""
    # Keep spares past LIMIT: a story may end with neither quote nor summary,
    # and main() then swaps it for the next standalone spare of its category.
    # Round-robin order (not date order): the first LIMIT of this is the
    # balanced set main() publishes, so the prefix must preserve the spread.
    if lane == "ai":
        out = spread_by_category(out, LIMIT + 8, by_date=False)
    out = out[:LIMIT + 8]
    for it in out:
        it["quote"] = pick_quote(it["text"], it["title"])
        it["summary"] = ""
    return out


def load_summaries(path) -> dict[str, str]:
    """url -> summary from the previous run's feed.

    A summary already earned for a story is never paid for again: the model
    host is shared, so one run may only manage a few. Cards that keep their
    summary across runs let the feed converge to full coverage. Only complete
    sentences are reused, so anything the current rules would reject is retried.
    """
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return {
        it["url"]: it["summary"]
        for lane in FEEDS for it in data.get(lane, [])
        if it.get("summary") and it["summary"][-1] in ".!?"
    }


def main() -> int:
    exclude: set[str] = set()
    stories = {lane: fetch_lane(lane, exclude) for lane in FEEDS}
    # Reuse what earlier runs already earned; the model is asked only about
    # cards that still have nothing. A card with a quote can stand without a
    # summary; one without cannot, so those are summarised first.
    known = load_summaries(OUT)
    for items in stories.values():
        for it in items:
            it["summary"] = known.get(it["url"], "")
    summarize(
        sorted((it for items in stories.values() for it in items), key=lambda it: bool(it["quote"])),
        os.environ.get("LLM_SUMMARY_URL", "http://127.0.0.1:11434/api/chat"),
    )
    for lane, items in stories.items():
        # The primaries (the first LIMIT) are already category-balanced, and a
        # bare one gives up its slot only to the next standalone spare of the
        # SAME category, so dropping it cannot tilt the spread. A bare primary
        # with no such spare stays: a thin card beats an empty slot.
        kept: list[dict] = []
        for it in items[:LIMIT]:
            if it["quote"] or it["summary"]:
                kept.append(it)
                continue
            spare = next((s for s in items[LIMIT:] if s["category"] == it["category"]
                          and (s["quote"] or s["summary"]) and s not in kept), None)
            kept.append(spare or it)
        # Round-robin order chose WHO is in the lane; the page shows them newest first.
        stories[lane] = sorted(kept[:LIMIT], key=lambda it: it["date"], reverse=True)
    data = {
        "updated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "cve": fetch_cisa_kev(),
        **{lane: [{k: v for k, v in it.items() if k != "text"} for it in items] for lane, items in stories.items()},
    }
    OUT.write_text(json.dumps(data, indent=2) + "\n")
    print("wrote " + str(OUT) + ": " + ", ".join(f"{len(v)} {k}" for k, v in data.items() if k != "updated"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

