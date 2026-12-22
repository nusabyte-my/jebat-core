# Changelog

Releases of JEBAT core (`jebat` Python package, `jebat` CLI, MCP server) and the `@nusabyte/jebat` npm launcher. Newest first. The site renders this file at https://jebat.online/changelog.html.

## 9.1.0 (2026-12-22)

Repository and release hygiene, plus WebUI and learning updates.

### Repository
- Private ideation, research, planning, strategy, memory and decision notes moved out of the public repo; the paths are ignored in `.gitignore`.
- MIT licence unified across packages (`jebat-security` and both SDKs were Apache-2.0); the `jebatcore/LICENSE` copyright now reads 2024-2026 Shaidan Shaari and NusaByte IT Solutions.
- Public IP addresses removed from tracked files and from git history. Deploy scripts and configs now take hosts from the environment (`VPS_HOST`, `PUBLIC_VPS_HOST`, `JEBAT_VPS_HOST`, `JEBAT_API_HOST`, `OLLAMA_SERVER`, `JEBAT_OLLAMA_URL`); the inference router expands `${VAR}` and `${VAR:-default}` in its YAML.
- GitHub Actions workflows removed (no hosted Actions on this account) and CodeQL default setup disabled; run the suite locally.
- README refreshed for 9.1.0.

### Core
- WebUI: a Memory Core page, on views shared with `/nv/`.
- Learning: cross-platform project learning scope fix.

## 9.0.1 (2026-12-14)

Unreleased until tagged `v9.0.1`.

### Design system
- `DESIGN.md`: typography moves off Inter and Space Grotesk to Jebat Neon (Monaspace Neon, OFL) for chrome and code, Iosevka Aile for prose, and a 30-glyph Nerd Font icon set. Font credits in `assets/fonts/LICENSES.md`.
- `DESIGN.md`: a tiered anti-slop system (Floor, Reflex, Finish), copy rules, a CSS decision stamp and the tooling to check them (`skills/unslop-anything/scripts/detect.cjs`, Hallmark's `sloplint`, a fresh-context review).

### Website (jebat.online)
- Every page rebuilt as a Neovim session: tabline, foldable file tree, line numbers, statusline, a working `:` command line, Telescope (`/`), which-key (`?`) and leader (`\`) menus.
- The homepage gate demo classifies a typed shell command with the same rules as `jebat/tools/__init__.py`, and hash-chains each decision in the record format of `jebat/harness/ledger.py`. A test checks the browser copy against the Python source.
- Intel panel (`\x`, `:intel`): exploited CVEs from the CISA KEV list and five news lanes, all themed, each with its own RSS feed.
- New pages: proof (tool-call pipeline, MCP orchestration in both directions, the workbench merge flow, memory retrieval, routing, deployment; every claim checked against the source), legal (privacy notice, terms, acceptable use, security policy), changelog.
- Install instructions no longer pipe `curl` into `bash`: download, read, then run.
- Corrected on the site: Python 3.11 is the minimum (it said 3.10), the MCP tool count is 169 (it said 165), and "17 LLM providers" is removed.
- `llms.txt`, a real sitemap, canonical URLs, a share image, structured data, and `/.well-known/security.txt`.

### WebUI
- New Neovim-themed WebUI for the harness at `/nv/` (`jebat harness serve`, default `http://127.0.0.1:8765/nv/`), in the jebat.online theme. Chat sessions as tabline buffers, a side tree, and views for chat, missions (a live timeline of plan, roles, gates and verdict), MCP tools with an approval prompt, the ledger with chain verification and run traces, providers, and the raw event stream. It sends the bearer token on the event stream too, keeps the token in session storage only, and is served with a strict Content-Security-Policy. The old harness page stays at `/`.

### Core
- Harness server: a POST body left unread on a keep-alive connection was parsed as the next request (`{}GET` -> 501). Every POST body is now read before routing. New read-only `/api/ledger` route.
- Workbench: the merge queue's state file and the cross-process merge lock were named with Python's per-process salted `hash()`, so `merge enqueue` and a later `merge process` in another process used different files, and the lock did not lock. Both now use a stable SHA-256 key.
- Workbench: parallel git worktrees per task, a merge queue that rebases each entry onto the current tip and stops on a failing check, shared sessions and bots, driven from the desktop, the CLI and MCP (`jebat/workbench/`).
- MCP: the streamable HTTP transport no longer crashes every request with a `NameError` in its auth check.
- MCP client: hardened, and project-scoped wiki search with OR-matching for multi-word queries.
- Sentinel: a duplicate stub had replaced the real security analyzer, so detection did nothing. The stub is removed and the analyzer runs again.
- Browser tool: a click that loses a race retries once, and a failed click reports its error instead of a `KeyError`.

### Desktop
- Adaptive command menu for slash commands, skills and @mentions; settings search; canvas filters.
- Searchable, filterable, foldable crew rail.

### Packaging and repository
- npm launcher: `mcpName` for the official MCP registry and a validated `server.json`.
- `LICENSE` (MIT) at the repository root, `SECURITY.md`, private vulnerability reporting, secret scanning and Dependabot security updates on GitHub.

## 9.0.0 (2026-12-09)

Tagged `v9.0.0`. The npm launcher installs the release tag that matches its own version.
