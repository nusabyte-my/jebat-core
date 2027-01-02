# JEBAT v9.4.0 — Sovereign Agent OS & Agent Workstation

![Version](https://img.shields.io/badge/version-v9.4.0--stable-10b981?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-71717a?style=flat-square)
![Python](https://img.shields.io/badge/python-%3E%3D3.11-10b981?style=flat-square)
![npm](https://img.shields.io/badge/npm-%40nusabyte%2Fjebat%409.4.0-10b981?style=flat-square)
![MCP](https://img.shields.io/badge/MCP-native-8b5cf6?style=flat-square)

> **Sovereign execution, private memory, and audited intelligence.**

JEBAT is a self-hosted agent workstation: it runs the labs' real agent CLIs (Claude Code, Codex, and others) side by side on your own machines, with one daemon, persistent memory, an MCP server *and* client, and a WebUI. Your code, your keys, your rules. Named after the Malay warrior **Hang Jebat**.

**The MVP, in one line:** talk to your fleet, watch it work, approve what matters, and keep every call on the record -- `jebat repl` (or the desktop) for the conversation, the governed tool bus for the work, the hash-chained ledger for the record.

## What's new in 9.4 (2027-01-02)

**SEO / GTM** — Seven new Compare & Learn pages targeting long-tail queries where JEBAT wins: alternatives to Claude Code, Codex CLI, and Aider; deep-dives on the MCP approval gate, hash-chained audit log, agent approval gate (head term), and pentest approval queue. JSON-LD now includes `author` + `keywords` on all Article pages; changelog is a `CollectionPage` with `SoftwareVersion` + `datePublished`. `llms.txt` and `sitemap.xml` updated. npm `@nusabyte/jebat@9.4.0` published.

**SEO/AEO/GEO layer** — `sitemap.xml` is generated at build time with real `lastmod` (25 URLs incl. `about`, legal, news lanes), `robots.txt` declares both sitemaps and allows 17 AI crawlers (GPTBot, ClaudeBot, PerplexityBot, Google-Extended, Applebot, …), JSON-LD on every page: home `WebSite` + `Organization` + `SoftwareApplication` (featureList ×10, keywords, offers) + 2× `HowTo` (install, Tailscale pairing) + `FAQPage`; `TechArticle`/`AboutPage`/`CollectionPage`/`WebPage` + `BreadcrumbList`; `/news/` index + lanes get `CollectionPage` + `ItemList`, entries get `NewsArticle`. Six long-tail pages: `/vs/claude-code`, `/vs/codex-cli`, `/vs/aider`, `/learn/mcp-approval-gate`, `/learn/hash-chained-audit-log`, `/use/pentest-approval-queue`. `llms.txt` is version-stamped by the build.

**Landing** — Twitter card completed, font `swap` + preload, tour rows get copy-per-row + "Open in WebUI" links, outcome lines on each tour panel, static intel fallback (`noscript`), gate REPL key hint, FAQ source/start entries, `aria-current` only on the active tree link. Legacy landing variants retired (`PITCH_DECK.html`, `v3.html`, `/landing/`) with 301s to `/`.

**npm launcher** — `@nusabyte/jebat` 9.4.0 (was 9.0.0 on the registry): installs the matching `v9.4.0` tag (falls back to `main`), `npx @nusabyte/jebat menu|studio|cyber|vault` delegates to the 9.4 CLI, `jebat vault new <name>` per-user vault.

## Compare & Learn

| Page | Target Query | Why it matters |
|---|---|---|
| [Claude Code alternative](https://jebat.online/vs/claude-code.html) | `claude code alternative self-hosted` | Self-hosted agent with approval gate & hash-chained ledger |
| [Codex CLI alternative](https://jebat.online/vs/codex-cli.html) | `codex cli alternative self-hosted` | Your provider, content-based gate, swarm |
| [Aider alternative](https://jebat.online/vs/aider.html) | `aider alternative approval gate` | Tool-call gate, evidence ledger, MCP server mode |
| [MCP approval gate](https://jebat.online/learn/mcp-approval-gate.html) | `mcp approval gate human in the loop` | How the gate classifies & stops risky calls |
| [Hash-chained audit log](https://jebat.online/learn/hash-chained-audit-log.html) | `hash chained audit log ai agent` | Verify, don't trust — SHA-256 chain for harness runs |
| [Agent approval gate](https://jebat.online/learn/agent-approval-gate.html) | `self hosted ai agent approval gate` | **Head-term page** — human-in-the-loop by default |
| [Pentest approval queue](https://jebat.online/use/pentest-approval-queue.html) | `pentest tools approval queue` | Dual-use cyber tools gated by confirm |

## What's new in 9.3 (2027-01-01)

**Interface** — the prompt stays alive while a turn runs (`Enter` queues, `Esc` interrupts); a live status row shows the active tool and its progress; `/context` breaks down what fills the window; `/compact [focus]` compacts with a focus and re-reads `AGENTS.md`/`MEMORY.md` afterwards; `/help` is grouped; `/remember` writes a project fact into `MEMORY.md`; `--json` on `status`, `doctor`, `service`, `quickstart`, `pair` returns one line with `error.code` + `fix` for agents; the banner shows the model context window.

**Memory** — auto-compaction is a percentage of the model window (80%, keep the last 15k tokens) instead of a fixed 60k threshold; `/memory` shows the file plus recall stats.

**Swarm** — `/swarm <task>` fans independent subtasks into parallel background jobs (`jebat_cli_new/swarm.py` over the jobs API) with a live board, a token budget (`--budget 50k`) and `/stop`; long multi-clause prompts get a one-line hint, never an automatic fan-out; background jobs can run on a pseudo-terminal (`job_start(pty=True)`, `job_write`) so dev servers and REPLs stream.

**WebUI trust boundary** — every thread carries workspace/model/role/pin/archive metadata; diff, commit, PR and rollback; an approval inbox fed by the safety hook, the MCP approval gate and the pentest queue, relayed to Telegram/WhatsApp/ntfy/webhook and pushed live over SSE (`/webui/api/events`); workbench + background jobs + host registry + governance ledger viewer + A2A audit + project bundle with a per-thread tool policy enforced on the chat path.

**Game dev, cybersecurity & vault** — `/studio` (GameSpec → Phaser/Godot project → playtest, sprites/art bible, balance, design audit, export) and `/cyber` (pentest scan/subs/dns/headers/ssl/cve/secrets/sbom/shodan/breach, pending approvals) are quick menus in the REPL and `jebat studio` / `jebat cyber` one-shot commands; `/menu` is the single quick menu. `jebat vault new <name>` creates a per-user vault on vault.jebat.online (own token, own boards, own wiki slice).

**Remote & edge** — `jebat pair --tailscale` and `jebat service install --start` are the supported path to reach the WebUI from another device; the WebUI no longer asks for HTTP basic-auth credentials (the app's own key still gates `/webui/api` and `/webui/ws`).

## Quick Start

```bash
# Zero-install via npm launcher (first run bootstraps the Python core)
npx @nusabyte/jebat quickstart       # guided first-run: provider, model, profile, prompt
npx @nusabyte/jebat provider add     # configure a provider once
npx @nusabyte/jebat repl             # interactive console
npx @nusabyte/jebat chat "hello"     # one-shot
npx @nusabyte/jebat agent "audit all API endpoints in src/services"
npx @nusabyte/jebat webui            # WebUI at http://127.0.0.1:8787/webui/
```

**Requirements:** Python >= 3.11; Node.js >= 18 for the npm launcher.

> The npm package is a thin launcher around the Python core. **Do not `pip install jebat`** -- that name is an unrelated PyPI package. The bootstrap is the only supported install path.

### Source checkout

```bash
git clone https://github.com/nusabyte-my/jebat-core.git
cd jebat-core
bash install.sh
jebat quickstart
```

The installer provisions Python, a venv and the `jebat` launcher in `~/.local` (no sudo). Profiles: `--cli`, `--desktop`, `--mcp`, `--all`, `--no-inference`, `--yes --quiet` for CI, and `--print-mcp-config=<ide>` to emit an IDE config without installing.

## The CLI in 30 seconds

```bash
jebat                                  # REPL — same as `jebat repl`
jebat c "refactor the parser"          # aliases: c chat, s status, w workbench, d doctor, q quickstart
jebat quickstart                       # where everything is, and the exact command for each gap
```

Inside the REPL:

| Action | How |
|---|---|
| Commands | `/` then Tab — grouped `/help` by category (Core, Session, Tools, Agent, Memory, Security) |
| Files in context | `@path` inserts the file; `@dir` the listing |
| Shell into context | `!` prefix |
| Tool cards | `Ctrl+O` opens the tool call log while typing |
| Live status | bottom row: model, mode, git, context, tool progress (`terminal [██████░░░░] 6/10`), cost |
| While a turn runs | keep typing: Enter queues the next message, Esc interrupts (the prompt is alive) |
| Context check | `/context` — token breakdown of system prompt, `AGENTS.md`, `MEMORY.md`, skills, history, tools, window % |
| Compaction | auto at 80% of the model window, keeping the last 15k tokens; `/compact [focus]` compacts now and re-reads `AGENTS.md`/`MEMORY.md` |
| Memory | `/remember [user\|feedback\|project\|reference] <fact>` writes `MEMORY.md`; `/memory` shows the file and recall stats; `/recall <query>` searches memory |
| Game dev tooling | `/studio build <prompt> [out]` prompt → GameSpec → project → playtest; `/studio spec`, `ideas`, `character`, `npc`, `balance`, `audit`, `godot`, `export`, `playtest`, `tools` |
| Cybersecurity | `/cyber scan|subs|dns|headers|ssl|cve|secrets|sbom|shodan|breach <target>` — confirm-gated pentest tools; `/scan`, `/audit`, `/ports` offline checks |
| Quick menu | `/menu` — one screen for game dev, cybersecurity, swarm, context/memory and session tools (also `jebat studio …` / `jebat cyber …` one-shot) |
| Vaults | `jebat vault new <name>` creates a per-user vault on vault.jebat.online (own token, own boards, own wiki slice); `jebat vault list\|del <name>\|url`; admin token from `JEBAT_VAULT_TOKEN` |
| Parallel work | `/swarm <task> [--budget 50k] [--parallel]` fans subtasks into background agent jobs; `/swarm status` shows the board; `/stop [id]` cancels |
| Background jobs | `job_start(command, pty=True)` for interactive programs, `job_write(id, text)` to type into them, `job_output`, `job_stop`, `job_list` |
| Safety | `/safety auto\|confirm\|dangerous`; confirm and dangerous calls wait for an approver; nobody there means refused |
| Delegate | `/delegate ...` to claude/codex/gemini/opencode/kilo/qwen/pi when installed |

The auto-orchestrator (`/swarm`, `AutoOrchestrator.run(..., parallel=True)`) splits a task into subtasks and runs each as its own background agent job on the same job runner — same board, same budget, same stop button.

## Remote work

Run the WebUI from any device on your tailnet:

```bash
jebat service install --start     # systemd --user unit, bound to 127.0.0.1
jebat pair --tailscale            # prints a single-use https://<magicdns>/webui/?pair=<code>
jebat service status              # check unit state and the URL
```

The pairing code expires in five minutes, is consumed once, and is exchanged for the server key in the browser (kept in `sessionStorage`, never in a URL). Remote access is Tailscale Serve or an SSH tunnel — never a public Funnel. Runbook: [docs/REMOTE-WORK.md](docs/REMOTE-WORK.md).

## What It Does

| Capability | Detail |
|---|---|
| **Safety** | Three tiers -- `auto` runs, `confirm` asks, `dangerous` refuses -- enforced at the MCP gate and the CLI; a thread's tool policy is enforced on the chat path (`TOOL_DENIED[...]`) |
| **Ledger** | Every tool call recorded in a hash-chained, tamper-evident ledger you can inspect and verify (`/webui/governance` walks the chain) |
| **One REPL** | `jebat repl` -- agent loop + shell; slash commands are a registry, not hardcoded |
| **Agentix** | Solution lifecycle: `create` -> `build` -> `eval` -> `deploy` -> `run`, with teams and parallel runs |
| **MCP both ways** | The server exposes every registered tool over stdio or stateless Streamable HTTP (`/mcp`); the client calls other MCP servers as native tools |
| **Memory** | 6-type eternal memory (working, episodic, semantic, procedural, emotional, prospective), heat-scored, in your own SQLite; auto-compaction with 80% threshold and rules reload |
| **autoMimpi / SelfLearn** | Dream-cycle consolidation of session traces; per-project adaptation without cross-contamination |
| **Providers** | OpenAI, Anthropic, Google Gemini, OpenRouter, Ollama, llama.cpp, 9Router, and custom OpenAI-compatible backends, with explicit key resolution (`key` / `env` / `store`) |
| **Air-gap** | Local models, self-hosted deploy (local, Docker, VPS), E2EE gateway holding the keys |
| **Domain suites** | Game Studio (`game_build`, `game_playtest`, `game_balance`, `game_spec`, `game_design_audit`), Design (`design_antislop_check`, `design_visual_critique`, `design_visual_qa`) and Cybersecurity (`pentest_scan`, `pentest_orchestrate`, `sec_scan`, `sec_sbom`) as first-class tools |
| **Workbench** | Parallel git worktrees per task, a rebase-and-verify merge queue, shared sessions and bots |
| **Harness** | Governed autonomy loop with least-privilege roles, machine-verifiable gates and the hash-chained ledger; its WebUI at `/nv/` (`jebat harness serve`) |
| **WebUI** | FastAPI dashboard with threads, workspace diff/commit/PR/rollback, approval inbox (MCP gates + pentest queue + Telegram/WhatsApp/ntfy/webhook relay), live SSE, project bundles, host registry, governance ledger |

## MCP

MCP protocol revisions `2024-11-05` through `2026-07-28`, including `2025-11-25` (stateless -- each request self-contained, safe behind a load balancer).

```bash
jebat mcp ide-config                  # print config templates for your IDE
jebat mcp pair                       # detect installed IDEs and merge the server in
jebat mcp serve --transport stdio     # serve for an IDE
JEBAT_MCP_TOOLS_ALLOW=file_read,grep jebat mcp serve --transport stdio  # narrow the allowlist
```

A `tools/call` walks one governed path: allowlist -> gate (`safety_tier`) -> execution -> hash-chained ledger. Confirm and dangerous tools return `approval_required` with the exact arguments instead of running; the same call is registered in the WebUI approvals inbox (one record per tool+arguments digest), and approving that exact call lets the retry through. Subscriptions (`resources/subscribe`), request cancellation (`notifications/cancelled`) and `completion/complete` are implemented. For a remote deployment, put authentication in front of the HTTP transport (`JEBAT_API_KEY`) and never expose it unauthenticated.

Full setup: [MCP.md](MCP.md) and [WORKSTATION_MCP_GUIDE.md](WORKSTATION_MCP_GUIDE.md).

## CLI at a Glance

```bash
jebat repl                          # interactive console (/ for the palette)
jebat chat "..." | code "..." | agent "..."
jebat quickstart                    # guided first run (--json for machines)
jebat workflow list                 # 9 operator playbooks
jebat learning analyze|advise|dream|status|search|feedback
jebat wiki list|search|show
jebat tools list                    # the tool catalog
jebat agentix create|build|eval|deploy|run|team|runs|doctor
jebat workbench --help              # parallel worktrees and the merge queue
jebat harness serve                 # governed autonomy loop, /nv/ WebUI
jebat provider add|list             # provider configuration
jebat mcp serve|pair|ide-config
jebat pair --tailscale              # remote WebUI pairing
jebat service install --start       # systemd --user WebUI unit
jebat config import -s omp|opencode|claude
jebat doctor                        # registry/build/budget checks; --json one line with fix
```

## Configuration

`~/.jebat/config.yaml`:

```yaml
llm:
  provider: ollama
  model: qwen2.5-coder:7b
  api_base: http://127.0.0.1:11434
  fallback_providers: [openai, anthropic, openrouter]
safety:
  default_tier: confirm
  sandbox_restricted: true
agent:
  max_iterations: 10
  stream_tokens: true
```

The installer seeds a local unified router (`http://127.0.0.1:8000/v1`) as the active provider, registers local Ollama (`http://127.0.0.1:11434`) as inactive, and adds the JEBAT Online MCP endpoint. Switch with `/provider <id>`. Public services at [jebat.online](https://jebat.online): `/api/status`, `/swagger`, `/openapi.json`, `/webui/`.

## Architecture

```
jebat/
  core/          agent loop, orchestrator, delegation
  mcp/           one package, both directions: server, client, transport, prompts, resources
  repl/          the single REPL: loop, ui, commands, wordmark, palette, cards, picker
  features/      capability suites (game_studio, security, pentest, sentinel, memory, wiki, ...)
  llm/           multi-provider routing
  services/      API + WebUI (FastAPI + Next.js dashboard)
  harness/       governed autonomy loop, hash-chained evidence ledger, sessions
  workbench/     parallel git worktrees and the merge queue
  orchestration/ DAG workflow engine
  multitenancy/  tenant isolation
jebat_cli_new/   the CLI entry point (`jebat`), Agentix and its specialist catalog
webui/           Next.js dashboard
```

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest tests/test_cli_quickwin.py -q
```

Repository conventions, the plan index and the operating posture live in `AGENTS.md`, `BOOTSTRAP.md`, `MASTER_INDEX.md`, `DESIGN.md` and `docs/`.

## Documentation

- [docs/CLI_GUIDE.md](docs/CLI_GUIDE.md) — every subcommand and slash command
- [docs/REMOTE-WORK.md](docs/REMOTE-WORK.md) — Tailscale pairing, mounts, unit files
- [docs/WORKBENCH.md](docs/WORKBENCH.md) — parallel worktrees and the merge queue
- [docs/HARNESS.md](docs/HARNESS.md) — governed autonomy loop
- [docs/ARCHITECTURE-SECURITY.md](docs/ARCHITECTURE-SECURITY.md) — threat model and security boundaries
- [docs/JEBAT_WORKFLOWS.md](docs/JEBAT_WORKFLOWS.md) — operator playbooks
- [docs/plans/](docs/plans/) — shipped and open plans

## License

MIT — see [LICENSE](LICENSE).

---

## How JEBAT Works (Workflow)

JEBAT runs one daemon on your machine. Every tool call flows through the same pipeline:

```
┌─────────┐     ┌─────────────┐     ┌──────────┐     ┌─────────┐
│   YOU   │────▶│   GATE      │────▶│ EXECUTE  │────▶│ LEDGER  │
│ (input) │     │ classify    │     │ (run)    │     │ (record)│
└─────────┘     │ auto/       │     │          │     │ hash-   │
                │ confirm/    │     └──────────┘     │ chained │
                │ dangerous   │                      └─────────┘
                └─────────────┘
```

**Step 1 — You type:** `jebat /cyber scan example.com`  
**Step 2 — Gate classifies:** `pentest_scan` → `confirm` tier (risky, needs approval)  
**Step 3 — Gate holds:** call sits in approval inbox (`jebat cyber pend`) until you say yes  
**Step 4 — Execute:** only after your approval does the tool run  
**Step 5 — Ledger records:** every call, argument, result, and decision is hash-chained (SHA-256)

---

## MCP Quick Start

```
┌──────────┐   stdio/HTTP   ┌──────────────────┐
│   IDE    │◀───────────────│   JEBAT MCP      │
│ (Cursor/ │   JSON-RPC     │   Server v9.4.0  │
│  VS Code)│◀───────────────│   • tools/list   │
└──────────┘                │   • tools/call   │
                            │   • resources    │
                            │   • prompts      │
                            └──────────────────┘
```

```bash
# 1. Install (one command, no sudo)
curl -fsSL https://raw.githubusercontent.com/nusabyte-my/jebat-core/main/scripts/autoinstall.sh | bash

# 2. Pair your IDE
jebat mcp ide-config   # prints Cursor / VS Code / Windsurf JSON

# 3. Use from your IDE — every call is classified & logged
```

---

## CLI Surfaces

| Surface | Command | What it does |
|---------|---------|--------------|
| REPL | `jebat` | Omnipresent prompt, `/` for commands, `@FILE`, `!CMD` |
| Menu | `jebat menu` / `/menu` | One screen — every surface at once |
| Game dev | `jebat studio` / `/studio` | GameSpec → project → playtest (GAME badge) |
| Cybersecurity | `jebat cyber` / `/cyber` | Pentest tools behind confirm gate (SEC badge) |
| Vault | `jebat vault` | Per-user vault tenants, isolated boards |
| Swarm | `jebat /swarm` | Parallel background agents + token budget |
| MCP | `jebat mcp serve` | Serve tools over MCP stdio/HTTP |

---

## Proof & Concept

**Hash-chained ledger** — every harness run appends a SHA-256-linked entry. You can verify integrity at any time:

```bash
jebat ledger verify     # recomputes the chain, reports any break
jebat ledger export     # dump all entries for audit
```

**Approval gate proof** — confirm-tier tools never run unattended:

```bash
jebat cyber scan example.com   # → held in approval inbox
jebat cyber pend               # → review + approve/deny
```

**Version consistency** — all components report `v9.4.0`:

```
Component              Version
─────────────────────────────────
pyproject.toml         9.4.0
jebat/__init__.py      9.4.0   ← MCP initialize advertises this
jebat-npm/server.json  9.4.0   ← @nusabyte/jebat@9.4.0
MCP protocol           2026-07-28
Total MCP tools        139
```

---

## Install Popup (live on jebat.online)

Click **Install** on the homepage → a modal opens with:

1. **Copy** the one-line installer
2. **Open your terminal** (Linux/macOS/WSL hints)
3. **Paste + Enter** — the installer detects OS, IDEs, CLI tools, existing JEBAT, then prompts before installing

Then click **Check JEBAT** in the modal to verify `jebat --version`.

---

Repository conventions, the plan index and the operating posture live in `AGENTS.md`, `BOOTSTRAP.md`, `MASTER_INDEX.md`, `DESIGN.md` and `docs/`.
