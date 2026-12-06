# JEBAT site revamp -- brief

Date: 2026-12-06. For: Jack. Scope: WebUI, wiki (docs), news, then the CLI rehaul.

## What exists now (audit)

| Surface | What it is | What is weak |
|---|---|---|
| WebUI (`webui/`, Next.js 15 + Tailwind + shadcn) | dashboard at `/dashboard/{chat,missions,memories,agents,analytics,channels,settings}`, `/login`; root redirects to chat | stock shadcn look (default radius/tokens, lucide icons, sidebar with "J" square logo); no product identity; every page is a generic card/table dashboard |
| Wiki (`docs.html`) | one 1,332-line static page, 16 `<section id>`s with anchor nav: quickstart, install, config, deploy (local/docker/vps/airgap), guides (llm/memory/agents/mcp/security), API reference, architecture, CLI commands, troubleshooting | no search, no sidebar tree, no cross-links, no per-topic URLs; everything in one scroll |
| News (`#news` + `#intel` in `index.html`) | a "Shipped this month" strip plus a tabbed intel board (News / AI / Tools / Ideas / Hands-on / CVE) fetched from `assets/news.json` (7 lanes, ~10 items each, refreshed by a bot commit) | no per-item pages, no archive, no filters beyond tabs, no dates grouping; lives buried in the landing page |
| Landing (`index.html`, 1,712 lines) | long marketing page, 16+ sections | one long page carrying everything (agents, MCP, learning, deploy, news) |

Design rules being applied: `jebat-creative` (product-specific macrostructure, one signature
interaction, no default recipe) and `unslop` (4px spacing grid, quiet chrome, one bright element
per screen, richness in content not chrome).

## Research -- transferable patterns (with sources)

**Dashboard / app shell** (from Mobbin's own IA and the SOTD/SaaS reads):
- Command-first shell: one command palette (keyboard) is the app's spine; navigation is secondary.
- Object-first nav: group by product object (Chat, Missions, Memories, Agents), not by feature tree; keep the count small.
- Browse-and-preview: a list that opens a detail pane without losing place (Mobbin's screens/flows model).
- Persisted choices: filters, language, view mode survive navigation (Stripe's language switcher lesson).
- One bright moment per screen: a live agent view or a real chart, with everything else quiet.

**Marketing / landing** (Kraftbase's Nov 2026 capture of 6 homepages; Awwwards SOTD nominees):
- Order over style: headline says what the product does, then **real product UI or named proof with a number** straight after the hero -- 6 of 6 sites do this.
- Headlines under 6-9 words; one primary CTA, "talk to sales" second.
- Product is the hero (Linear): a real screenshot, not an illustration; the app must look tidy first.
- Trust distributed down the page (Mercury): logos, a quote, numbers in different sections, not one "trusted by".
- Style is free only if the copy underneath still explains the product (Clay).
- Avoid: agent-vocabulary sameness (3 of 6 headlines say "agents"); 2-word headlines for unknown brands.

**Docs / wiki** (Stripe, Linear, Vercel teardowns via docsio.co):
- Hub page as card grid with verb-led one-line promises; no marketing copy in the grid (Linear).
- Sidebar grouped by concept in the order a user meets them, not alphabetical or by feature tree (Linear).
- Object-first navigation in the API reference, not method-first (Stripe).
- Code samples matched to each endpoint and persisted language choice; only ship a switcher if the samples are real.
- Right-rail TOC on any page over ~1,500 words (Linear's gap).
- Error reference as a first-class section, not an appendix (Stripe).
- Search first-class and tolerant; shortcut chips rendered as the app renders them.
- Split product docs from developer docs when the audiences differ (Linear developers site).
- Minimize steps between reading and running (Stripe's key-in-samples; for us: a copy button with the real CLI command).

**News / changelog** (Vercel and Linear changelog patterns):
- Reverse-chronological, one entry = one item, each with date, lane tag, one-paragraph summary, permalink.
- Lanes as filters that persist in the URL (`?lane=cve`), so a view is shareable.
- A compact "latest" strip on the landing page, with "see all" to the news page.
- RSS/Atom feed and a JSON feed (the bot already writes JSON), so the archive is machine-readable.
- Entry pages are the unit search and sharing need; a tabbed strip is not.

## The direction

- **Product.** Sovereign, self-hosted AI platform and agent workstation: CLI, MCP server, WebUI, docs.
- **Character.** precise, sovereign, quietly warm -- like a well-run workshop, not a spaceship.
- **World.** A Malay forge-and-workshop world (Hang Jebat, the keris, the gelanggang). Materials:
  dark teak/charcoal neutrals warmed a little, brass/amber accent, paper for the wiki. Not neon,
  not purple gradients.
- **Moments.** (1) The landing hero's live terminal/agent view, a real pane with real commands.
  (2) The news board, dense and typographic like a wire service, with the CVE lane reading as a
  serious instrument panel.
- **Signature.** The keris-and-panji mark used as a small structural motif: a section rule, a
  list marker, a status dot -- never as decoration over content.

## Per-surface direction

### 1. WebUI (`webui/`)

Task model: a person operating their JEBAT workstation -- start/attend agents, read missions,
search memories, check analytics -- on desktop and narrow screens. Core artifact: a chat/turn.
Primary action: send a message or command. What must stay visible while working: agent list and
status, the current session, and the terminal output.

Structure (application grammar, not landing grammar):
- **One shell**: top command bar (command palette `Cmd K`, machine/agent status, account) +
  collapsible object sidebar + main area + an optional right inspector (details for the selected
  object). No separate page chrome per route.
- **Chat is the home**: conversation with tool-call cards (collapsed by default, expandable),
  streaming text, slash-command autocomplete, attach/context chips. Tool calls show the same
  status vocabulary as the CLI (`OK`, `SKIP`, `ERR`).
- **Objects pages** follow one pattern: dense list with filters (persisted), detail pane, empty and
  error states that say what to do.
- **Analytics**: one real chart with meaningful series colors, plus a compact metric row; no
  decorative sparkline spam.
- **Settings**: grouped by concern (Model/Provider, Safety, Integrations, Account), with the
  dangerous tier visibly marked.
- **Tokens**: keep the existing CSS variable system in `globals.css` but re-tint it to the
  workshop palette (charcoal-teak neutrals, brass accent), one radius scale, one spacing scale.
  Replace the "J" square with the real mark; keep lucide icons.
- **Proof**: 320/375/414/768/desktop, keyboard, focus, reduced motion, loading/error/empty states.

### 2. Wiki (`docs.html` -> docs site)

Structure:
- A **hub** page: two card groups (Start here, Reference) with verb-led promises.
- **Sidebar tree** by concept in encounter order: Install -> Configure -> Use (CLI, REPL, MCP,
  Memory, Agents, Safety) -> Deploy (local, docker, VPS, air-gap) -> Reference (API, architecture,
  CLI commands) -> Troubleshoot.
- **One page per topic** with a stable anchor/URL, right-rail TOC, prev/next, and a "copy command"
  on every code block.
- **Search** over the docs with keyword + fuzzy match, keyboard-first (`/` focuses).
- **Error/troubleshooting as a first-class section**, each entry: symptom, cause, fix.
- **Changelog** link to the news page (one news source, not two).
- Keep it static and dependency-light: same HTML/CSS generation, no heavy framework needed.

### 3. News (new `news/` pages)

Structure:
- **News index**: reverse-chronological entries with date grouping, lane filters persisted in the
  URL, a sticky filter bar, and an empty-state per lane.
- **Entry pages**: one per item, with title, date, lane, source link, body, and related entries.
- **Lanes**: News, AI, Tools, Ideas, Hands-on, CVE -- CVE styled as an instrument row (id, product,
  severity if present, date) and never mixed with editorial items.
- **Landing strip**: the latest 3 entries + "All news".
- **Feeds**: RSS/Atom + the existing JSON.
- Generated from `assets/news.json` by a small script, so the bot's refresh keeps working.

### 4. Then: CLI rehaul

After the site is approved: the same audit on `jebat_cli_new/` -- command grouping, help text,
output format, the `harness`/`pencak` entry point -- under the one-REPL rule we just built.

## Verification

- WebUI: run the dev server, exercise every route at the five widths, keyboard and focus checks.
- Wiki: link-check every anchor, search finds every section title, copy buttons work.
- News: every entry has a permalink; lane filters round-trip through the URL; feeds validate.
- No horizontal overflow; reduced-motion respected; contrast checked on the tinted neutrals.

## The revamp order (marketing council, 2026-12-06)

The council's synthesis -- Dunford (positioning first), Godin (one audience), Sutherland
(protect the feeling), Sharp (availability and reach) -- fitted to this project. Each step has
an exit condition; the next starts only when it holds.

1. **Position, on one page.** Run Dunford's chain for one buyer: alternatives (stitched CLIs +
   cloud APIs + a notebook) -> unique attributes (self-hosted sovereignty, MCP in both
   directions, one workstation across agents and machines, air-gap deploy) -> value (code and
   keys never leave your network) -> who cares most (the developer already running agents daily
   who is tired of renting their brain from someone else's cloud) -> category frame.
   *Exit:* one sentence + one proof a stranger can repeat back. The tripwire: if they can't,
   nothing below proceeds regardless of how good the design looks.

2. **Fix the distinctive assets once.** The keris-and-panji mark, brass accent, type pairing and
   the keris section rule, applied identically on landing, wiki, news, WebUI, README and CLI
   output. *Exit:* name-removed recognition -- a screenshot with the logo hidden still reads as
   JEBAT.

3. **Reach before chrome.** The install command and docs reachable from every category entry
   point: "AI agent on my own machine", "air-gapped AI", "MCP server for my IDE", "multi-agent
   workstation". Top bar carries install; each entry point gets its own docs hub card.
   *Exit:* a stranger can find and run the install from any one of the four phrases.

4. **Spend the craft in two moments.** The landing hero's live terminal (real agent, real
   commands) and the news wire board (dense typographic service, CVE lane as an instrument
   panel). Everything around them stays quiet. *Exit:* each surface has exactly one bright
   element; the unslop pass finds no competing glow.

5. **Then the WebUI.** Chat as home, one shell, object pages as list + detail, brass only for
   action. *Exit:* the five-width, keyboard, focus and reduced-motion pass in Verification.

6. **Then the wiki and news pages.** Sidebar tree in encounter order, hub as verb-led card
   grid, one page per topic with TOC, search, troubleshooting as a first-class section; news
   index with URL-persisted lanes, entry permalinks, RSS + JSON. *Exit:* the Verification
   checks for each.

7. **Then the CLI rehaul**, on approval, by the same standard.

**Tripwire (kept from the council):** Dunford's warning -- a stranger who cannot repeat what
JEBAT is and who it is for after one screen means the rebuild stays frozen, no matter the design.
**Measurement note (Sharp):** judge the docs/install/news surfaces on whether a stranger can
find and run the thing; the brand surfaces may be judged on feel (Sutherland).
