# JEBAT Desktop - Brand

Source of truth: `jebatcore/BRAND_ASSETS.md` and `jebatcore/DESIGN.md`.
This file records the decisions for the desktop app.

## Naming

| Layer | Name | Meaning |
|---|---|---|
| Platform | JEBAT | Sovereign Agent OS |
| Desktop app | JEBAT (Sovereign Agent OS) | the product |
| Workspace | Balai | hall where agents gather |
| Agent fleet | Hang fleet | 19 specialists, warrior names |
| Harness | Pencak | governed execution |
| Sandbox | TukangBesi | the forge |
| Memory | Mimpi | dream / consolidation |
| Evidence | Warkah | the written record |
| Security | Keris | the blade that acts |

One line: *JEBAT is a warrior with a ledger, a forge, and a memory.*

## Color tokens

| Role | Token | Value |
|---|---|---|
| Canvas | `--canvas` | `#101112` |
| Raised surface | `--surface` | `#17181A` |
| Border | `--border` | `#26282B` |
| Text primary | `--text` | `#E8E6E1` |
| Text muted | `--text-muted` | `#9A9893` |
| Accent (bronze) | `--accent` | `#C97A40` |
| Accent bright | `--accent-bright` | `#E0904F` |
| Paper (reading) | `--paper` | `#F4F1EA` |
| Ink on paper | `--ink` | `#1B1A17` |
| OK | `--ok` | `#4E9F6E` |
| Warn | `--warn` | `#C9A227` |
| Danger | `--danger` | `#C24E4E` |

Decision: **bronze is canonical for the app.** The neon-lime `#D1FE17` from
`DESIGN.md` stays a terminal-only accent. One bright element per screen.

## Type

| Role | Family |
|---|---|
| Display | Space Grotesk (600) |
| Body / interface | Inter (400/500/600) |
| Data / code | IBM Plex Mono (400/500) |

Three roles, three families, no fourth. Tabular numerals for metrics.

## Signature

The keris rule:

```
─────────◆─────────
```

Used as section divider, list marker and live status dot. Never decorative.

## Shape

Radius scale 6 / 10 / 14 only (controls / cards / sheets). 4px spacing grid.
Page gutters 24-32px. Hairline borders before shadows.

## Avatar

Wayang-kulit shadow puppet, bronze, animated SVG (<20KB) with CSS states:

| State | Behavior |
|---|---|
| idle | slow breath, keris diamond pulses |
| listening | puppet tilts, eye glint |
| thinking | keris turns slowly, faint bronze trail |
| acting | arm moves, tool glyph appears |
| waiting approval | puppet freezes, keris raised |
| error | hairline crack across the bronze |

Monochrome fallback for the tray icon.

## Motion

UI chrome 120-200ms ease-out. Content moments 300-400ms. Nothing loops except
the live status pulse (keris diamond fading). Respect `prefers-reduced-motion`.

## Voice

Short, specific, no hype. Hero copy ceiling: "your code, your keys, your rules".
