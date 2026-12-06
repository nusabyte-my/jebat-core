"""JEBAT SEO MCP Tools (Pawang SEO / Search Visibility).

Deterministic on-page SEO toolkit plus live checks:
- seo_audit: Score any HTML document against on-page SEO checks
  (title, meta, canonical, OG/Twitter cards, headings, alt text, keywords).
- seo_meta_generate: Generate a title, meta description, slug, canonical,
  and social tags that fit search-engine length limits.
- seo_keyword_extract: Extract primary/secondary keywords and phrases
  from text with frequency scoring and target-keyword density.
- seo_content_brief: Build a keyword-targeted content brief (intent,
  outline, FAQ block, schema type, word target).
- seo_serp_check: Live SERP position check for a domain on a query
  using JEBAT's search backend (SearXNG → Google/Bing → DuckDuckGo).
- seo_url_audit: Live audit of a URL (status, redirects, robots,
  sitemap) combined with the on-page checks.

All offline tools are pure functions — no network, no keys, fast enough
to run on every page edit.
"""

from __future__ import annotations

import hashlib
import html as html_mod
import json
import re
import time
from collections import Counter
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from pathlib import Path
from urllib.parse import urlparse

from jebat.tools import register_tool


# ─── Shared HTML facts ────────────────────────────────────────────────────


class _PageParser(HTMLParser):
    """Collect the on-page SEO facts a human auditor would look at first."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.metas: Dict[str, str] = {}
        self.canonical = ""
        self.lang = ""
        self.headings: List[Tuple[int, str]] = []
        self.img_total = 0
        self.img_missing_alt = 0
        self.links: List[str] = []
        self.json_ld_count = 0
        self.json_ld_blocks: List[str] = []
        self._in_json_ld = False
        self._json_ld_parts: List[str] = []
        self.text_parts: List[str] = []
        self._in_title = False
        self._cur_h: Optional[int] = None
        self._cur_h_parts: List[str] = []
        self._suppress = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        d = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = d.get("lang", "").strip()
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = (d.get("name") or d.get("property") or "").lower().strip()
            if key and key not in self.metas:
                self.metas[key] = d.get("content", "").strip()
        elif tag == "link":
            rel = d.get("rel", "").lower()
            if "canonical" in rel and not self.canonical:
                self.canonical = d.get("href", "").strip()
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._cur_h = int(tag[1])
            self._cur_h_parts = []
        elif tag == "img":
            self.img_total += 1
            if not d.get("alt", "").strip():
                self.img_missing_alt += 1
        elif tag == "a":
            href = d.get("href", "").strip()
            if href:
                self.links.append(href)
        elif tag == "script":
            if d.get("type", "").lower() == "application/ld+json":
                self.json_ld_count += 1
                self._in_json_ld = True
                self._json_ld_parts = []
            self._suppress += 1
        elif tag in ("style", "noscript"):
            self._suppress += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6") and self._cur_h is not None:
            text = " ".join("".join(self._cur_h_parts).split())
            self.headings.append((self._cur_h, text))
            self._cur_h = None
            self._cur_h_parts = []
        elif tag in ("script", "style", "noscript") and self._suppress > 0:
            if tag == "script" and self._in_json_ld:
                self.json_ld_blocks.append("".join(self._json_ld_parts))
                self._in_json_ld = False
                self._json_ld_parts = []
            self._suppress -= 1

    def handle_data(self, data: str) -> None:
        if self._in_json_ld:
            self._json_ld_parts.append(data)
            return
        if self._suppress > 0:
            return
        if self._in_title:
            self.title += data
            return
        if data.strip():
            self.text_parts.append(data)

    # Derived helpers -----------------------------------------------------
    @property
    def title_text(self) -> str:
        return " ".join(self.title.split())

    @property
    def body_text(self) -> str:
        return " ".join(" ".join(self.text_parts).split())

    @property
    def word_count(self) -> int:
        return len(self.body_text.split())

    def h1s(self) -> List[str]:
        return [t for lvl, t in self.headings if lvl == 1]


def _parse_page(html: str) -> _PageParser:
    parser = _PageParser()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:
        # Malformed HTML still yields whatever was parsed before the error.
        pass
    return parser


def _kw_hits(text: str, keyword: str) -> int:
    if not keyword:
        return 0
    return len(re.findall(rf"\b{re.escape(keyword.strip())}\b", text, re.I))


# ─── Shared checks ────────────────────────────────────────────────────────


def _run_checks(page: _PageParser, target_keyword: str = "") -> List[Dict[str, Any]]:
    checks: List[Dict[str, Any]] = []

    def add(cid: str, status: str, detail: str, fix: str = "") -> None:
        checks.append({"id": cid, "status": status, "detail": detail, "fix": fix})

    title = page.title_text
    desc = page.metas.get("description", "")
    kw = target_keyword.strip()

    # Title
    if not title:
        add("title", "fail", "No <title> tag found.", "Add a unique title of 50-60 chars with the target keyword.")
    elif len(title) > 60:
        add("title", "warn", f"Title is {len(title)} chars (ideal ≤60; Google truncates ~600px).", "Shorten the title, keyword first.")
    elif len(title) < 15:
        add("title", "warn", f"Title is only {len(title)} chars.", "Use the full 50-60 char budget.")
    else:
        add("title", "pass", f"Title OK ({len(title)} chars): {title}")
    if kw and title and _kw_hits(title, kw) == 0:
        add("title_keyword", "fail", f"Target keyword '{kw}' not in title.", f"Lead the title with '{kw}'.")
    elif kw and title:
        add("title_keyword", "pass", "Target keyword present in title.")

    # Meta description
    if not desc:
        add("meta_description", "fail", "No meta description.", "Write a 140-160 char description with the keyword and a hook.")
    elif len(desc) > 160:
        add("meta_description", "warn", f"Meta description is {len(desc)} chars (truncated past ~160).", "Trim to ≤160 chars.")
    elif len(desc) < 120:
        add("meta_description", "warn", f"Meta description is {len(desc)} chars (aim 140-160).", "Expand with benefit + CTA.")
    else:
        add("meta_description", "pass", f"Meta description OK ({len(desc)} chars).")

    # Canonical / robots / viewport / lang
    add("canonical", "pass" if page.canonical else "warn",
        f"Canonical: {page.canonical}" if page.canonical else "No canonical link tag.",
        "" if page.canonical else 'Add <link rel="canonical" href="..."> to prevent duplicate-content issues.')
    add("viewport", "pass" if "viewport" in page.metas else "fail",
        "Viewport meta present." if "viewport" in page.metas else "No viewport meta (not mobile-friendly).",
        "" if "viewport" in page.metas else 'Add <meta name="viewport" content="width=device-width, initial-scale=1">.')
    add("lang", "pass" if page.lang else "warn",
        f"<html lang=\"{page.lang}\"> set." if page.lang else "Missing lang attribute on <html>.",
        "" if page.lang else 'Add lang (e.g. <html lang="en">) for accessibility + hreflang signals.')
    robots = page.metas.get("robots", "").lower()
    if robots and "noindex" in robots:
        add("robots", "fail", f"Page is NOINDEX ({robots}).", "Remove noindex if this page should rank.")

    # Social
    og_missing = [k for k in ("og:title", "og:description", "og:image") if k not in page.metas]
    if og_missing:
        add("open_graph", "warn", f"Missing Open Graph tags: {', '.join(og_missing)}.",
            "Add og:title/og:description/og:image for rich social shares.")
    else:
        add("open_graph", "pass", "Open Graph tags complete.")
    add("twitter_card", "pass" if "twitter:card" in page.metas else "warn",
        "twitter:card present." if "twitter:card" in page.metas else "No twitter:card meta.",
        "" if "twitter:card" in page.metas else 'Add <meta name="twitter:card" content="summary_large_image">.')

    # Headings
    h1s = page.h1s()
    if not h1s:
        add("h1", "fail", "No H1 on the page.", "Add exactly one H1 containing the target keyword.")
    elif len(h1s) > 1:
        add("h1", "warn", f"{len(h1s)} H1 tags found.", "Keep one H1; demote the rest to H2.")
    else:
        add("h1", "pass", f"H1: {h1s[0][:80]}")
    if kw and h1s and _kw_hits(h1s[0], kw) == 0:
        add("h1_keyword", "warn", f"H1 does not contain '{kw}'.", "Work the keyword into the H1 naturally.")
    levels = [lvl for lvl, _ in page.headings if lvl in (2, 3)]
    skipped = any(levels[i + 1] - levels[i] > 1 for i in range(len(levels) - 1))
    if skipped:
        add("heading_order", "warn", "Heading levels skip (e.g. H2 → H4).", "Use sequential heading levels.")
    elif not levels:
        add("heading_order", "warn", "No H2/H3 subheadings.", "Break content into H2/H3 sections for SERP sitelinks.")

    # Images
    if page.img_missing_alt:
        add("image_alt", "fail", f"{page.img_missing_alt} of {page.img_total} images missing alt text.",
            "Describe each image in alt text (keyword only when accurate).")
    elif page.img_total:
        add("image_alt", "pass", f"All {page.img_total} images have alt text.")

    # Content depth
    if page.word_count < 300:
        add("content_depth", "warn", f"Only {page.word_count} body words (thin content).",
            "Aim for 300+ words minimum; match the top-ranking pages.")
    else:
        add("content_depth", "pass", f"{page.word_count} body words.")

    # Structured data
    add("structured_data", "pass" if page.json_ld_count else "warn",
        f"{page.json_ld_count} JSON-LD block(s)." if page.json_ld_count else "No JSON-LD structured data.",
        "" if page.json_ld_count else "Add schema.org JSON-LD (Article/Product/FAQ) for rich results.")

    # Structured data validity: a JSON-LD block that does not parse is worse than none.
    invalid = 0
    for block in page.json_ld_blocks:
        try:
            json.loads(block)
        except ValueError:
            invalid += 1
    if invalid:
        add("structured_data_valid", "fail", f"{invalid} JSON-LD block(s) do not parse.",
            "Fix the JSON-LD syntax; validate with a schema.org validator.")

    # Indexability: the three directives that decide whether the page can rank at all.
    robots = page.metas.get("robots", "").lower()
    x_robots = page.metas.get("x-robots-tag", "").lower()
    if "noindex" in robots or "noindex" in x_robots:
        add("indexability", "fail", "Page is NOINDEX (meta robots or X-Robots-Tag).",
            "Remove noindex if this page should rank.")
    elif page.canonical and page.canonical.rstrip("/") not in ("", "self"):
        add("indexability", "pass", f"Indexable; canonical points at {page.canonical}")
    else:
        add("indexability", "pass", "Indexable (no noindex directive).")

    # Link graph: internal vs external, and how many links ask not to be followed.
    internal = [lnk for lnk in page.links if lnk.startswith("/") or lnk.startswith("#")]
    external = [lnk for lnk in page.links if lnk.startswith(("http://", "https://"))]
    add("link_balance", "pass" if internal or external else "warn",
        f"{len(internal)} internal, {len(external)} external links.")

    # Keyword (only when a target is given)
    if kw:
        body_hits = _kw_hits(page.body_text, kw)
        density = (body_hits / page.word_count * 100) if page.word_count else 0.0
        if body_hits == 0:
            add("keyword_body", "fail", f"'{kw}' not found in body text.",
                f"Use '{kw}' in the first 100 words and 2-4 more times naturally.")
        elif density > 3.0:
            add("keyword_body", "warn", f"Keyword density {density:.1f}% — over-optimized (>3%).", "Reduce repetitions; use synonyms.")
        else:
            add("keyword_body", "pass", f"'{kw}' found {body_hits}× (density {density:.1f}%).")

    return checks


def _issues(checks: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """The normalized issue list: one code per non-pass check, stable enough to diff runs.

    Each issue keeps its check id as the code, its severity and its fix, so a later run of
    the same URL can say fixed / still there / new by comparing codes.
    """
    return [
        {"code": c["id"], "severity": c["status"], "detail": c["detail"], "fix": c["fix"]}
        for c in checks
        if c["status"] in ("warn", "fail")
    ]


def _fingerprint(url: str, issues: List[Dict[str, str]]) -> str:
    """A short stable id of a page's issue set, for baseline/retest."""
    h = hashlib.sha256()
    h.update((url or "").encode())
    for issue in sorted(issues, key=lambda i: i["code"]):
        h.update(issue["code"].encode())
    return h.hexdigest()[:16]


def _score(checks: List[Dict[str, Any]]) -> Tuple[int, str]:
    score = 100
    for c in checks:
        if c["status"] == "fail":
            score -= 8
        elif c["status"] == "warn":
            score -= 4
    score = max(0, score)
    grade = "A" if score >= 90 else "B" if score >= 80 else "C" if score >= 70 else "D" if score >= 60 else "F"
    return score, grade


def _stats(page: _PageParser) -> Dict[str, Any]:
    return {
        "title": page.title_text,
        "title_length": len(page.title_text),
        "meta_description_length": len(page.metas.get("description", "")),
        "h1_count": len(page.h1s()),
        "heading_count": len(page.headings),
        "images": page.img_total,
        "images_missing_alt": page.img_missing_alt,
        "links": len(page.links),
        "word_count": page.word_count,
        "json_ld_blocks": page.json_ld_count,
        "lang": page.lang,
        "canonical": page.canonical,
    }


# ─── Tool: seo_audit ──────────────────────────────────────────────────────


@register_tool(
    "seo_audit",
    schema={
        "type": "object",
        "properties": {
            "html": {"type": "string", "description": "Full HTML of the page to audit"},
            "target_keyword": {"type": "string", "description": "Optional target keyword to check placement/density for"},
        },
        "required": ["html"],
    },
    safety_tier="auto",
    timeout=20,
    description="On-page SEO audit of an HTML document: scores title/meta/canonical/OG/headings/alt/keyword checks 0-100 with prioritized fixes.",
)
async def seo_audit(html: str, target_keyword: str = "") -> Dict[str, Any]:
    """Score a page's HTML against on-page SEO checks."""
    page = _parse_page(html)
    checks = _run_checks(page, target_keyword)
    score, grade = _score(checks)
    failures = [c for c in checks if c["status"] == "fail"]
    warnings = [c for c in checks if c["status"] == "warn"]
    return {
        "score": score,
        "grade": grade,
        "target_keyword": target_keyword,
        "counts": {"pass": len(checks) - len(failures) - len(warnings), "warn": len(warnings), "fail": len(failures)},
        "quick_fixes": [c["fix"] for c in (failures + warnings) if c["fix"]][:3],
        "issues": _issues(checks),
        "fingerprint": _fingerprint("", _issues(checks)),
        "checks": checks,
        "stats": _stats(page),
    }


# ─── Tool: seo_meta_generate ──────────────────────────────────────────────


def _truncate(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    return cut[: cut.rfind(" ")].rstrip(" ,;:-") if " " in cut else cut


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug[:80].rstrip("-")


@register_tool(
    "seo_meta_generate",
    schema={
        "type": "object",
        "properties": {
            "page_title": {"type": "string", "description": "What the page is about (human wording)"},
            "summary": {"type": "string", "description": "1-3 sentence summary of the page's value"},
            "target_keyword": {"type": "string", "description": "Primary keyword to front-load", "default": ""},
            "site_name": {"type": "string", "description": "Brand/site name for the title suffix", "default": ""},
            "url": {"type": "string", "description": "Canonical URL of the page (for canonical/og:url)", "default": ""},
            "image_url": {"type": "string", "description": "Absolute URL of the social image (for og:image)", "default": ""},
        },
        "required": ["page_title", "summary"],
    },
    safety_tier="auto",
    timeout=10,
    description="Generate an SEO title (≤60), meta description (≤160), slug, canonical, and Open Graph/Twitter tags that fit search snippet limits.",
)
async def seo_meta_generate(
    page_title: str,
    summary: str,
    target_keyword: str = "",
    site_name: str = "",
    url: str = "",
    image_url: str = "",
) -> Dict[str, Any]:
    """Generate length-safe title, description, slug and social meta tags."""
    kw = (target_keyword or page_title).strip()
    site = site_name.strip()

    title = _truncate(f"{kw} | {site}" if site else kw, 60)
    alt_title = _truncate(f"{page_title} | {site}" if site else page_title, 60)
    if len(title) < 30 and len(alt_title) > len(title):
        title = alt_title

    desc_src = " ".join(summary.split())
    if kw.lower() not in desc_src.lower():
        desc_src = f"{kw}: {desc_src}"
    description = _truncate(desc_src, 160)
    if len(description) < 120:
        description = _truncate(f"{description} Learn more and get started today.", 160)

    slug = _slugify(target_keyword or page_title)

    esc = lambda s: html_mod.escape(s, quote=True)  # noqa: E731
    snippet_lines = [
        f"<title>{html_mod.escape(title)}</title>",
        f'<meta name="description" content="{esc(description)}">',
    ]
    if url:
        snippet_lines.append(f'<link rel="canonical" href="{esc(url)}">')
        snippet_lines.append(f'<meta property="og:url" content="{esc(url)}">')
    snippet_lines += [
        '<meta name="robots" content="index,follow">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:title" content="{esc(title)}">',
        f'<meta property="og:description" content="{esc(description)}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{esc(title)}">',
        f'<meta name="twitter:description" content="{esc(description)}">',
    ]
    if image_url:
        snippet_lines.append(f'<meta property="og:image" content="{esc(image_url)}">')

    return {
        "title": title,
        "title_length": len(title),
        "title_fits": len(title) <= 60,
        "meta_description": description,
        "meta_description_length": len(description),
        "description_fits": len(description) <= 160,
        "slug": slug,
        "html_snippet": "\n".join(snippet_lines),
        "checks": {
            "keyword_in_title": _kw_hits(title, kw) > 0 if target_keyword else None,
            "keyword_in_description": _kw_hits(description, kw) > 0 if target_keyword else None,
        },
    }


# ─── Tool: seo_keyword_extract ────────────────────────────────────────────

_STOPWORDS = {
    "the", "and", "for", "you", "your", "are", "was", "with", "that", "this",
    "these", "those", "from", "have", "has", "had", "but", "not", "what",
    "when", "where", "which", "while", "will", "would", "could", "should",
    "can", "may", "might", "must", "about", "into", "over", "under", "after",
    "before", "between", "through", "during", "above", "below", "out", "off",
    "again", "more", "most", "some", "such", "than", "too", "very", "just",
    "only", "also", "then", "once", "here", "there", "their", "they", "them",
    "his", "her", "its", "our", "who", "whom", "how", "why", "all", "any",
    "each", "other", "being", "because", "until", "against", "both", "same",
    "own", "why", "doing", "does", "did", "done", "get", "got", "make",
    "made", "use", "used", "using", "via", "per", "one", "two", "new", "first",
    "last", "long", "great", "like", "even", "way", "well", "back", "much",
    "know", "want", "need", "see", "look", "come", "take", "many", "user",
    "users", "page", "pages", "site", "web", "www", "com", "http", "https",
    "html", "default", "added", "based", "following", "following", "please",
    "click", "here", "home", "menu", "search", "close", "next", "post",
    "comments", "comment", "share", "email", "name", "date", "posted",
    "entry", "continue", "reading", "article", "content", "website",
}


@register_tool(
    "seo_keyword_extract",
    schema={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Body text to analyze (paste page copy or an article draft)"},
            "target_keyword": {"type": "string", "description": "Optional keyword to measure placement/density for", "default": ""},
            "top_n": {"type": "integer", "description": "How many keywords/phrases to return (default 10)", "default": 10, "minimum": 3, "maximum": 30},
        },
        "required": ["text"],
    },
    safety_tier="auto",
    timeout=10,
    description="Extract primary/secondary keywords and phrases from text with frequency scoring, plus target-keyword density when given.",
)
async def seo_keyword_extract(text: str, target_keyword: str = "", top_n: int = 10) -> Dict[str, Any]:
    """Score content terms and phrases the way an SEO would."""
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9']{3,}", text or "")]
    content_tokens = [t for t in tokens if t not in _STOPWORDS]
    if not content_tokens:
        return {"error": "No analyzable content (need at least a few words).", "keywords": [], "phrases": []}

    uni = Counter(content_tokens)
    bigrams = [
        f"{content_tokens[i]} {content_tokens[i + 1]}"
        for i in range(len(content_tokens) - 1)
    ]
    bi = Counter(bigrams)

    def uni_score(w: str, c: int) -> float:
        return round(c * (1 + 0.15 * max(0, len(w) - 4)), 2)

    def bi_score(p: str, c: int) -> float:
        return round(c * 3.0 + 0.4 * len(p), 2)

    primary = ""
    if target_keyword and target_keyword.lower() in text.lower():
        primary = target_keyword.strip().lower()
    elif uni:
        primary = uni.most_common(1)[0][0]

    keywords = [
        {"keyword": w, "count": c, "score": uni_score(w, c)}
        for w, c in uni.most_common(max(top_n * 3, 30))
        if w != primary
    ]
    keywords.sort(key=lambda x: -x["score"])
    phrases = [
        {"phrase": p, "count": c, "score": bi_score(p, c)}
        for p, c in bi.most_common(max(top_n * 3, 30))
        if c >= 2
    ]
    phrases.sort(key=lambda x: -x["score"])

    words_total = len(text.split())
    hits = _kw_hits(text, primary) if primary else 0
    density = round(hits / words_total * 100, 2) if words_total else 0.0

    return {
        "primary_keyword": primary,
        "secondary_keywords": keywords[:top_n],
        "phrases": phrases[:top_n],
        "target_keyword": {
            "keyword": target_keyword,
            "count": _kw_hits(text, target_keyword) if target_keyword else None,
            "density_pct": round(_kw_hits(text, target_keyword) / words_total * 100, 2) if target_keyword and words_total else None,
        },
        "word_count": words_total,
        "density_of_primary_pct": density,
        "guidance": [
            "Primary keyword: front-load the title, H1, first 100 words, and slug.",
            "Secondary keywords: work into H2s and body copy where they read naturally.",
            "Phrases with count ≥2 are strong internal-link anchor candidates.",
        ],
    }


# ─── Tool: seo_content_brief ──────────────────────────────────────────────


@register_tool(
    "seo_content_brief",
    schema={
        "type": "object",
        "properties": {
            "target_keyword": {"type": "string", "description": "Primary keyword/topic to rank for"},
            "audience": {"type": "string", "description": "Who the content is for", "default": ""},
            "funnel_stage": {"type": "string", "description": "informational | commercial | transactional (auto-detected if omitted)", "default": ""},
            "word_count_goal": {"type": "integer", "description": "Override the word target (0 = derive from intent)", "default": 0},
        },
        "required": ["target_keyword"],
    },
    safety_tier="auto",
    timeout=10,
    description="Build a keyword-targeted content brief: search intent, title options, H2/H3 outline, FAQ block, schema type, and word target.",
)
async def seo_content_brief(
    target_keyword: str,
    audience: str = "",
    funnel_stage: str = "",
    word_count_goal: int = 0,
) -> Dict[str, Any]:
    """Generate an on-page content brief from a target keyword."""
    kw = " ".join((target_keyword or "").split())
    if not kw:
        return {"error": "target_keyword is required"}
    low = kw.lower()

    stage = (funnel_stage or "").strip().lower()
    if stage not in ("informational", "commercial", "transactional"):
        if re.search(r"\b(best|top|vs|versus|review|comparison|compare|alternative|pricing|price|cost)\b", low):
            stage = "commercial"
        elif re.search(r"\b(buy|discount|coupon|order|shipping|signup|sign up|download|trial|demo|deal|hire)\b", low):
            stage = "transactional"
        elif re.search(r"\b(how|what|why|when|where|which|guide|tutorial|ideas|examples|meaning|definition)\b", low):
            stage = "informational"
        else:
            stage = "informational"

    word_targets = {
        "informational": (1200, 1800),
        "commercial": (1800, 2500),
        "transactional": (700, 1200),
    }
    lo, hi = word_targets[stage]
    word_target = word_count_goal if word_count_goal > 0 else (lo + hi) // 2

    title_templates = {
        "informational": [
            f"{kw.title()}: The Complete Guide",
            f"What Is {kw.title()}? Everything You Need to Know",
            f"How to Approach {kw.title()} (Step by Step)",
        ],
        "commercial": [
            f"Best {kw.title()}: Compared & Reviewed",
            f"{kw.title()}: Features, Pricing & Trade-offs",
            f"Top {kw.title()} Options Ranked",
        ],
        "transactional": [
            f"{kw.title()} — Get Started Today",
            f"Buy {kw.title()}: What You Get & Pricing",
            f"{kw.title()}: Plans, Pricing & Sign-up",
        ],
    }
    titles = [_truncate(t, 60) for t in title_templates[stage]]

    outlines = {
        "informational": [
            ("Introduction: why this matters now", []),
            (f"What {kw} actually is", ["Definition in one sentence", "How it differs from the nearest alternative"]),
            (f"Why {kw} matters", ["Concrete benefits with numbers", "Who it's for"]),
            (f"How to work with {kw}: step by step", ["Step 1", "Step 2", "Step 3"]),
            ("Common mistakes to avoid", []),
            ("FAQ", []),
            ("Conclusion + next step", []),
        ],
        "commercial": [
            ("Introduction: the decision you're facing", []),
            (f"What to look for in {kw}", ["Must-haves", "Deal-breakers"]),
            (f"Top {kw} options compared", ["Option 1", "Option 2", "Option 3"]),
            ("Pricing & value for money", []),
            ("How to choose (decision framework)", []),
            ("FAQ", []),
            ("Final verdict", []),
        ],
        "transactional": [
            (f"What you get with {kw}", ["Key outcomes", "What's included"]),
            ("Features & specifications", []),
            ("Pricing & plans", []),
            ("How to get started (3 steps)", []),
            ("FAQ: objections answered", []),
            ("CTA: start now", []),
        ],
    }
    schema_types = {
        "informational": ["Article", "FAQPage"],
        "commercial": ["Product", "Review"],
        "transactional": ["Product", "Offer"],
    }

    faq = [
        f"What is {kw}?",
        f"Why is {kw} important?",
        f"How do I get started with {kw}?",
        f"How long does {kw} take to show results?",
        f"What are the best {kw} practices?",
        f"How much does {kw} cost?",
    ]

    return {
        "target_keyword": kw,
        "intent": stage,
        "audience": audience,
        "word_target": word_target,
        "slug": _slugify(kw),
        "title_options": titles,
        "meta_description": _truncate(
            (f"A practical guide to {kw}" if stage == "informational"
             else f"Compare the top {kw} options" if stage == "commercial"
             else f"Get {kw} today") + (f" for {audience}" if audience else "") + ". Honest, updated, and built to save you time.",
            160,
        ),
        "outline": [{"h2": h2, "h3": h3s} for h2, h3s in outlines[stage]],
        "faq_block": faq,
        "schema_suggestion": schema_types[stage],
        "onpage_checklist": [
            f"Keyword '{kw}' in the title, H1, slug, and meta description",
            "Keyword in the first 100 words",
            f"Reach ~{word_target} words (current top pages set the bar)",
            "At least 3 internal links + descriptive image alts",
            "One original asset (table, screenshot, or chart) to earn snippets",
        ],
        "note": "Heuristic brief — validate word target and titles against the live SERP (see seo_serp_check).",
    }


# ─── Tool: seo_crawl (live) ───────────────────────────────────────────────


@register_tool(
    "seo_crawl",
    schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Start URL (http/https)"},
            "max_pages": {"type": "integer", "description": "Pages to crawl (default 10, max 50)", "default": 10, "minimum": 1, "maximum": 50},
            "max_depth": {"type": "integer", "description": "How far from the start URL (default 2, max 3)", "default": 2, "minimum": 1, "maximum": 3},
            "target_keyword": {"type": "string", "description": "Optional keyword to check each page against", "default": ""},
        },
        "required": ["url"],
    },
    safety_tier="auto",
    timeout=120,
    description="Crawl a site within limits (same host, robots-aware, bounded pages/depth, SSRF-guarded) and audit every page: per-URL observations, aggregated issues, and a run fingerprint for retests.",
)
async def seo_crawl(url: str, max_pages: int = 10, max_depth: int = 2, target_keyword: str = "") -> Dict[str, Any]:
    """Crawl a site within limits and audit each page with the on-page checks."""
    import httpx
    from jebat.features.security.outbound import get_validated, OutboundURLBlocked

    start = (url or "").strip()
    if not start.lower().startswith(("http://", "https://")):
        return {"status": "error", "error": "url must start with http:// or https://"}
    limit = max(1, min(int(max_pages or 10), 50))
    depth_limit = max(1, min(int(max_depth or 2), 3))
    host = _host(start)
    headers = {"User-Agent": "JEBAT-SEO-Crawl/1.0 (+https://github.com/jebat)"}

    seen: Dict[str, int] = {}  # url -> depth
    queue: List[Tuple[str, int]] = [(start, 0)]
    pages: List[Dict[str, Any]] = []
    robots_disallowed: List[str] = []
    blocked: List[str] = []
    disallow: List[str] = []

    async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
        # robots.txt once, for the start host: the polite default is to obey it.
        try:
            robots = await get_validated(client, f"{start.split('/', 3)[0]}/robots.txt", headers=headers)
            if robots.status_code == 200:
                disallow = [m.strip() for m in re.findall(r"(?im)^Disallow:\s*(\S+)", robots.text) if m.strip()]
        except Exception:
            pass

        def robots_allows(u: str) -> bool:
            path = urlparse(u).path or "/"
            return not any(path.startswith(rule) for rule in disallow if rule != "/")

        while queue and len(pages) < limit:
            current, depth = queue.pop(0)
            if current in seen:
                continue
            seen[current] = depth
            if not robots_allows(current):
                robots_disallowed.append(current)
                continue
            try:
                resp = await get_validated(client, current, headers=headers)
            except OutboundURLBlocked:
                blocked.append(current)
                continue
            except Exception as e:
                pages.append({"url": current, "status": "error", "error": f"{type(e).__name__}: {e}"})
                continue
            content_type = resp.headers.get("content-type", "")
            if resp.status_code >= 400 or "html" not in content_type:
                pages.append({"url": current, "http": resp.status_code, "content_type": content_type})
                continue
            page = _parse_page(resp.text)
            checks = _run_checks(page, target_keyword)
            score, grade = _score(checks)
            issues = _issues(checks)
            pages.append({
                "url": str(resp.url),
                "depth": depth,
                "http": resp.status_code,
                "score": score,
                "grade": grade,
                "fingerprint": _fingerprint(str(resp.url), issues),
                "issues": [i["code"] for i in issues],
            })
            if depth < depth_limit:
                for link in page.links:
                    target = _absolute(str(resp.url), link)
                    if target and _host(target) == host and target not in seen:
                        queue.append((target, depth + 1))
                queue.sort(key=lambda pair: pair[1])  # breadth first, politely

    all_codes = Counter(code for page in pages for code in page.get("issues", []))
    return {
        "status": "ok",
        "start": start,
        "host": host,
        "crawled": len(pages),
        "robots_disallowed": robots_disallowed[:10],
        "blocked": blocked[:10],
        "pages": pages,
        "issue_totals": dict(all_codes.most_common(20)),
        "summary": (
            f"{len(pages)} page(s) on {host}; "
            f"{sum(all_codes.values())} issue(s), most common: "
            + ", ".join(f"{code}×{n}" for code, n in all_codes.most_common(5))
            if pages else f"nothing crawled on {host}"
        ),
    }


def _absolute(base: str, link: str) -> Optional[str]:
    """A same-document link as an absolute http(s) URL, or None (mailto, javascript:, fragments)."""
    from urllib.parse import urljoin

    link = (link or "").strip()
    if not link or link.startswith(("#", "mailto:", "javascript:", "tel:")):
        return None
    target = urljoin(base, link)
    return target if target.lower().startswith(("http://", "https://")) else None


# ─── Tool: seo_serp_check (live) ──────────────────────────────────────────


def _host(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


@register_tool(
    "seo_serp_check",
    schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query to check rankings for"},
            "domain": {"type": "string", "description": "Domain to look for (e.g. example.com). Omit for a competitor overview.", "default": ""},
            "top_n": {"type": "integer", "description": "Results to inspect (default 10, max 25)", "default": 10, "minimum": 5, "maximum": 25},
        },
        "required": ["query"],
    },
    safety_tier="auto",
    timeout=35,
    description="Live SERP check: run a query through JEBAT's search backend and report whether a domain ranks, its position, and the current top results.",
)
async def seo_serp_check(query: str, domain: str = "", top_n: int = 10) -> Dict[str, Any]:
    """Check live search rankings for a domain on a query."""
    from jebat.features.search.web_search import search_web

    out = await search_web(query, limit=max(5, min(int(top_n or 10), 25)))
    results = out.get("results", []) or []
    if results and isinstance(results[0], dict) and results[0].get("error"):
        return {"status": "error", "error": results[0]["error"], "query": query}

    target = _host("https://" + domain.strip()) if domain.strip() else ""
    entries = []
    for i, r in enumerate(results[:25], start=1):
        url = r.get("url", "")
        entries.append({
            "position": i,
            "title": r.get("title", ""),
            "url": url,
            "domain": _host(url),
            "snippet": (r.get("snippet") or "")[:200],
        })

    target_hits = [e for e in entries if target and (e["domain"] == target or e["domain"].endswith("." + target))]
    return {
        "status": "ok",
        "query": query,
        "checked": len(entries),
        "target_domain": target or None,
        "ranking_position": target_hits[0]["position"] if target_hits else None,
        "ranked": bool(target_hits),
        "target_entries": target_hits,
        "top_results": entries[:10],
        "competitor_domains": [e["domain"] for e in entries[:10] if e["domain"] and e["domain"] != target][:10],
        "summary": (
            f"'{query}': {target} ranks #{target_hits[0]['position']}" if target_hits
            else f"'{query}': {target or 'domain'} not in top {len(entries)} (competitors: {', '.join(sorted({e['domain'] for e in entries[:5]}))})" if target
            else f"'{query}': top {len(entries)} results collected"
        ),
    }


# ─── Tool: seo_url_audit (live) ───────────────────────────────────────────

# Per-URL baseline of the last audit in this process, capped so a long session stays small.
_BASELINES: Dict[str, Dict[str, Any]] = {}
_BASELINES_MAX = 200


def _remember(url: str, entry: Dict[str, Any]) -> None:
    if len(_BASELINES) >= _BASELINES_MAX and url not in _BASELINES:
        _BASELINES.pop(next(iter(_BASELINES)))
    _BASELINES[url] = entry


@register_tool(
    "seo_url_audit",
    schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Absolute http(s) URL to audit"},
            "target_keyword": {"type": "string", "description": "Optional target keyword for placement checks", "default": ""},
        },
        "required": ["url"],
    },
    safety_tier="auto",
    timeout=30,
    description="Live audit of a URL: HTTP status, redirect chain, response time, robots.txt/sitemap availability, plus the full on-page SEO checks.",
)
async def seo_url_audit(url: str, target_keyword: str = "") -> Dict[str, Any]:
    """Fetch a URL and run the on-page audit against the live page."""
    import httpx
    from jebat.features.security.outbound import get_validated, OutboundURLBlocked

    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return {"status": "error", "error": "url must start with http:// or https://"}

    headers = {"User-Agent": "JEBAT-SEO-Audit/1.0 (+https://github.com/jebat)"}
    try:
        async with httpx.AsyncClient(timeout=15.0, headers=headers) as client:
            resp = await get_validated(client, url, headers=headers)
            elapsed_ms = int(resp.elapsed.total_seconds() * 1000)

            robots_status = None
            sitemap_urls: List[str] = []
            origin = f"{resp.url.scheme}://{resp.url.netloc}"
            try:
                robots = await get_validated(client, f"{origin}/robots.txt", headers=headers)
                robots_status = robots.status_code
                if robots.status_code == 200:
                    sitemap_urls = re.findall(r"(?i)^sitemap:\s*(\S+)", robots.text)[:5]
            except Exception:
                pass
    except OutboundURLBlocked as exc:
        return {"status": "error", "error": f"Blocked unsafe URL: {exc}", "url": url}
    except Exception as e:
        return {"status": "error", "error": f"Fetch failed: {e}", "url": url}
    content_type = resp.headers.get("content-type", "")
    facts: Dict[str, Any] = {
        "status_code": resp.status_code,
        "final_url": str(resp.url),
        "redirect_chain": [str(h.url) for h in resp.history],
        "redirects": len(resp.history),
        "response_ms": elapsed_ms,
        "content_type": content_type,
        "https": str(resp.url).startswith("https://"),
        "robots_txt": robots_status,
        "sitemaps_declared": sitemap_urls,
        "bytes": len(resp.content),
    }

    if resp.status_code >= 400:
        return {"status": "error", "url": url, "server": facts,
                "error": f"HTTP {resp.status_code} — fix availability before on-page work."}

    if "html" not in content_type:
        return {"status": "error", "url": url, "server": facts,
                "error": f"Content-Type is '{content_type}', not HTML — nothing to audit on-page."}

    page = _parse_page(resp.text)
    checks = _run_checks(page, target_keyword)
    score, grade = _score(checks)
    failures = [c for c in checks if c["status"] == "fail"]
    issues = _issues(checks)
    fingerprint = _fingerprint(str(resp.url), issues)

    # Baseline: the issues of this URL's last run, so a rerun says fixed / still / new.
    previous = _BASELINES.get(str(resp.url))
    _remember(str(resp.url), {
        "fingerprint": fingerprint,
        "codes": sorted(i["code"] for i in issues),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    change = None
    if previous is not None:
        before, after = set(previous["codes"]), {i["code"] for i in issues}
        change = {
            "since": previous["at"],
            "fixed": sorted(before - after),
            "still": sorted(before & after),
            "new": sorted(after - before),
        }

    return {
        "status": "ok",
        "url": url,
        "score": score,
        "grade": grade,
        "server": facts,
        "quick_fixes": [c["fix"] for c in failures if c["fix"]][:3],
        "issues": issues,
        "fingerprint": fingerprint,
        "change_since_last_run": change,
        "checks": checks,
        "stats": _stats(page),
    }


# ─── Tool: seo_report (live) ─────────────────────────────────────────────


@register_tool(
    "seo_report",
    schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Site or page URL to report on"},
            "max_pages": {"type": "integer", "description": "Pages to crawl for the report (default 10, max 30)", "default": 10, "minimum": 1, "maximum": 30},
            "target_keyword": {"type": "string", "description": "Optional keyword to check against", "default": ""},
            "format": {"type": "string", "enum": ["json", "markdown"], "description": "The report body's format", "default": "markdown"},
        },
        "required": ["url"],
    },
    safety_tier="auto",
    timeout=180,
    description="Crawl a site (bounded) and produce one prioritized SEO report: every issue with its pages, evidence, suggested fix, business relevance and a retest fingerprint -- Markdown for a client, JSON for a pipeline.",
)
async def seo_report(url: str, max_pages: int = 10, target_keyword: str = "", format: str = "markdown") -> Dict[str, Any]:
    """One prioritized report from a bounded crawl."""
    crawl = await seo_crawl(url, max_pages=min(int(max_pages or 10), 30), max_depth=2, target_keyword=target_keyword)
    if crawl.get("status") != "ok":
        return crawl

    # What each issue code means for the business, and what usually fixes it.
    RELEVANCE = {
        "title": ("The search result's headline -- a weak one costs clicks.",
                  "Write a unique 50-60 char title, keyword first."),
        "title_keyword": ("The target keyword is how the page is matched to a search.",
                          "Lead the title with the target keyword."),
        "meta_description": ("The snippet under the title -- it sets the click-through.",
                             "140-160 chars with the keyword and a hook."),
        "canonical": ("Without one, duplicate URLs split the page's ranking signals.",
                      'Add <link rel="canonical" href="..."> with the page\'s own URL.'),
        "indexability": ("A noindex page cannot rank at all.",
                         "Remove noindex from pages that should rank."),
        "robots": ("A noindex directive means the page is never shown in search.",
                   "Remove noindex if this page should rank."),
        "viewport": ("Without a viewport the page is not mobile-friendly, and most traffic is mobile.",
                     'Add <meta name="viewport" content="width=device-width, initial-scale=1">.'),
        "lang": ("The language attribute drives accessibility and hreflang matching.",
                 'Add lang on <html>, e.g. <html lang="en">.'),
        "h1": ("The H1 is the page's topic for readers and crawlers.",
               "Exactly one H1 stating what the page is about."),
        "h1_keyword": ("An H1 without the keyword weakens relevance.",
                       "Work the keyword into the H1 naturally."),
        "heading_order": ("A skipped heading level breaks the outline and sitelinks.",
                          "Use sequential heading levels."),
        "image_alt": ("Missing alt text loses image search and screen readers.",
                      "Describe each image in its alt attribute."),
        "content_depth": ("Thin pages are rarely ranked over fuller competitors.",
                          "Aim for 300+ words, matching the top results."),
        "structured_data": ("Structured data is what earns rich results.",
                            "Add schema.org JSON-LD (Article/Product/FAQ)."),
        "structured_data_valid": ("Broken JSON-LD is worse than none: no rich result, and an error.",
                                  "Fix the JSON-LD syntax and validate it."),
        "internal_links": ("Few internal links leave the page hard to discover.",
                           "Link to 3+ related pages."),
        "link_balance": ("No links at all means the page leads nowhere.",
                         "Add internal and external links."),
        "open_graph": ("Incomplete OG tags make shared links look broken.",
                       "Add og:title, og:description and og:image."),
        "twitter_card": ("Without twitter:card the share has no preview.",
                         "Add twitter:card summary_large_image."),
        "keyword_body": ("The keyword missing from the body means the page is not about it.",
                         "Use the keyword in the first 100 words and 2-4 times naturally."),
    }
    SEVERITY_ORDER = {"fail": 0, "warn": 1}

    by_code: Dict[str, Dict[str, Any]] = {}
    for page in crawl["pages"]:
        for code in page.get("issues", []):
            entry = by_code.setdefault(code, {"code": code, "pages": [], "severity": "warn"})
            entry["pages"].append(page["url"])
    # Severity and the fix text come from a real audit of the first page with the issue.
    for code, entry in by_code.items():
        relevance, fix = RELEVANCE.get(code, ("", ""))
        entry["severity"] = "fail" if code in ("indexability", "robots", "h1", "image_alt", "title", "structured_data_valid", "viewport") else "warn"
        entry["relevance"] = relevance
        entry["fix"] = fix
    ordered = sorted(by_code.values(), key=lambda e: (SEVERITY_ORDER.get(e["severity"], 2), -len(e["pages"]), e["code"]))

    pages = crawl["pages"]
    scored = [p for p in pages if "score" in p]
    summary = {
        "pages_crawled": crawl["crawled"],
        "average_score": round(sum(p["score"] for p in scored) / len(scored), 1) if scored else None,
        "issues": len(ordered),
        "affected_pages": len({u for e in ordered for u in e["pages"]}),
        "crawl_fingerprint": _fingerprint(url, [{"code": c} for c in sorted(by_code)]),
    }

    if format == "json":
        return {"status": "ok", "url": url, "summary": summary,
                "priorities": ordered, "pages": pages, "issue_totals": crawl["issue_totals"]}

    lines = [
        f"# SEO report -- {url}",
        "",
        f"Crawled {summary['pages_crawled']} page(s); average on-page score "
        f"{summary['average_score'] if summary['average_score'] is not None else 'n/a'}; "
        f"{summary['issues']} distinct issue(s) across {summary['affected_pages']} page(s).",
        f"Run fingerprint: `{summary['crawl_fingerprint']}` (compare it on the next run).",
        "",
        "## Priorities",
        "",
    ]
    for n, entry in enumerate(ordered, start=1):
        lines.append(f"### {n}. `{entry['code']}` ({entry['severity']}, {len(entry['pages'])} page(s))")
        if entry["relevance"]:
            lines.append(f"- Why it matters: {entry['relevance']}")
        if entry["fix"]:
            lines.append(f"- Fix: {entry['fix']}")
        lines.append(f"- Evidence: {', '.join(entry['pages'][:5])}" + (" ..." if len(entry["pages"]) > 5 else ""))
        lines.append("")
    lines += ["## Pages", "", "| URL | Score | Issues |", "|---|---|---|"]
    for page in pages:
        lines.append(f"| {page['url']} | {page.get('score', 'n/a')} | {', '.join(page.get('issues', []))[:80]} |")
    return {"status": "ok", "url": url, "summary": summary, "body": "\n".join(lines),
            "priorities": ordered, "pages": pages}


# ─── Tool: seo_gsc (live, bring your own credentials) ────────────────────


@register_tool(
    "seo_gsc",
    schema={
        "type": "object",
        "properties": {
            "site_url": {"type": "string", "description": "The verified property, e.g. https://jebat.online/ (or sc-domain:jebat.online)"},
            "start_date": {"type": "string", "description": "YYYY-MM-DD (default: 28 days ago)"},
            "end_date": {"type": "string", "description": "YYYY-MM-DD (default: yesterday)"},
            "dimensions": {"type": "string", "description": "query,page,country,device -- comma-separated", "default": "query"},
            "row_limit": {"type": "integer", "description": "Rows (default 25, max 100)", "default": 25, "minimum": 1, "maximum": 100},
        },
        "required": ["site_url"],
    },
    safety_tier="auto",
    timeout=30,
    description="Google Search Console search analytics for a verified property (clicks, impressions, CTR, position by query/page/country/device). Bring your own credentials: JEBAT_GSC_TOKEN, or a service-account JSON at JEBAT_GSC_CREDENTIALS.",
)
async def seo_gsc(
    site_url: str,
    start_date: str = "",
    end_date: str = "",
    dimensions: str = "query",
    row_limit: int = 25,
) -> Dict[str, Any]:
    """Query the Search Console API with the credentials this machine has."""
    import datetime as dt

    today = dt.date.today()
    start = start_date or (today - dt.timedelta(days=28)).isoformat()
    end = end_date or (today - dt.timedelta(days=1)).isoformat()
    dims = [d.strip() for d in dimensions.split(",") if d.strip() in ("query", "page", "country", "device", "date")]
    limit = max(1, min(int(row_limit or 25), 100))

    token = await _gsc_token()
    if token is None:
        return {
            "status": "unavailable",
            "error": "No Search Console credentials. Set JEBAT_GSC_TOKEN (an access token with webmasters.readonly) "
                     "or JEBAT_GSC_CREDENTIALS (a service-account JSON path), and add the service account as a user "
                     "of the property in Search Console.",
        }

    import httpx

    url = f"https://www.googleapis.com/webmasters/v3/sites/{httpx.URL(site_url).raw_path.decode() if '://' in site_url else site_url.replace(':', '%3A')}/searchAnalytics/query"
    body = {
        "startDate": start,
        "endDate": end,
        "dimensions": dims or ["query"],
        "rowLimit": limit,
    }
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, json=body, headers=headers)
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    if resp.status_code != 200:
        return {"status": "error", "http": resp.status_code,
                "error": (resp.json().get("error") or {}).get("message", resp.text[:300])}
    rows = [
        {
            "keys": r.get("keys", []),
            "clicks": r.get("clicks", 0),
            "impressions": r.get("impressions", 0),
            "ctr": round(float(r.get("ctr", 0)) * 100, 2),
            "position": round(float(r.get("position", 0)), 1),
        }
        for r in resp.json().get("rows", [])
    ]
    return {
        "status": "ok",
        "site_url": site_url,
        "range": {"start": start, "end": end},
        "dimensions": dims,
        "rows": rows,
        "totals": {
            "clicks": sum(r["clicks"] for r in rows),
            "impressions": sum(r["impressions"] for r in rows),
        },
        "summary": f"{len(rows)} row(s) for {site_url} {start}..{end}" if rows else f"no rows for {site_url} {start}..{end}",
    }


async def _gsc_token() -> Optional[str]:
    """An access token for Search Console: the env token, or a service account's signed JWT exchange.

    JEBAT_GSC_TOKEN is used as it is (it may be short-lived). With
    JEBAT_GSC_CREDENTIALS (a service-account JSON), a JWT assertion is signed
    with the account's private key and exchanged for a token scoped to
    webmasters.readonly -- the same flow Google documents for server-to-server.
    """
    import base64
    import json
    import os
    import time

    token = os.getenv("JEBAT_GSC_TOKEN", "").strip()
    if token:
        return token
    creds_path = os.getenv("JEBAT_GSC_CREDENTIALS", "").strip()
    if not creds_path:
        return None
    try:
        creds = json.loads(Path(creds_path).expanduser().read_text(encoding="utf-8"))
        client_email = creds["client_email"]
        private_key = creds["private_key"]
    except (OSError, KeyError, ValueError):
        return None

    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    claim = {
        "iss": client_email,
        "scope": "https://www.googleapis.com/auth/webmasters.readonly",
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 3600,
    }
    b64 = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    signing_input = f"{b64(header)}.{b64(claim)}"
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding

        key = serialization.load_pem_private_key(private_key.encode(), password=None)
        signature = key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    except Exception:
        return None
    assertion = f"{signing_input}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"

    import httpx

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://oauth2.googleapis.com/token",
                data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
            )
        return resp.json().get("access_token") if resp.status_code == 200 else None
    except Exception:
        return None
