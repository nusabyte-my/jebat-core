# JEBAT distinctive assets

The one set of identifiers used identically on every surface (landing, wiki, news, WebUI,
README, CLI output, docs). Step 2 of the revamp order (SITE_REVAMP_BRIEF.md).

Research basis (OpenHarness notes, openharness-research.md): Byron Sharp's distinctive-assets
principle -- buyers do not perceive your differentiation, they recognize you -- so the assets
must be few, consistent, and repeated. The test is name-removed recognition.

## The mark

- Primary: the JEBAT wordmark (`Jebat-Transparent.png`) -- white/silver Arabic calligraphy over
  the bronze central stroke and diamond dots, "JEBAT" in wide capitals, "ONLINE" beneath.
- One-color: `assets/Jebat-Transparent-ink.png` for contexts that must print in a single ink
  (favicons, terminal banners, stamps).
- Clear space: at least the height of the "J" on every side. Never place it on a busy image
  without the solid background plate.
- Minimum size: 24px tall for the full wordmark; below that, a mark-only crop (the Janim cap
  with the bronze stroke), never the squashed wordmark.

## Color

| Role | Token | Value | Use |
|------|-------|-------|-----|
| Canvas (dark) | `--canvas` | `#101112` | app and landing background |
| Raised surface | `--surface` | `#17181A` | cards, panes, code blocks |
| Border | `--border` | `#26282B` | structure, dividers, the keris rule |
| Text primary | `--text` | `#E8E6E1` | headings, body |
| Text muted | `--text-muted` | `#9A9893` | captions, metadata, timestamps |
| Accent (brand) | `--accent` | `#C97A40` | the one action color: primary buttons, links, focus rings, the mark's bronze |
| Accent bright | `--accent-bright` | `#E0904F` | hover/active of the accent only |
| Paper (light) | `--paper` | `#F4F1EA` | the wiki's default light surface |
| Ink on paper | `--ink` | `#1B1A17` | text on paper |
| OK | `--ok` | `#4E9F6E` | success status only |
| Warn | `--warn` | `#C9A227` | warning status only |
| Danger | `--danger` | `#C24E4E` | error/danger status only |

Rules: the bronze accent is for *action*, never decoration; status colors appear only in status
contexts (tool results `OK`/`SKIP`/`ERR`, health dots); one neutral ramp, warm-tinted, everywhere.

## Type

| Role | Family | Use |
|------|--------|-----|
| Display | a geometric grotesque with tight tracking (Space Grotesk is *not* required -- choose one and commit) | page titles, hero, section headings |
| Body | a readable humanist sans (Inter-class) | paragraphs, UI labels |
| Utility / data | a monospace (IBM Plex Mono-class) | code, metrics, timestamps, terminal |

Three roles, three families, no fourth. Numbers in metrics use tabular figures.

## The keris rule (signature)

A thin horizontal rule with a small centered keris diamond:

```
─────────◆─────────
```

Used as: the divider between major sections, the marker before a list of key items, and the
status dot in a live indicator. One detail, used consistently. Never as a decorative overlay
on content.

## Layout rhythm

- 4px spacing grid; page edges 24-32px; cards 20-24px padding.
- Radius scale: 6 / 10 / 14 (controls / cards / sheets). No other radii.
- One bright element per screen; everything else quiet.

## Motion

- UI chrome: 120-200ms, ease-out. No bounce, no glow.
- Content moments (a tool card arriving, a chart drawing): 300-400ms, respecting reduced motion.
- Nothing loops except a live status pulse, which is the keris diamond fading in and out.

## Voice in the assets

The mark and palette say: made deliberately, in a workshop, by people who keep their tools.
Copy beside them stays short and specific -- "your code, your keys, your rules" is the
longest line the hero mark gets.

## Name-removed test

A screenshot of any surface, logo hidden, should still read as JEBAT: dark warm neutrals, bronze
accents used sparingly, the keris rule, mono data. If a stranger could mistake it for a generic
AI startup, the assets are not yet doing their job.

## To decide (open)

- The exact display typeface (shortlist: Space Grotesk, Söhne-like, General Sans, neue Montreal).
- Whether the wiki stays paper-white by default or shares the dark canvas.
- The official mark-only glyph (a crop of the calligraphy cap vs. a drawn keris monogram).
