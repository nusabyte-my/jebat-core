# JEBAT MCP Integration (Stateless v2026-07-28)

JEBAT can act as a local Model Context Protocol (MCP) server from a full workspace checkout. It exposes the tools enabled in that checkout to VS Code, Cursor, Windsurf, JetBrains, and other compatible clients.

The supported entry point is `python ./jebat-mcp`. The npm launcher is for the CLI and does not itself host MCP. Remote MCP deployments must be self-hosted and protected by authentication.

The server negotiates MCP protocol versions `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`, and `2026-07-28` (stateless). The v2026-07-28 stateless architecture eliminates session bindings — each request is self-contained, enabling horizontal scaling behind standard load balancers. In addition to tools, it exposes workflow resources and governed prompts so an IDE can recover context before acting.

## Quick Setup

- **[Kiro IDE pairing guide (PDF)](docs/JEBAT_MCP_KIRO_GUIDE.pdf)** — Easy npx installation, Kiro Chat prompts, tool approvals, and troubleshooting.

### Kiro IDE (automatic pairing)

Bootstrap once, then let JEBAT detect and configure installed IDEs:

```bash
npx --yes @nusabyte/jebat --version
npx --yes @nusabyte/jebat mcp pair
```

Pair only Kiro with `jebat mcp pair --ide kiro`. Inspect detected IDEs without
writing files using `jebat mcp pair --list`. The command preserves unrelated
settings and MCP servers, backs up existing JSON, and uses the installed `jebat`
launcher for stdio. Restart/reconnect Kiro, then type `#` in Kiro Chat and select
**plan-act-verify-remember**.

The bootstrap installer also supports `--ide` (detect supported IDEs),
`--ide=kiro` (Kiro only), and `--no-ide` (skip pairing). Non-interactive installs
do not opt into IDE changes automatically.

### Kiro IDE (manual npx configuration)

Bootstrap once in a terminal:

```bash
npx --yes @nusabyte/jebat --version
```

Add to `.kiro/settings/mcp.json` (Command Palette → **Kiro: Open workspace MCP config (JSON)**):

```json
{
  "mcpServers": {
    "jebat": {
      "command": "npx",
      "args": ["--yes", "@nusabyte/jebat", "mcp", "serve", "--transport", "stdio"],
      "disabled": false
    }
  }
}
```

Save and confirm **jebat** is connected in Kiro → **MCP servers**. In Kiro Chat,
type `#` and select JEBAT's **plan-act-verify-remember** prompt or another listed
JEBAT tool/resource. `/load-jebat` is a CLI command, not a native Kiro command.

### VS Code

Add to `.vscode/mcp.json`:

```json
{
  "mcp": {
    "servers": {
      "jebat": {
        "command": "python3",
        "args": ["/absolute/path/to/jebat-mcp"]
      }
    }
  }
}
```

### Cursor

Add to `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "jebat": {
        "command": "python3",
        "args": ["/absolute/path/to/jebat-mcp"],
      "env": {}
    }
  }
}
```

### Windsurf

Add to `~/.windsurf/mcp.json`:

```json
{
  "mcpServers": {
    "jebat": {
        "command": "python3",
        "args": ["/absolute/path/to/jebat-mcp"],
      "env": {}
    }
  }
}
```

### Claude Desktop

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "jebat": {
        "command": "python3",
        "args": ["/absolute/path/to/jebat-mcp"]
    }
  }
}
```

## Available Tools

When connected via MCP, JEBAT exposes the tools registered by the installed workspace. Common capability groups include:

| Tool | Description |
|------|-------------|
| File operations | Read, write, patch, search workspace files |
| Terminal operations | Execute approved shell commands |
| Memory and search | Store, recall, and search workspace context |
| Enabled integrations | Browser, scheduling, and other configured capabilities |

## Context Surfaces

| Surface | URI / name | Purpose |
|---------|------------|---------|
| Resource | `jebat://workflow` | Shared operating policy and nine opt-in playbooks |
| Resource | `jebat://tools` | Current tool names, safety tiers, and timeouts |
| Prompt | `plan-act-verify-remember` | Reusable governed task workflow for IDE agents |
| Prompts | `workflow-audit`, `quickwin-triage`, `spec-to-ship` | Evidence-backed audit, ranked improvements, verified feature delivery |
| Prompts | `release-readiness`, `incident-response`, `dependency-upgrade` | Release gates, incident recovery, version-aware migration |
| Prompts | `automation-readiness`, `session-handoff` | Safe repeat execution and grounded continuation |
| Resources | `jebat://learning/profile`, `jebat://learning/advisor`, `jebat://kb/learning` | Project-scoped retention analysis, cited advice, and persistent dream/advice history |

Playbooks accept required string `task` and optional string `scope`. They render guidance only: no agent spawn, schedule activation, or deployment. CLI equivalent: `jebat workflow show NAME --task "objective" --scope .`.
Invalid prompt names/arguments return `-32602`; terse discovery retains optional arguments. `project-onboard` is confined to the server workspace. Project recall reports `project_root`: compare it with the IDE workspace before using its facts.
See [Operating workflows](docs/JEBAT_WORKFLOWS.md) for verification and known limits.

Write-capable tool calls return machine-readable `approval_required` metadata before execution. The IDE can show the exact tool, arguments, and safety tier; approval remains explicit in JEBAT CLI.

Learning tools: `learning_advisor(focus, limit)`, `learning_kb_search(query, kind, limit)`, `learning_kb_status()`, and CONFIRM-gated `learning_feedback(record_id, outcome, evidence)`. Feedback outcomes are `helpful`, `unhelpful`, or `dismissed`; they are reviewer judgments, not task-success probabilities. Advice creation persists only local KB records, never executes the proposed action or calls a model. `mimpi_dream` reports `partial` when consolidation committed but report/mirror persistence failed.
See [Learning advisor and KB](docs/JEBAT_WORKFLOWS.md#learning-advisor-and-kb) for exact commands, storage, and shared-JSON concurrency limits.

## Transport Options

### stdio (default)
```bash
python ./jebat-mcp --transport stdio
```
Best for local IDE connections.

### Tool packs and profiles

One server, many audiences. `--pack` narrows what a client sees to a named set of tools, and
`--profile` is one word for the common switches:

```bash
# Only SEO tools, for a website-intelligence client
python ./jebat-mcp --pack seo

# Security tools only, read-only: nothing that writes runs
python ./jebat-mcp --pack security --profile readonly

# Everything, as before
python ./jebat-mcp --pack all --profile full
```

| Pack | Tools |
|---|---|
| `dev` | files, terminal, processes, browser, search, vision, image, todo, clarify, execute_code |
| `seo` | `seo_*` |
| `security` | `pentest_*`, `cve_*` and the security surfaces |
| `memory` | memory, sessions, recall, project facts, mimpi, selflearn |
| `agents` | agent, delegate, harness, swarm, fleet, cron, goal |
| `mcp` | MCP client/server management, connectors, auth |
| `all` | every pack |

`--profile readonly` hides every writing tool (the same as `JEBAT_MCP_READ_ONLY=1`);
`--profile assessor` selects the security pack (active testing still needs a signed scope
record, see `JEBAT_ONLINE_UPGRADE_PLAN.md`); `--profile full` is no narrowing. An exact
`JEBAT_MCP_TOOLS_ALLOW` list still narrows a pack further, and a pack narrows an allowlist.

### Jobs: long tool calls without blocking the IDE

A scan or a crawl takes minutes; JSON-RPC takes one request at a time. Start it as a job and
collect it later:

| Method | Params | Answers |
|---|---|---|
| `jobs/start` | `{name, arguments}` | the job (`jobId`, `state`, timings); runs the tool in the background |
| `jobs/status` | `{jobId}` | `state` (`running`/`done`/`error`/`cancelled`), `startedAt`, `endedAt`, `elapsedMs` |
| `jobs/result` | `{jobId}` | the status plus the tool's own answer once finished |
| `jobs/cancel` | `{jobId}` | the status after cancelling |

A job runs the same `tools/call` path, so packs, the read-only filter and approval tiers
apply to it exactly as to a direct call. At most 8 run at once; finished jobs are kept for an
hour.

### HTTP (SSE)
```bash
python ./jebat-mcp --transport http --host 127.0.0.1 --port 8099
```
Best for remote connections or multi-user setups.

### Streamable HTTP (Stateless)
```bash
python ./jebat-mcp --transport streamable-http --host 127.0.0.1 --port 8100
```
Uses the single `/mcp` endpoint. Fully stateless as of v2026-07-28 — no session bindings, horizontally scalable behind Nginx/HAProxy. Put it behind an authenticated reverse proxy before allowing network access.

### Multi-Instance Deployment (Production)
```bash
# Run 2-4 instances behind Nginx round-robin on VPS
pm2 start "python ./jebat-mcp --transport streamable-http --port 8100" --name mcp-0
pm2 start "python ./jebat-mcp --transport streamable-http --port 8101" --name mcp-1
pm2 start "python ./jebat-mcp --transport streamable-http --port 8102" --name mcp-2
```
```nginx
# Nginx upstream (no sticky sessions needed — stateless)
upstream jebat_mcp {
    server 127.0.0.1:8100;
    server 127.0.0.1:8101;
    server 127.0.0.1:8102;
}
server {
    location /mcp {
        proxy_pass http://jebat_mcp;
    }
}
```

## Full Sovereign Harness Capabilities

JEBAT MCP operates as an active sovereign harness rather than a passive tool server:

1. **Ghost Database Integration (14 Tools)**:
   - Direct SQL execution (`ghost.sql`), schema inspection (`ghost.schema`), and metrics (`ghost.metrics`).
   - Ephemeral database branching (`ghost.create`, `ghost.fork`) and checkpoint restoration (`ghost.checkpoint.create`, `ghost.checkpoint.restore`) for zero-risk test runs.

2. **Dynamic Live Context Resources**:
   - `jebat://memory/project`: Real-time project facts (stack, conventions, environment, gotchas) from SelfLearn.
   - `jebat://memory/dream`: Consolidated heuristics, learning profile, and suggestions from autoMimpi.
   - `jebat://database/schema`: Active database schema layout and definitions.

3. **Autonomous Agent Execution (`agent_execute`)**:
   - Multi-turn ReAct coding engine powered by Hermes scratchpad (`<thought>`) and Atomic Agents Pydantic validation.
   - Allows IDEs to offload entire multi-step coding/debugging loops to the server in a single call.

4. **Dual-Store Vector Memory (SelfLearn + autoMimpi + Ghost DB)**:
   - Cross-session memory traces in `~/.jebat/memory/traces.json` mirrored to Ghost DB / SQLite-vec for semantic search.

5. **Production Deployment on VPS .206**:
   - Stateless Streamable HTTP endpoint(s) running on ports 8100-8102 under PM2, reverse-proxied via Nginx at `https://jebat.nusabyte.my/mcp`.
   - v2026-07-28: no sticky sessions — round-robin across instances for HA and zero-downtime restarts.

6. **Advisor Tools (Jev-style System One Decisions)**:
   - `advisor_classify`: Classify text into categories with confidence (~100ms)
   - `advisor_verify`: Yes/no claim verification with calibrated probability
   - `advisor_score`: Rate text on a scale with confidence
   - `advisor_decide`: Full multi-question typed decision in one parallel pass
   - Backend: TypeSafe Jev API when `TYPESAFE_API_KEY` is set; local fallback otherwise

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `JEBAT_PROVIDER` | Provider to use | ollama |
| `JEBAT_MODEL` | Model name | qwen2.5-coder:7b |
| `JEBAT_API_KEY` | API key for cloud providers | - |
| `TYPESAFE_API_KEY` | TypeSafe Jev API key for advisor tools | - (local fallback) |
| `TYPESAFE_BASE_URL` | TypeSafe API base URL | `https://api.typesafe.ai` |
| `JEBAT_MCP_PORT` | Deployment-defined HTTP port | 8099 |
| `JEBAT_MCP_TOKEN` | Required to bind a non-loopback host; every HTTP request must carry it (`Authorization: Bearer …` or `x-api-key`) | - |
| `JEBAT_MCP_READ_ONLY` | `1` exposes only `auto`-tier tools; writing tools disappear from `tools/list` and are refused at `tools/call` | - |
| `JEBAT_MCP_TOOLS_ALLOW` | Comma-separated tool names to expose (all when unset) | - |
| `JEBAT_MCP_MAX_RESULT_CHARS` | Cap on one tool/resource/prompt result; the full text moves to an artifact | 12000 |

## Troubleshooting

### Connection refused
1. Ensure the full JEBAT workspace and Python dependencies are installed.
2. Test the local server: `python ./jebat-mcp --transport stdio`

### Tools not showing
1. Check IDE MCP settings
2. Restart IDE after adding config
3. Check JEBAT logs: `~/.jebat/logs/mcp.log`

### Authentication errors
1. Keep remote MCP behind an authenticated reverse proxy.
2. Configure provider credentials only on the server that needs them.

## Downstream MCP Servers (workspace pattern)

Workspace configs register external MCP servers alongside JEBAT:

| Server | Registered in | Purpose |
|---|---|---|
| `rea` | `.vscode/mcp.json`, `.cursor/mcp.json`, `.agents/mcp.json` | REA (Reverse Engineer Anything) — `npx -y rea-agents@6.1.0 mcp`. Version-pinned; update deliberately (REA pins registrations to the setup version). |

Per-solution MCP servers: `jebat agentix deploy <solution> --target mcp` prints a
paste-ready config that serves one built Agentix solution as `agentix_run` +
`agentix_status` tools (`python -m jebat_cli_new.agentix_mcp_server --solution <name>`).

The JEBAT tool surface itself exposes the solution foundry to connected clients:
`agentix_list`, `agentix_create` (specialist copy or objective auto-draft),
`agentix_deploy` (local registry or MCP config), and `agentix_from_mcp` (draft a
solution from a configured MCP server); the NusaByte fleet task bus adds
`fleet_agents`, `fleet_tasks`, and `fleet_dispatch` (route work to the
nusabyte-hermes specialists over `bus/tasks/`).

CLI-side bridge: `jebat agentix from-mcp <server>` wraps any server registered under
`mcp:` in `~/.jebat/config.yaml` (override `JEBAT_MCP_CONFIG`) into a solution whose
ReAct loop calls it through `mcp_describe` / `mcp_call`; a server entry may set
`require_approval: true` to gate every call behind the CLI confirmation. See
`docs/AGENTIC-SOLUTIONS.md` for the landscape and the nusabyte.bot architecture
this feeds.
