"""One-time import of the pre-Neovim pages into clean page sources.

Reads the old docs.html, install.html and harness.html (from git, commit given below, so the
input never changes under us) and writes body fragments to scripts/site/pages/<name>.html.
Those fragments are then edited by hand like any source; this script is kept for the record.

Mapping, old -> new:
  section[id] with h2         kept, ids preserved so inbound #anchors still work
  h4                          h3
  p, ul, ol, pre, table       kept, classes and inline styles removed
  .info-box.note/tip/warning  callout (render-markdown.nvim style: > [!NOTE])
  .card-grid / .roles / .cases / .gates / .steps   list of items
  emoji icons, svg icons, badges, search bars       dropped (DESIGN.md: no emoji as icons, no unbacked badges)

Run: python3 scripts/site/import_legacy.py
"""
import re
import subprocess
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "scripts" / "site" / "pages"
SOURCE_COMMIT = "HEAD"

KEEP = {"p", "ul", "ol", "li", "pre", "code", "table", "thead", "tbody", "tr", "th", "td", "caption",
        "a", "strong", "em", "b", "i", "br", "kbd", "h2", "h3"}
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\U0001F000-\U0001F2FF\uFE0F\u200d]")


def legacy(name):
    return subprocess.run(["git", "show", f"{SOURCE_COMMIT}:{name}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def text(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


def clean(node):
    """Return clean HTML for an inline/flow subtree: only KEEP tags, no attributes except href."""
    if isinstance(node, NavigableString):
        s = str(node)
        return EMOJI.sub("", s).replace("<", "&lt;").replace(">", "&gt;")
    if not isinstance(node, Tag):
        return ""
    if node.name in ("svg", "img", "script", "style", "input", "button"):
        return ""
    inner = "".join(clean(c) for c in node.children)
    if node.name not in KEEP:
        return inner
    name = {"b": "strong", "i": "em"}.get(node.name, node.name)
    if name == "a":
        href = node.get("href", "")
        return f'<a href="{href}">{inner}</a>' if href else inner
    if name == "br":
        return "<br>"
    if name == "pre":
        return "<pre><code>" + node.get_text().replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").strip("\n") + "</code></pre>"
    if name == "code" and node.parent and node.parent.name == "pre":
        return inner
    return f"<{name}>{inner}</{name}>"


def item_list(cards, title_sel=("h3", "h4", "b", ".tag")):
    lis = []
    for c in cards:
        title = None
        for sel in title_sel:
            t = c.select_one(sel)
            if t and text(t):
                title = text(t)
                t.extract()
                break
        href = c.get("href") if c.name == "a" else None
        tag = c.select_one(".tag")
        role = text(tag) if tag else ""
        if tag: tag.extract()
        writes = c.select_one(".writes")
        writes_txt = text(writes) if writes else ""
        if writes: writes.extract()
        for junk in c.select(".card-icon, .arrow, svg, img"):
            junk.extract()
        rest = " ".join(clean(x) for x in c.children if not (isinstance(x, NavigableString) and not x.strip()))
        rest = re.sub(r"</?p>", "", rest).strip()
        if role: title = f"{title} ({role.lower()})" if title else role
        if writes_txt: rest = (rest + " " if rest else "") + "Writes: " + writes_txt.split(" ", 1)[-1] + "."
        head = f'<a href="{href}"><strong>{title}</strong></a>' if (href and title) else (f"<strong>{title}</strong>" if title else "")
        sep = "" if not (head and rest) else (" " if title and title[-1] in ".:!?" else ". ")
        lis.append(f"<li>{head}{sep}{rest}</li>")
    return "<ul>\n" + "\n".join(lis) + "\n</ul>"


def callout(box):
    kind = next((k for k in ("warning", "tip", "note", "danger", "caution") if k in box.get("class", [])), "note")
    label = {"warning": "WARNING", "tip": "TIP", "note": "NOTE", "danger": "CAUTION", "caution": "CAUTION"}[kind]
    body = clean(box)
    body = re.sub(r"^\s*<strong>[^<]{0,4}(Version|Note|Tip|Warning|Heads up)?:?\s*</strong>\s*", "", body)
    return f'<div class="callout callout-{kind}" data-kind="{label}"><p>{body.strip()}</p></div>'


def block(el):
    """Convert one block-level element inside a section."""
    if not isinstance(el, Tag):
        return ""
    cls = el.get("class", [])
    if el.name in ("h2",):
        return f"<h2>{text(el)}</h2>"
    if el.name in ("h3", "h4"):
        return f"<h3>{text(el)}</h3>"
    if el.name in ("p", "ul", "ol", "pre", "table"):
        out = clean(el)
        return out if text(el) else ""
    if "info-box" in cls or "callout" in cls or "note" in cls:
        return callout(el)
    if any(k in cls for k in ("card-grid", "roles", "cases", "gates", "facts")):
        kids = [c for c in el.children if isinstance(c, Tag)]
        return item_list(kids)
    if "steps" in cls or "loop" in cls:
        lis = el.select("li") or [c for c in el.children if isinstance(c, Tag)]
        items = []
        for li in lis:
            b = li.select_one("b, strong, h3")
            title = text(b) if b else ""
            if b:
                b.extract()
            items.append(f"<li><strong>{title}</strong>{(' ' if title[-1:] in '.:!?' else '. ') if title else ''}{clean(li).replace('<li>', '').replace('</li>', '').strip()}</li>")
        return "<ol>\n" + "\n".join(items) + "\n</ol>"
    if "tbl-wrap" in cls:
        t = el.select_one("table")
        return clean(t) if t else ""
    if "tabs" in cls:
        return ""  # tab buttons; the tab-content panels follow as their own blocks
    if "tab-content" in cls:
        label = el.get("id", "").replace("-", " ").strip()
        inner = "\n".join(filter(None, (block(c) for c in el.children)))
        return (f"<h3>{label.capitalize()}</h3>\n" if label else "") + inner
    if el.name in ("div", "section", "header", "article") or "install-box" in cls or "code-block" in cls:
        return "\n".join(filter(None, (block(c) for c in el.children)))
    return ""


def page_sections(html, scope_sel="section"):
    soup = BeautifulSoup(html, "html.parser")
    for junk in soup.select("nav, footer, .foot, .footer, .topbar, .search-bar, .badge, .hero-badge, aside, script, style"):
        junk.extract()
    return soup


def to_source(sections, file_for):
    out = []
    for sec_id, title, inner in sections:
        out.append(f'<section id="{sec_id}" data-file="{file_for(sec_id)}">\n<h2>{title}</h2>\n{inner}\n</section>')
    return "\n\n".join(out) + "\n"


def import_docs():
    soup = page_sections(legacy("docs.html"))
    hero = soup.select_one(".docs-hero")
    lead = text(hero.select_one("p")) if hero else ""
    content = soup.select_one("#docContent")
    first_note = content.select_one(".info-box")
    intro = callout(first_note) if first_note else ""
    secs = []
    for sec in content.select("section[id]"):
        h2 = sec.select_one("h2")
        title = text(h2)
        h2.extract()
        inner = "\n".join(filter(None, (block(c) for c in sec.children)))
        secs.append((sec["id"], title, inner))
    groups = [(text(g.select_one(".sidebar-title")), [a["href"].lstrip("#") for a in g.select("a")])
              for g in BeautifulSoup(legacy("docs.html"), "html.parser").select(".sidebar-group")]
    group_of = {sid: g for g, ids in groups for sid in ids}
    slug = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    head = f'<p class="lead">{lead}</p>\n{intro}\n'
    (OUT / "docs.html").write_text(
        "<!-- page: docs | title: JEBAT documentation | h1: JEBAT documentation -->\n"
        + "<!-- groups: " + " ; ".join(f"{g}=" + ",".join(ids) for g, ids in groups) + " -->\n"
        + head + to_source(secs, lambda sid: f"docs/{slug(group_of.get(sid, 'docs'))}/{sid}.md"))
    return len(secs)


def import_generic(name, file_prefix):
    soup = page_sections(legacy(name))
    h1 = soup.select_one("h1")
    hero = h1.find_parent(["section", "header"]) if h1 else None
    lead_el = hero.select_one("p") if hero else None
    lead = clean(lead_el).replace("<p>", "").replace("</p>", "") if lead_el else ""
    hero_extra = ""
    if hero:
        for ul in hero.select("ul"):
            hero_extra += item_list([li for li in ul.select("li")], title_sel=("b", "strong"))
    secs = []
    n = 0
    for sec in soup.select("section"):
        if hero is not None and (sec is hero or hero in sec.parents):
            continue
        h2 = sec.select_one("h2")
        if not h2:
            continue
        title = text(h2)
        sid = sec.get("id") or re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        h2.extract()
        inner = "\n".join(filter(None, (block(c) for c in sec.children)))
        secs.append((sid, title, inner))
        n += 1
    (OUT / name).write_text(
        f"<!-- page: {name} | h1: {text(h1) if h1 else name} -->\n"
        + (f'<p class="lead">{lead}</p>\n' if lead else "") + hero_extra + "\n"
        + to_source(secs, lambda sid: f"{file_prefix}/{sid}.md"))
    return n


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    print("docs sections:", import_docs())
    print("install sections:", import_generic("install.html", "install"))
    print("harness sections:", import_generic("harness.html", "harness"))
