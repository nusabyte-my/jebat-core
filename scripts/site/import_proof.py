"""One-time import of the old homepage's proof, workflow and feature sections into
scripts/site/pages/proof.html. Reads the pre-Neovim homepage from git (HEAD:index.html, the last
committed version) so the input never changes under us. Kept for the record.

Grids (cards, tiers, step lists) become .cards / .flow blocks; animations, chips, filter buttons
and copy buttons are dropped. Text, code, tables and links are kept as they were.

Run: python3 scripts/site/import_proof.py
"""
import re
import subprocess
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "scripts" / "site" / "pages" / "proof.html"

SECTIONS = [  # id in the old page, file name in the new tree
    ("how", "tool-call"), ("proof", "proof"), ("project-audit", "project-audit"), ("workbench", "workbench"),
    ("features", "features"), ("platform", "platform"), ("memory", "memory"), ("learning", "learning"),
    ("retrieval", "retrieval"), ("routing", "routing"), ("specialists", "specialists"), ("compare", "compare"),
    ("deploy", "deploy"),
]
DROP = ("svg", "img", "script", "style", "button", "input", "form", "canvas")
DROP_CLS = re.compile(r"(^|\s)(chips?|jchip|cat-chip|specialist-cats|code-copy|copy-feedback|copy-label|kicker|mcp-anim|ma-|orb-|"
                      r"demo-note|console-status|specialist-view|sd-empty|cap-tag|case-tag|harness-tag|wb-import-tag|pop|arr)")
GRID = re.compile(r"(grid|cards|steps|tiers|points|harness-list|wb-archetypes|wb-arch-list|ret-grid|route-grid|mem-grid|flow-diagram|audit-steps)")
STEPS = re.compile(r"(steps|flow-diagram|audit-steps|rstep|proof-steps)")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\U0001F000-\U0001F2FF\uFE0F\u200d]")
INLINE = {"a", "strong", "em", "b", "i", "code", "kbd", "br", "span", "small", "time", "sup", "sub"}


def text(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def inline(node):
    if isinstance(node, NavigableString):
        return esc(EMOJI.sub("", str(node)))
    if not isinstance(node, Tag) or node.name in DROP or DROP_CLS.search(" ".join(node.get("class", []))):
        return ""
    inner = "".join(inline(c) for c in node.children)
    n = {"b": "strong", "i": "em"}.get(node.name, node.name)
    if n == "a" and node.get("href"):
        return f'<a href="{node["href"]}">{inner}</a>'
    if n in ("strong", "em", "code", "kbd"):
        return f"<{n}>{inner}</{n}>"
    if n == "br":
        return "<br>"
    return inner


def card(el):
    el = el.__copy__() if False else el
    title_el = el.find(["h3", "h4", "h5", "strong", "b"])
    title = text(title_el) if title_el else ""
    if title_el:
        title_el.extract()
    tag_el = el.select_one(".tag, .t-sub, .fn, .rnum, .step-d")
    body = re.sub(r"\s+", " ", "".join(inline(c) for c in el.children)).strip()
    if not (title or body):
        return ""
    return f'<div class="card-win"><p class="cw-title">{esc(title) or "&nbsp;"}</p><p>{body}</p></div>'


def flow(el):
    kids = [k for k in el.children if isinstance(k, Tag)]
    if len(kids) == 1 and kids[0].name in ("ol", "ul"):
        kids = [k for k in kids[0].children if isinstance(k, Tag)]
    steps = []
    for k in kids:
        if DROP_CLS.search(" ".join(k.get("class", []))) or not text(k):
            continue
        t = k.find(["h3", "h4", "b", "strong"])
        title = text(t) if t else ""
        if t:
            t.extract()
        body = re.sub(r"\s+", " ", "".join(inline(c) for c in k.children)).strip()
        body = re.sub(r"^\d+\s*", "", body) if title else body
        steps.append(f'<li class="step"><p class="cw-title">{esc(title)}</p><p>{body}</p></li>' if title else f'<li class="step"><p>{body}</p></li>')
    return '<ol class="flow">\n' + "\n".join(steps) + "\n</ol>" if steps else ""


def block(el):
    if isinstance(el, NavigableString):
        t = str(el).strip()
        return f"<p>{esc(t)}</p>" if t else ""
    if not isinstance(el, Tag) or el.name in DROP:
        return ""
    cls = " ".join(el.get("class", []))
    if DROP_CLS.search(cls):
        return ""
    if el.name == "h2":
        return ""
    if el.name in ("h3", "h4"):
        return f"<h3>{esc(text(el))}</h3>"
    if el.name == "p":
        body = re.sub(r"\s+", " ", "".join(inline(c) for c in el.children)).strip()
        return f"<p>{body}</p>" if body else ""
    if el.name == "pre":
        return "<pre><code>" + esc(el.get_text().strip("\n")) + "</code></pre>"
    if el.name == "table":
        rows = []
        for tr in el.select("tr"):
            cells = "".join(f"<{c.name}>{re.sub(chr(10), ' ', ''.join(inline(x) for x in c.children)).strip()}</{c.name}>" for c in tr.find_all(["th", "td"]))
            rows.append(f"<tr>{cells}</tr>")
        return "<table>" + "".join(rows) + "</table>"
    if el.name in ("ul", "ol") and not GRID.search(cls):
        lis = [f"<li>{re.sub(r'\s+', ' ', ''.join(inline(c) for c in li.children)).strip()}</li>" for li in el.find_all("li", recursive=False)]
        return f"<{el.name}>" + "".join(lis) + f"</{el.name}>"
    if GRID.search(cls):
        if STEPS.search(cls):
            return flow(el)
        kids = [k for k in el.children if isinstance(k, Tag) and not DROP_CLS.search(" ".join(k.get("class", [])))]
        if len(kids) == 1 and kids[0].name in ("ul", "ol"):
            kids = kids[0].find_all("li", recursive=False)
        cards = [c for c in (card(k) for k in kids) if c]
        return '<div class="cards">\n' + "\n".join(cards) + "\n</div>" if cards else ""
    if "flow" in cls.split() and el.find(class_="fstep"):
        return flow(el)
    return "\n".join(filter(None, (block(c) for c in el.children)))


def main():
    html = subprocess.run(["git", "show", "HEAD:index.html"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    soup = BeautifulSoup(html, "html.parser")
    out = ["<!-- page: proof | h1: Proof -->",
           '<p class="lead">How a tool call is governed, what a project audit looks like, and what ships in the box. Recorded output only; nothing on this page runs a command.</p>', ""]
    for old, new in SECTIONS:
        sec = soup.select_one(f"section#{old}")
        if not sec:
            continue
        h2 = sec.find("h2")
        title = re.sub(r"\s+", " ", " ".join(h2.stripped_strings)) if h2 else new
        title = re.sub(r"\.(?=\S)", ". ", title)
        inner = "\n".join(filter(None, (block(c) for c in sec.children)))
        inner = re.sub(r"(<p>\s*</p>\n?)+", "", inner)
        # diagram labels flattened into one untitled step are noise, not content
        inner = re.sub(r'<ol class="flow">\n<li class="step"><p>[^<]*(?:<[^/][^>]*>[^<]*</[a-z]+>[^<]*)*</p></li>\n</ol>\n?', "", inner)
        out.append(f'<section id="{new}" data-file="proof/{new}.md">\n<h2>{esc(title)}</h2>\n{inner}\n</section>\n')
    OUT.write_text("\n".join(out))
    print(OUT, OUT.stat().st_size, "bytes,", len(SECTIONS), "sections")


if __name__ == "__main__":
    main()
