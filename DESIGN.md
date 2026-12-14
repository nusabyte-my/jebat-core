# DESIGN.md — JEBAT Creative System

## Direction

JEBAT interfaces are **instruments for real work**, not decorative SaaS templates. The artifact—code, media, transcript, document, query result, booking, conversation, recording, or 3D asset—dominates the surface. Structure follows the task.

This is the governing design system for JEBAT product work. `jebat-creative` supplies domain-specific grammar and quality gates; this file supplies shared visual and interaction decisions.

## Principles

1. **Artifact before chrome.** Show the thing being created or controlled.
2. **One primary action.** Secondary actions remain available without competing for attention.
3. **Specific, not themed.** Layout, density, copy, and motion come from the product domain.
4. **One signature interaction.** Spend visual boldness once per surface.
5. **Honest states.** Never invent metrics, output, screenshots, activity, or customer proof.
6. **Accessible by construction.** Keyboard, contrast, responsive layout, reduced motion, and recovery are part of the design.

## Shape and composition

- Technical, precise, restrained surfaces; avoid generic pill-shaped everything.
- Radius: controls `6px`, inputs `6px`, cards/panels `10px`, modals `14px`, circular avatars/status only.
- Group by alignment, spacing, and hairline borders before shadows or cards.
- No automatic three-card rows, hero/feature/CTA template, decorative numbered sections, or fake application chrome.
- Expert workflows may be dense; every region must answer a user question or enable an action.

## Semantic color tokens

`desktop/brand/tokens.css` is the source of truth (the old `jebat-desktop/` path no longer exists): the names and values below are the ones the app actually compiles against. A design that invents `--text-primary` or `--surface-1` renders nothing - use these names verbatim.

| Token | Value | Use |
|---|---|---|
| `--canvas` | `#101112` | Primary work surface |
| `--surface` | `#17181A` | Panels and navigation |
| `--surface-2` | `#1D1E21` | Raised, hover and selected surfaces |
| `--border` | `#26282B` | Structural separation |
| `--text` | `#E8E6E1` | Main content |
| `--text-muted` | `#9A9893` | Supporting content and metadata (passes AA on canvas: 6.6:1) |
| `--accent` | `#C97A40` | Primary action, current selection, live state |
| `--accent-bright` | `#E0904F` | Hover on accent |
| `--ok` | `#7FB069` | Confirmed success |
| `--warn` | `#D9B64A` | Warning, pending decision |
| `--danger` | `#C24E4E` | Destructive action |
| `--err` | `#E2726E` | Inline error text, failed command output |

Status tones (`--ok`, `--warn`, `--err`) are defined beside the app sheet; promote them into `brand/tokens.css` when the palette settles.

The palette is bronze, not lime, and the desktop ships dark only: `brand/tokens.css` sets `color-scheme: dark` and has no light skin, because components assume these surfaces. A light theme is a rebuild, not a media query - content-heavy reading surfaces (documents, exported reports) may carry their own light styling outside the app shell.

Accent is a budget, not a tint: primary action, current selection, live state. Tool names, tags, counts and metadata use `--text` or `--text-muted`, or the accent stops meaning "act here".

## Typography

Decided 2026-12-14. The previous stack (Space Grotesk display, Inter body) is retired: both are the first faces every model reaches for, so they read as unchosen. Hallmark's font reference lists Inter as banned-as-default and Space Grotesk as saturated. Poppins and Lato, still loaded by `index.html`, are on the same banned list and go with the v3 rebuild.

JEBAT's material is the terminal: agent CLIs, logs, ledgers, a Neovim-shaped landing page. So the type comes from the terminal world: a monospace for everything that is editor chrome or code, and a quieter companion for prose.

| Role | Face | Weights | Why |
|---|---|---|---|
| Chrome, code, data, headings | **Jebat Neon** (Monaspace Neon by GitHub, renamed as its OFL requires for a subset) | 400, 600 | Chosen 2026-12-14 after a font review (`docs/landing-v3/UI-UX-NEXT.md`). Texture healing evens out letter spacing, it holds up at headline size, and it is off the default and saturated lists. |
| Body and interface prose | **Iosevka Aile** (quasi-proportional) | 400, 600 | Reads well in long paragraphs; a monospace body would tire readers on the docs and legal pages. |
| Icons | **Jebat Icons** (30 glyphs from Symbols Nerd Font Mono) | 400 | Editor icons for the file tree, bufferline and statusline. Loaded through `unicode-range` on the private-use area only. |
| Wordmark | the JEBAT logo artwork | n/a | The logo carries the brand. The NusaByte logo appears in the footer, reversed to one colour on dark, as nusabyte.my shows it. |

- Licences: SIL OFL 1.1 for Monaspace and Iosevka; MIT, OFL and Apache 2.0 for the icon glyph sets. All listed in `assets/fonts/LICENSES.md`. Self-host the woff2 files under `assets/fonts/`; the site CSP allows `font-src 'self'` only. Rebuild with `scripts/site/build_fonts.py`.
- Subset to Latin plus box-drawing and arrows before shipping. The font budget is 120 KB total; today it is 78 KB.
- `@font-face` carries `font-display: swap` and a metric-matched fallback (`size-adjust`, `ascent-override`, `descent-override`) so the swap does not shift the fold. `font-synthesis: none`.
- Fallback if Aile fails a reading test at 16px on a phone: **IBM Plex Sans** for body. Record the switch here.
- Migration: `desktop/brand/tokens.css` still declares `--font-display: "Space Grotesk"` and `--font-body: "Inter"`, and the shipped site uses IBM Plex Mono. Until those files are updated, this section governs and those values are out of date. Token names (`--font-display`, `--font-body`, `--font-mono`) stay the same; only the values change.
- Two text families at most on any surface (Jebat Neon and Iosevka Aile), plus the icon font. Heads use one weight and one colour.
- Use tabular numerals for timing, dimensions, token counts, metrics, and waveforms.
- Body text ≥14px in dense expert tools and ≥16px for sustained reading.
- Headings wrap naturally. No italic display type, and never one italic or coloured word inside a roman heading.
- No eyebrows above headings. Labels, captions, table heads, tags and nav links are the body face a step smaller, sentence or lower case, untracked. The one exception is literal program output shown as the program prints it (a Vim mode name such as `NORMAL`, an HTTP verb, a log level).

## Spacing and layout

Base scale: `4, 8, 12, 16, 24, 32, 48, 64px`.

- Page gutters: 16px mobile, 24px tablet, 32px desktop.
- Main workspace uses fluid content with bounded readable columns where appropriate.
- Mobile: primary artifact and action precede secondary panels; sidebars become drawers or reorder.
- Test at 320, 375, 414, 768px and desktop. No horizontal page scroll.

## Iconography and imagery

- Lucide outline icons, consistent 2px stroke; standard meanings only.
- Icons supplement recognized controls; do not decorate every label.
- Real product captures and real artifacts only. AI-generated imagery must not impersonate product UI.
- Logos follow `logo-design`: original geometry, small-size tests, one-color/reversed tests, and no copied trademark artwork.

## Motion

- Motion communicates capture, playback, progress, causality, or spatial continuity.
- Standard UI: 140–200ms; complex panel transitions ≤320ms.
- No ambient motion that competes with the artifact.
- `prefers-reduced-motion`: remove spatial travel and nonessential transitions; preserve state feedback.

## Interaction states

Every applicable control defines: default, hover, focus-visible, active, disabled, loading, error, success.

- Focus: 2px high-contrast ring with offset; never removed.
- Loading: preserve control dimensions and expose `aria-busy`.
- Errors: explain cause and recovery; never apology-only messages.
- Empty states: direct the next useful action.
- Touch targets should be at least 44×44px on touch-primary surfaces.

## Domain structures

Use `skills/jebat-creative/references/product-grammar.md`:

- Media: studio canvas + model settings + history/compare.
- Voice: script + cast + waveform/timeline + playback.
- Analytics: question + evidence + prioritized action.
- Workspace: document canvas + semantic navigation.
- Dictation: voice presence + transcript + privacy state.
- Projects: work hierarchy + schedule/dependencies.
- Scheduling: availability + timezone + conflicts + confirmation.
- Support: conversation queue + dialogue + customer context.
- Recording: capture + recording state + preview/trim/share.
- Gaming: gameplay state + spatial readability + input feedback; see `epic.md`.

## 3D assets

Use `skills/image-to-3d`: one source object per generation, neutral reference, normalized scale/origin/grounding, mesh/material checks, and GLB plus preview export. No unreviewed automatic scene placement.

## Anti-slop system

Updated 2026-12-14 from the current anti-slop skills: [Hallmark v2](https://github.com/Nutlope/hallmark) (Together AI, MIT), [deslop-ui](https://github.com/kmaida/deslop-skills), and the vendored `skills/unslop`, `skills/unslop-anything` and `skills/site-slop-audit`. Content was rephrased for this file.

AI slop is distributional convergence: models trained on millions of "modern SaaS" pages fall back to the average. The test for every element is **does it carry real information or serve this context?** If yes, keep it, even if it appears on a tell list. If it is there because it "looks technical" or "looks like a dashboard", cut it. A banned list applied blindly is its own failure: slop comes in loud form (gradient maximalism) and quiet form (unmade decisions, untouched component-kit defaults).

### Tiers

Rules come in three tiers. A surface ships only when the Floor is clean.

**Floor (never ships, never waived)**

1. Every colour and font goes through a token declared at `:root`. No literal colour or `font-family` below the token block.
2. No `transition: all`, and never animate layout properties (`width`, `height`, `top`, `left`, margins, padding). Movement uses `transform` and `opacity` only. Short colour, background and border-colour transitions on state changes (140–200ms) are allowed, because they do not move anything.
3. `overflow-x: clip` on `html` and `body`; never `hidden`, never `100vw` widths.
4. Every interactive element has an instant `:focus-visible` state.
5. Every animation has a `prefers-reduced-motion: reduce` fallback, and content is readable with scripting off.
6. No invented metric, testimonial, logo wall, case-study count, screenshot or activity feed (Principle 5).
7. No purple-to-blue gradient, card inside a card, emoji used as an icon, or hand-drawn browser/OS window frame.
8. The hero's headline, one sentence and primary action are visible at 1280×800 without scrolling.
9. The container is capped and centred: at 1920px the gutters grow, the measure and grids do not.
10. Contrast meets WCAG AA; nothing breaks at 320px.

**Reflex (defaults a model falls into; may be overruled only with a written reason in the stamp)**

- Eyebrow labels, tracked-capital labels, small caps.
- One coloured or gradient word in a headline; gradient text anywhere.
- Middle-dot-joined meta strings (`Self-hosted · MIT · air-gappable`), arrows glued to link text, decorative pulsing status dots.
- Announcement pill badges ("New ✨"), sparkle icons for AI, glowing orbs, blurred background blobs, glassmorphism, neon glow.
- The hero → three feature cards → numbered steps → logo belt → email band → CTA rhythm. Build from what the visitor came to do instead (Hallmark calls this the page's job and anatomy).
- Bento grids of icon cards; icon-in-a-circle feature cards; uniform rounded cards with `shadow-sm`.
- Untouched component-kit defaults: zinc/slate neutrals, `rounded-lg border shadow-sm` on every surface, muted subtitle under every title, a badge on every row.
- Reflexive scroll-reveal on every section, typing-effect headlines, auto-scrolling marquees, particle or WebGL backgrounds with no content role.
- An email sign-up band at the end of every page; a form that says thanks without sending anything.
- Accent bars on the left of cards; nested containers; sections that are empty frames.

**Finish (craft detail; answered on the record, never blocking)**

- Optical alignment of icons and numerals, hanging punctuation in pull quotes, balanced heading wraps (`text-wrap: balance`).
- One radius per nesting level, one primary button style, one container width, one column gap below the hero.
- Every control defines all eight states (see Interaction states).

### Copy tells

Copy is part of the design and has its own tells:

- No "supercharge", "unleash", "unlock", "seamless", "AI-powered", "next-generation", "revolutionize", "effortless".
- No exclamation marks in interface text.
- No em dashes as clause punctuation in interface copy; use periods and commas.
- Hero: headline of seven words or fewer, one sentence of twelve words or fewer, one or two actions. About 80 words on any one screen.
- Problem-first feature copy over function lists and slogans.
- Error text names the cause and the recovery.

### Structure and variety

- **Material inventory first.** Before layout, list what is real (claims, numbers, captures, dates), what pictures exist, and what proof is absent. Absent proof stays absent; it is never filled with placeholders that look like proof.
- **One signature** per surface (Principle 4): the product doing its one job, shown on the first screen. Everything around it stays quiet. A number drawn as decorative marks is not a signature.
- **Mirror test.** Would a neighbouring product in the same category get this exact page? If yes, change a structural decision and say which.
- **Redesigns keep the wiring.** Record every link, form field, handler and heading before a redesign and check each survived after it. A redesign that silently drops a route is a regression.

### The stamp

The first comment in each surface's main CSS file records the decisions taken, so the next agent does not re-litigate them:

```css
/* jebat-design
   surface:   <name>
   signature: <one line>
   type:      Iosevka / Iosevka Aile
   critique:  <the one weakness the author knows about>
   waive:     <reflex rule>: <reason>   (one line per waiver) */
```

### Tooling

| Check | Command | When |
|---|---|---|
| Static detector (33 rules: gradients, nested cards, emoji icons, dead controls, invented stats) | `node skills/unslop-anything/scripts/detect.cjs <dirs> --json` | every UI change |
| Rendered lint at eight widths | `node <hallmark-skill-dir>/scripts/sloplint.mjs <file> --render` (needs Node 18, `puppeteer-core`, Chrome) | before handoff, if Hallmark is installed (`npx skills add nutlope/hallmark`) |
| Whole-site audit, scored, one recommended fix | `skills/site-slop-audit` | before a public launch |
| Fresh-context review | a reviewer agent that did not build the surface, given this file and the screenshots | last step before ship |

Hallmark reads a root `DESIGN.md` as a locked system that overrides its themes. Its Floor and gates still apply, so running it here enforces this file and does not replace it.

## Delivery gate

No UI is complete until the actual surface is exercised for primary workflow, loading, error/retry, success, keyboard/focus, reduced motion, and required breakpoints (320, 375, 414, 768, 1280, 1920px). Unexercised checks remain `unknown`.

Also required before ship: the Floor is clean, every Reflex hit is fixed or waived in the stamp, the static detector reports no unwaived findings, and a fresh-context reviewer has seen the rendered surface. A claimed pass that was not run is itself slop.
