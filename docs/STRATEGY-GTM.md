# jebat.online — Go-to-market (GTM) playbook

Date: 2027-01-02 · Owner: NusaByte IT Solutions · Companion to `STRATEGY-SEO.md`.

Goal: a developer who searches for "self-hosted agent with an approval gate" finds JEBAT, lands on jebat.online, understands the one differentiator in 30 seconds, and installs in one command.

Positioning (one line, use everywhere verbatim):
> JEBAT is a self-hosted agent runtime that classifies every tool call before it runs, holds risky ones for a human, and records runs in a hash-chained ledger.

## 1. Audience and the one job each has

| Segment | The query they type | The page they should land on | The one action |
|---|---|---|---|
| Self-hoster / homelab | `self-hosted ai agent ollama` | `/` → `#install` | `jebat quickstart` |
| Security / DevSecOps | `ai agent approval gate` / `mcp tool approval` | `/learn/mcp-approval-gate.html`, `/#gate` | try the gate console, then install |
| Teams running Claude Code / Codex | `claude code alternative self-hosted` | `/vs/claude-code.html` | `npm i -g @nusabyte/jebat` |
| Game dev | `ai game dev tooling` | `/#tour-studio` | `jebat studio build "…"` |
| Pentest / red team | `pentest approval queue ai` | `/use/pentest-approval-queue.html` | `jebat cyber` |
| Consultant / agency | `self-hosted ai agent for business` | `/about.html`, `nusabyte.my/contact` | contact |

## 2. Channels (ranked by cost per qualified install)

1. **GitHub** (the repo is the funnel): README top must carry the one-line positioning + `npx @nusabyte/jebat quickstart` + a 20-second GIF; topics `mcp`, `ai-agents`, `self-hosted`, `cli`, `llm`, `agent-security`, `claude-code`; a Releases entry per tag (v9.4.0 is tagged).
2. **npm**: `@nusabyte/jebat` 9.4.0 is live; the README is the npm page. Keep the description = the one-liner.
3. **Awesome lists** (PRs, highest long-tail): awesome-mcp-servers, awesome-ai-agents, awesome-selfhosted, awesome-devsecops, awesome-cli-apps. One PR each, the one-liner + the differentiator.
4. **Show HN** (once, with a demo): title "Show HN: JEBAT – a self-hosted agent runtime that holds risky tool calls". Show the gate console (it runs in the browser — no install needed to try it), then the install.
5. **Reddit**: r/selfhosted (install + the gate), r/LocalLLaMA (Ollama/llama.cpp path), r/netsec (only the approval-queue story, no promo tone), r/ClaudeAI (vs Claude Code).
6. **Comparison write-ups** on dev.to / Medium: "Self-hosted agent with an approval gate — compared to Claude Code, Codex CLI and Aider" — links to the three `/vs/*` pages.
7. **Product Hunt / AlternativeTo / SaaSHub**: launch once the demo GIF exists.
8. **Do NOT**: paid Google Ads (no signup funnel to measure conversions), trackers/analytics beyond Cloudflare Web Analytics (policy: zero telemetry on the site).

## 3. Activation funnel (measure each step with GSC + GitHub/npm numbers — no trackers)

| Step | Where | Metric | How to read |
|---|---|---|---|
| Impression | Google/Bing | GSC impressions on brand + category queries | Search Console (after DNS TXT verification) |
| CTR | SERP | GSC CTR per page | title/description changes in `build.py` |
| Landing | `/` | bounce proxy: GSC click → no scroll not measurable; use Cloudflare Web Analytics page views | Cloudflare dashboard |
| Try | `/#gate` | gate console run = client-side only (by design no beacon) | qualitative: ask in HN/Reddit |
| Install | `install.sh` / npm | npm downloads API (`@nusabyte/jebat`), GitHub clone/traffic | `api.npmjs.org`, repo Insights → Traffic |
| Return | `/docs`, `/news/` | GSC indexed pages, repeat page views | GSC coverage |

## 4. Launch sequence for v9.4 (ready now)

1. Land PRs #83–#85 (SEO layer, long-tail pages, npm 9.4.0 + tag `v9.4.0`) — done.
2. Verify Search Console + Bing (DNS TXT) — operator action.
3. Submit both sitemaps (`/sitemap.xml`, `/news/sitemap.xml`) in GSC + Bing.
4. Post the comparison article on dev.to; submit awesome-list PRs (batch of 5).
5. Show HN after the GIF is in the README.
6. Reddit posts spread over a week (one per sub, link the specific page, not `/`).
7. Measure at day 7 and day 30 (section 6 of `STRATEGY-SEO.md`).

## 5. Message rules

- Lead with the gate and the ledger; they are the differentiator nobody else ships.
- Never claim another tool "is unsafe" — state JEBAT's mechanism and link the source file.
- Every claim on the landing links to the source (`jebat/tools/__init__.py`, `agent_loop.py`, `ledger.py`).
- Version in the messaging: 9.4.0, MIT, NusaByte IT Solutions, Malaysia.

## 6. Fixes and new implementation — status (2027-01-02)

Done in this pass: deploy-webhook stages the script from `origin/main` (not the pre-reset file); CI (`.github/workflows/ci.yml`) + tag-triggered npm publish (`publish-npm.yml`); `scripts/publish-npm-launcher.sh` (polls the registry after npm's 202 staged publish); `tests/test_site_seo.py` (sitemap, robots, llms.txt version, JSON-LD parse, retired pages); `changelog.xml` RSS; IndexNow ping on deploy (`scripts/indexnow-ping.sh` + `.well-known/indexnow-key.txt` -> `<key>.txt`); `llms.txt` auto-generated "Latest news" block. Open: demo GIF, `/news/` author/speakable.

## 6b. Fixes and new implementation suggested (original list)

| # | Fix | Why | Effort |
|---|---|---|---|
| 1 | `deploy-webhook.py` stages `auto-deploy.sh` before `git reset` → the first deploy after a script change runs the old script | new mirrored dirs (vs/learn/use) missed the first deploy | S |
| 2 | `.github/workflows/` has no CI/npm publish workflow — publishing is manual | a tag should trigger tests + `npm publish` (with `NPM_TOKEN` secret) | S |
| 3 | `scripts/publish-npm.sh` publishes the unrelated `jebatcore/` npm package, not `@nusabyte/jebat` | wrong target — add `scripts/publish-npm-launcher.sh` (cd jebat-npm && npm publish) | S |
| 4 | npm registry `latest` stayed 9.0.0 for a while after publish (propagation) | verify after publish; improve: run `npm view @nusabyte/jebat version` in the publish script | S |
| 5 | `/news/` has no `FAQPage`/`HowTo`; news entries have `NewsArticle` only | fine; could add `speakable` / author | M |
| 6 | `llms.txt` is a static file with `{VERSION}` stamped only if placeholder remains | new releases must remember to bump; wire a test asserting `{VERSION}` never remains | S |
| 7 | no `sitemap` ping (Google/Bing) on deploy | search engines crawl slower; add optional ping in deploy (keyless `https://www.google.com/ping?sitemap=…` is deprecated; use GSC sitemap submission) | S |
| 8 | npm web page 403 for some UAs (WAF) | not a package problem (registry API ok) — check from another network before worrying | — |
| 9 | new: `/changelog` RSS feed (`/feed.xml` for releases) | gives RSS readers + IndexNow a signal; AEO likes dated changelogs | M |
| 10 | new: IndexNow ping (Bing/Yandex) on deploy for changed URLs | instant indexing for the news + long-tail pages; keyless-ish (a key file) | M |
| 11 | new: `/news/` lane pages could be added to `llms.txt` "recent" block generated at build | answer engines prefer dated context | M |
| 12 | new: `jebat studio/cyber` demo GIF on landing (captured once, 400 KB) | activation + social proof, replaces the missing "try it" | M |

## 7. Monitoring (weekly, 10 minutes, no accounts beyond GSC)

| What | URL / command | Pass |
|---|---|---|
| Sitemap reachable + count | `curl -s https://jebat.online/sitemap.xml \| grep -c '<url>'` | 25 |
| robots + AI crawlers | `curl -s https://jebat.online/robots.txt \| grep -c "GPTBot\|ClaudeBot\|PerplexityBot"` | ≥3 |
| llms.txt version | `curl -s https://jebat.online/llms.txt \| grep -o 'Version [0-9.]*'` | current version |
| Landing 200 + assets | `curl -sI https://jebat.online/ \| head -1` | 200 |
| News freshness | `curl -s https://jebat.online/assets/news.json \| jq -r .updated` | < 7h old |
| News pages regenerated | `curl -s https://jebat.online/news/ \| grep -o 'Updated [0-9-]*'` | today |
| npm latest | `npm view @nusabyte/jebat version` | 9.4.0 |
| npm downloads (month) | `curl -s https://api.npmjs.org/downloads/point/last-month/@nusabyte/jebat` | ≥ 454 (Dec baseline) |
| Redirects intact | `for u in PITCH_DECK.html v3.html landing/ agent/; do curl -s -o /dev/null -w "%{http_code} " https://jebat.online/$u; done` | 301 ×4 |
| JSON-LD parses | `curl -s https://jebat.online/ \| python3 -c "import re,json,sys;[json.loads(m) for m in re.findall(r'<script type=\"application/ld\\+json\">(.*?)</script>',sys.stdin.read(),re.S)];print('ok')"` | ok |
| GSC: indexed pages, impressions, CTR (month) | Search Console | rising |
| GSC: coverage errors | Search Console → Pages | 0 errors |
| Bing WMT: indexed, backlinks | Bing Webmaster | — |
| GitHub traffic | repo → Insights → Traffic (no code change) | — |
| AEO check (manual, monthly): ask 6 prompts × 4 engines | ChatGPT, Claude, Perplexity, Google AI Overviews | cited or improving |

Prompts for the AEO check: `what is JEBAT`, `self-hosted AI agent with approval gate`, `MCP tool approval runtime`, `claude code alternative self-hosted`, `hash chained audit log ai agent`, `self-hosted agent for game dev`.

## 8. Open (operator only — cannot be done from the repo)

- Google Search Console verification via DNS TXT (zone `jebat.online`), then submit `/sitemap.xml` and `/news/sitemap.xml`.
- Bing Webmaster Tools verification + submit both sitemaps.
- Awesome-list PRs, Show HN, Reddit posts, dev.to article, Product Hunt (need accounts + the demo GIF).
- Check the npm web page 403 from a normal network.
