"""Build the site's web fonts from upstream releases.

Inputs (download first, see URLs below) in a work directory, default /tmp/nf:
  Monaspace Neon variable webfont, githubnext/monaspace v1.400, SIL OFL 1.1 with Reserved Font Name "Monaspace"
    https://github.com/githubnext/monaspace/releases/download/v1.400/monaspace-webfont-variable-v1.400.zip
  Symbols Nerd Font Mono, ryanoasis/nerd-fonts v3.5.1 (patcher MIT; each glyph keeps its source set's licence)
    https://github.com/ryanoasis/nerd-fonts/releases/download/v3.5.1/NerdFontsSymbolsOnly.tar.xz

Outputs in assets/fonts/:
  jebat-neon-400.woff2, jebat-neon-600.woff2   static instances of Monaspace Neon, Latin subset.
      Renamed "Jebat Neon": the OFL forbids a modified font (a subset is one) from using the
      Reserved Font Name. Credit and licence are in assets/fonts/LICENSES.md.
  jebat-icons.woff2   only the Nerd Font glyphs the site uses, listed in ICONS below.

Run: python3 scripts/site/build_fonts.py [/tmp/nf]
"""
import sys
from pathlib import Path

from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "assets" / "fonts"
WORK = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/nf")

TEXT = ("U+0020-007E,U+00A0-00FF,U+0131,U+0152-0153,U+2013-2014,U+2018-201E,U+2022,U+2026,U+2032-2033,"
        "U+2190-21FF,U+2212,U+22EE-22EF,U+2500-259F,U+25A0-25FF,U+2713-2717,U+276F,U+2770")

# name -> (codepoint, glyph set, licence of that set)
ICONS = {
    "pl-right":   (0xE0B0, "Powerline", "MIT"),
    "pl-left":    (0xE0B2, "Powerline", "MIT"),
    "pl-round-r": (0xE0B4, "Powerline Extra", "MIT"),
    "pl-round-l": (0xE0B6, "Powerline Extra", "MIT"),
    "branch":     (0xE0A0, "Powerline", "MIT"),
    "folder":     (0xE5FF, "Seti-UI + Custom", "MIT"),
    "folder-open": (0xE5FE, "Seti-UI + Custom", "MIT"),
    "markdown":   (0xE73E, "Devicons", "MIT"),
    "html":       (0xE736, "Devicons", "MIT"),
    "vim":        (0xE62B, "Seti-UI + Custom", "MIT"),
    "law":        (0xF495, "Octicons", "MIT"),
    "github":     (0xF09B, "Font Awesome", "SIL OFL 1.1"),
    "search":     (0xF002, "Font Awesome", "SIL OFL 1.1"),
    "error":      (0xF057, "Font Awesome", "SIL OFL 1.1"),
    "warn":       (0xF071, "Font Awesome", "SIL OFL 1.1"),
    "info":       (0xF05A, "Font Awesome", "SIL OFL 1.1"),
    "check":      (0xF00C, "Font Awesome", "SIL OFL 1.1"),
    "close":      (0xF00D, "Font Awesome", "SIL OFL 1.1"),
    "bug":        (0xF188, "Font Awesome", "SIL OFL 1.1"),
    "newspaper":  (0xF1EA, "Font Awesome", "SIL OFL 1.1"),
    "wrench":     (0xF0AD, "Font Awesome", "SIL OFL 1.1"),
    "bulb":       (0xF0EB, "Font Awesome", "SIL OFL 1.1"),
    "terminal":   (0xF120, "Font Awesome", "SIL OFL 1.1"),
    "shield":     (0xF132, "Font Awesome", "SIL OFL 1.1"),
    "bolt":       (0xF0E7, "Font Awesome", "SIL OFL 1.1"),
    "copy":       (0xF0C5, "Font Awesome", "SIL OFL 1.1"),
    "book":       (0xF02D, "Font Awesome", "SIL OFL 1.1"),
    # MDI is gone: both glyphs are Font Awesome now, so the whole subset has
    # one visual family and one stroke weight.
    "robot":      (0xE8A7, "Octicons", "MIT"),
    "rocket":     (0xF135, "Font Awesome", "SIL OFL 1.1"),
    "rss":        (0xF09E, "Font Awesome", "SIL OFL 1.1"),
}


def rename(font, family, note):
    name = font["name"]
    for rec in list(name.names):
        if rec.nameID in (1, 4, 16, 21):
            rec.string = family if rec.nameID in (1, 16, 21) else f"{family} {font['OS/2'].usWeightClass}"
        elif rec.nameID == 6:
            rec.string = family.replace(" ", "") + f"-{font['OS/2'].usWeightClass}"
        elif rec.nameID == 3:
            rec.string = f"{family} {font['OS/2'].usWeightClass}; {note}"
    return font


def subset(font, unicodes, features="kern,mark,mkmk,tnum,calt"):
    opts = Options()
    opts.flavor = "woff2"
    opts.layout_features = features.split(",")
    opts.hinting = False
    opts.desubroutinize = True
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    s = Subsetter(opts)
    s.populate(unicodes=unicodes)
    s.subset(font)
    return font


def parse(ranges):
    out = []
    for r in ranges.split(","):
        a, _, b = r.removeprefix("U+").partition("-")
        out.extend(range(int(a, 16), int(b or a, 16) + 1))
    return out


def build_neon():
    src = WORK / "mona" / "Variable Web Fonts" / "Monaspace Neon" / "Monaspace Neon Var.woff2"
    for wght in (400, 600):
        f = TTFont(src)
        axes = {a.axisTag: a for a in f["fvar"].axes}
        loc = {"wght": wght}
        if "wdth" in axes: loc["wdth"] = 100
        if "slnt" in axes: loc["slnt"] = 0
        inst = instancer.instantiateVariableFont(f, loc)
        inst["OS/2"].usWeightClass = wght
        rename(inst, "Jebat Neon", "derived from Monaspace Neon by GitHub, SIL OFL 1.1")
        subset(inst, parse(TEXT))
        out = OUT / f"jebat-neon-{wght}.woff2"
        inst.flavor = "woff2"
        inst.save(out)
        print(out.name, out.stat().st_size, "bytes")


def build_icons():
    src = WORK / "sym" / "SymbolsNerdFontMono-Regular.ttf"
    f = TTFont(src)
    cmap = f.getBestCmap()
    missing = [n for n, (cp, _, _) in ICONS.items() if cp not in cmap]
    if missing:
        raise SystemExit(f"glyphs missing from the symbols font: {missing}")
    rename(f, "Jebat Icons", "subset of Symbols Nerd Font Mono, see LICENSES.md")
    subset(f, [cp for cp, _, _ in ICONS.values()], features="")
    f.flavor = "woff2"
    out = OUT / "jebat-icons.woff2"
    f.save(out)
    print(out.name, out.stat().st_size, "bytes,", len(ICONS), "icons")


if __name__ == "__main__":
    build_neon()
    build_icons()
