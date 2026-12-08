# JEBAT v9.0.0 — Sovereign Agent OS & Agent Workstation

![Version](https://img.shields.io/badge/version-v9.0.0--stable-10b981?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-71717a?style=flat-square)
![Python](https://img.shields.io/badge/python-%3E%3D3.11-10b981?style=flat-square)
![npm](https://img.shields.io/badge/npm-%40nusabyte%2Fjebat%409.0.0-10b981?style=flat-square)
![MCP](https://img.shields.io/badge/MCP-native-8b5cf6?style=flat-square)
![Tests](https://img.shields.io/badge/tests-784%20passing-10b981?style=flat-square)

> **Sovereign execution, private memory, and audited intelligence.**

JEBAT is a self-hosted agent workstation: it runs the labs' real agent CLIs (Claude Code, Codex, and others) side by side on your own machines, with one daemon, persistent memory, an MCP server *and* client, and a WebUI. Your code, your keys, your rules. Named after the Malay warrior **Hang Jebat**.

**The MVP, in one line:** talk to your fleet, watch it work, approve what matters, and keep every call on the record -- `jebat repl` (or the desktop) for the conversation, the governed tool bus for the work, the hash-chained ledger for the record.

## Quick Start

```bash
# Zero-install via npm launcher (first run bootstraps the Python core)
npx @nusabyte/jebat provider add      # configure a provider once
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
curl -fsSL https://raw.githubusercontent.com/nusabyte-my/jebat-core/main/install.sh | bash
jebat repl
```

The installer provisions Python, a venv and the `jebat` launcher in `~/.local` (no sudo). Profiles: `--cli`, `--desktop`, `--mcp`, `--all`, `--no-inference`, `--yes --quiet` for CI, and `--print-mcp-config=<ide>` to emit an IDE config without installing.

## What It Does

| Capability | Detail |
|---|---|
| **Safety** | Three tiers -- `auto` runs, `confirm` asks, `dangerous` refuses -- enforced at the MCP gate and the CLI |
| **Ledger** | Every tool call recorded in a hash-chained, tamper-evident ledger you can inspect and verify |
| **One REPL** | `jebat repl` -- agent loop + shell; slash commands are a registry, not hardcoded |
| **Agentix** | Solution lifecycle: `create` → `build` → `eval` → `deploy` → `run`, with teams and parallel runs |
| **MCP both ways** | The server exposes every registered tool over stdio or stateless Streamable HTTP (`/mcp`); the client calls other MCP servers as native tools |
| **Memory** | 6-type eternal memory (working, episodic, semantic, procedural, emotional, prospective), heat-scored, in your own SQLite |
| **autoMimpi / SelfLearn** | Dream-cycle consolidation of session traces; per-project adaptation without cross-contamination |
| **Providers** | 16 registered backends, OpenAI-compatible, with explicit key resolution (`key` / `env` / `store`) |
| **Air-gap** | Local models, self-hosted deploy (local, Docker, VPS), E2EE gateway holding the keys |
| **Domain suites** | Game Studio (`game_build`, `game_playtest`, `game_balance`), Design (`design_antislop_check`, `design_visual_critique`) and Cybersecurity (`pentest_scan`, `sec_scan`, `sec_sbom`) as first-class tools |
| **WebUI** | Next.js dashboard (`webui/`) across chat, missions, memories, agents, analytics, channels, settings, plus the studio pages |

## MCP

MCP protocol revisions `2024-11-05` through `2026-07-28`, including `2025-11-25` (stateless -- each request self-contained, safe behind a load balancer).

```bash
jebat mcp ide-config                  # print config templates for your IDE
jebat mcp pair                       # detect installed IDEs and merge the server in
jebat mcp serve --transport stdio     # serve for an IDE
JEBAT_MCP_TOOLS_ALLOW=file_read,grep jebat mcp serve --transport stdio  # narrow the allowlist
```

A `tools/call` walks one governed path: allowlist → gate (`safety_tier`) → execution → hash-chained ledger. Confirm and dangerous tools return `approval_required` with the exact arguments instead of running. For a remote deployment, put authentication in front of the HTTP transport (`JEBAT_API_KEY`) and never expose it unauthenticated.

Full setup: [MCP.md](MCP.md) and [WORKSTATION_MCP_GUIDE.md](WORKSTATION_MCP_GUIDE.md).

## CLI at a Glance

```bash
jebat repl                          # interactive console (/ for the palette)
jebat chat "..." | code "..." | agent "..."
jebat workflow list                 # 9 operator playbooks
jebat learning analyze|advise|dream|status|search|feedback
jebat memory store|search|stats
jebat file read|write|patch|search|undo|tree
jebat tools list|inspect
jebat agentix create|build|eval|deploy|run|team|runs|doctor
jebat config import -s omp|opencode|claude
jebat doctor                        # registry/build/budget checks
```

The REPL is the primary surface: `/help`, `/tool list`, `/resume <id>`, `/compact`, `/safety auto|confirm|dangerous`, `@FILE` to attach, `!COMMAND` to run a shell command into context.

## Platform Suite

Five products sharing one memory layer and MCP bus: **JEBAT Core** (the engine), **Sahabat** (companion -- briefing, meetings), **Keris** (pentest orchestrator), **Pandai** (skills, code tools), **Perisai** (multi-channel bots -- Telegram, Discord, Slack, Signal, Matrix, WhatsApp).

```bash
jebat keris scan example.com --profile quick     # quick | standard | full | vuln
jebat nexus list|add|send|broadcast|health|stats
jebat companion chat|briefing|meeting|stats
```

## Configuration

`~/.jebat/config.yaml`:

```yaml
llm:
  provider: ollama
  model: qwen2.5-coder:7b
  api_base: https://jebat.online/ollama
  fallback_providers: [openai, anthropic, openrouter, groq]
safety:
  default_tier: confirm
  sandbox_restricted: true
agent:
  max_iterations: 10
  stream_tokens: true
```

The install seeds **JEBAT Online** (`https://jebat.online/v1`, OpenAI-compatible) as the active default; local Ollama is registered but inactive. Switch with `/provider <id>`. Public services at [jebat.online](https://jebat.online): `/api/status`, `/swagger`, `/openapi.json`, `/webui/`.

## Architecture

```
jebat/
  core/          agent loop, orchestrator, delegation
  mcp/           one package, both directions: server, client, transport, prompts, resources
  repl/          the single REPL: loop, ui, commands, wordmark, palette, cards, picker
  features/      capability suites (game_studio, security, companion, sentinel, nexus, image_gen, ...)
  llm/           multi-provider routing
  services/      API + WebUI (FastAPI + Next.js dashboard)
  harness/       hash-chained evidence ledger, sessions
  orchestration/ DAG workflow engine
  multitenancy/  tenant isolation
jebat_cli_new/   the CLI entry point (`jebat`), Agentix and its specialist catalog
webui/           Next.js 15 dashboard
```

## Security

- Three-tier tool classification (`auto` / `confirm` / `dangerous`), enforced at the MCP gate.
- Allowlist (`JEBAT_MCP_TOOLS_ALLOW`) plus named packs/profiles (`--pack`, `--profile readonly|assessor|full`).
- Hash-chained, append-only evidence ledger; every call recorded.
- Path containment on file resources; SSRF validation that re-resolves DNS per hop.
- Authenticated HTTP MCP transport (timing-safe compare); IDE sampling content is size-capped and marked untrusted.
- Per-call deadlines: a hung tool returns a structured `isError`, never wedges the IDE.

## Development

```bash
.venv/bin/python -m pytest tests -q        # 784 passed, 5 skipped
```

Platform support: macOS, Linux, Windows (PowerShell/CMD/Git Bash), WSL2.

## Documentation

- [MCP.md](MCP.md) -- MCP integration and IDE setup
- [WORKSTATION_MCP_GUIDE.md](WORKSTATION_MCP_GUIDE.md) -- workstation MCP guide
- [docs/JEBAT_WORKFLOWS.md](docs/JEBAT_WORKFLOWS.md) -- operating workflows and the learning lifecycle
- [docs/LLAMACPP_VPS_DEPLOYMENT.md](docs/LLAMACPP_VPS_DEPLOYMENT.md) -- inference deployment runbook
- [jebat_cli_new/README.md](jebat_cli_new/README.md) -- CLI quick reference

## License

MIT. Developed and maintained by **NusaByte** (Shaidan Shaari / humm1ngb1rd).

🗡️ **JEBAT** -- *Because warriors remember everything that matters.*
