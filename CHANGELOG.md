# Changelog

Releases of JEBAT core (`jebat` Python package, `jebat` CLI, MCP server) and the `@nusabyte/jebat` npm launcher. Newest first. The site renders this file at https://jebat.online/changelog.html.

## 9.3.0 (2027-01-01)

Interface, memory, swarm and deployment parity with the 2027 agent-harness trends. Every change is covered by tests and deployed to jebat.online.

### CLI interface
- Live tool status: the status row shows the active tool with a progress bar (`terminal [███░░░░░░░] 3/10`).
- Omnipresent prompt: while a turn runs, Enter queues the next message and Esc interrupts, on a real TTY.
- `/context` — token breakdown (system, AGENTS.md, MEMORY.md, DESIGN.md, skills, history, tools) with window % from the catalog.
- Grouped `/help`, `/compact [focus]` with rules reload after compaction, `/remember` into `MEMORY.md`, `/memory` with recall stats.
- Percent-based auto-compaction (80% of the model window, keep 15k recent tokens) replaces the fixed 60k threshold.
- `/swarm` parallel background agents (`jebat_cli_new/swarm.py` over the jobs API) with board, token budget and `/stop`; auto-swarm hint for long prompts.
- PTY-capable background jobs (`job_start(pty=True)`, `job_write`), `jebat quickstart`, one-letter aliases (`c s w d q`).
- `--json` on `status`, `doctor`, `service`, `quickstart`, `pair` with one-line output, `error.code` and `fix`; banner shows the model context window; `CHROME_IS_TTY` turns off under `CLAUDECODE`/`CODEX_*/CI` etc.

### WebUI
- Remote pairing (`jebat pair --tailscale`, single-use code, `GET /webui/api/pair/status`, rate-limited exchange) restored behind the edge proxy; no HTTP basic auth prompt; same-origin `/webui/api/access/auto` unlock for loopback.
- Trust boundary: thread metadata (cwd/worktree/model/role, pin/archive), diff/commit/PR/rollback, approval inbox with relay (telegram/whatsapp/ntfy/webhook) and SSE (`/webui/api/events`), workbench + background jobs, host registry, governance ledger viewer, A2A audit, project bundle with tool policy enforced on the chat path, MCP approval gate bridged into the inbox.
- `#about` page in the FastAPI WebUI and `/about` in the Next.js app.

### Landing
- New CLI command sheet (`#cli`) with copy button and `jebat quickstart` as the first post-install step; 2027 welcome note (dismissible, frequency-capped); fixed the stylesheet link the landing CSS was missing.

## 9.2.0 (2026-12-22)

The CLI and the Pencak harness get a full pass: correctness fixes, native tool calling, checkpoints, pluggable seams, and a faster start. Every change below is covered by the test suite.

### CLI
- The model now sees the conversation: tool results and earlier turns were flattened away, leaving only the last message.
- Native function calling for OpenAI, Anthropic, Gemini and GitHub Models; text-parsed tool calls remain the fallback.
- Streaming in the REPL (one shared SSE reader), with real token counts from the API's `usage` when it sends one.
- Tool profiles are enforced: a delegated role can only call the tools its profile declares.
- Extension hooks now wrap every tool call, built-in tools included, exactly once.
- Provider retries with exponential backoff, capped per request.
- `--thinking` reaches providers (Anthropic maps it to an extended-thinking budget); role flags override the run's model.
- `--profile` actually isolates state (sessions, memory, providers, auth, checkpoints).
- `--json` for the `code` subcommand; the tool-round cap is configurable and says when it stops a turn.

### UI/UX
- Startup is about 6x faster (SQLAlchemy and an unused rich import left the CLI import path).
- Compact identity header by default (JEBAT, version, NUSABYTE, `nusabyte.my`); `/banner art` brings back the centered wordmark, whose J now has its full hook and base.
- Persistent status line above the prompt (model, mode, git branch, context %, cost) with configurable segments.
- Hierarchical approvals: once / always this tool / always this command / no.
- Session checkpoints with `/checkpoint`, `/rollback` and `/undo`.
- Folded tool cards, reopened with `/tool log` or the interactive `Ctrl+O` viewer.
- Inline `/command` and `@file` autocomplete, honest width-aware key hints, semantic themes with a live preview (`/themes`).
- The thinking spinner cycles emoji and shows a joke about the task.
- Terminal commands stream their output live.

### Harness (Pencak)
- Penyerang reads back the domain's `EXPERIENCE.md`, closing the write-only learning loop.
- Probe role edits are run-scoped instead of mutating the global `ROLES` table.
- Pluggable seams: `ContextPolicy`, `ModelAdapter` and `ToolExecutor`, injectable via `Engine(...)`.
- Session log derived from the ledger: `jebat harness runs`, `export --id`, and `fork --id --dest` (a re-chained, verifiable, resumable fork).

### Fixed
- `AGENT_PROFILES` was shadowed by a second table, so `/delegate` raised `KeyError`.
- `/swarm` had an unreachable duplicate branch; `/ghost` was advertised with no handler; `/editor` lost its text; `/details` and checkpoint setup were about to become locals in the REPL split.
- `swarm.dispatch_single`: the pentest branch called a nonexistent `to_dict()`, and the generic loop read nonexistent `iterations`/`tool_calls`; orchestrated results also dropped raw-scan findings.
- Dead code removed (`Agent._call`, `_show_command_picker`, `_extract_steps`, `tool_brainstorm`, `_sanitize_path`, `one_shot_requested`, the unused `repl.py`/`slash_commands.py`).

### Tests
- The CLI went from 25 tests to a real suite: agent context, checkpoints, hooks, context policy, startup, streaming, tool profiles, guardrails, worktree isolation, banner, spinner and UI quick wins.
- Hermetic pentest/OSINT suites: network lookups are stubbed, so they run in under a second instead of minutes and no longer fail intermittently. Full suite: 1003+ passing.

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
