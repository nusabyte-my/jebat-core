# JEBAT Desktop

Sovereign Agent OS as a local app for Linux, macOS and Windows.

## What this is

The desktop surface of the JEBAT agent runtime (`jebat` CLI, v9.0.0): the
Balai workspace in a native window, with the same governed tools, memory and
ledger the CLI uses -- and the full WebUI dashboard one click away.

## Features

The MVP is the whole thing working together: **talk to your fleet, watch it
work, approve what matters, and keep every call on the record.** Each feature
below is a piece of that.

### The MVP path

- **Balai workspace**: multiple agents, each with name, avatar, workspace,
  provider roles and memory. Add one from the rail, remove any inline.
- **Ask and watch**: the composer sends a prompt to the real runtime; the
  answer streams back, and each tool call appears as it happens -- name,
  command, duration, pass or fail, output behind a fold.
- **Inbox -- the "needs you" queue**: approvals, handshake asks, finished
  handoffs and failures, answered inline (approve / deny / always, accept /
  decline, dismiss).
- **Ledger**: every event, filterable by kind (approval, handoff, tool,
  prompt, mcp, system) with live counts -- denials and auto-approvals stay
  auditable instead of buried in the stream.
- **Canvas**: delivered pages and files render beside the conversation;
  "Now", "Steps", "From the specialists" and "Files on their computers" track
  the work live, and a page is scaled to fit or shown at real width.
- **WebUI window**: the rail opens the full dashboard (missions, memories,
  channels, analytics, settings) as its own window, starting the local
  WebUI server when it is not already running.

### Around the MVP

- **BYOK + OAuth** inference: API keys, OAuth device flow, CLI login reuse,
  local models (Ollama / LM Studio / llama.cpp), custom OpenAI-compatible
  endpoints. Keys live in the OS keyring, never in config files.
- **Channels**: Telegram, WhatsApp, Discord, Email, each bound to an agent
  with its own autonomy policy. The Telegram gateway runs from the app.
- **Agentix autonomy dial**: L0 ask / L1 suggest / L2 approve / L3 mission /
  L4 fleet, with hard budgets (tokens, minutes, dollars), a kill switch and
  the hash-chained ledger.
- **TukangBesi sandbox (the Forge)**: tool calls isolated per platform --
  bwrap (Linux), Seatbelt (macOS), AppContainer (Windows), with Docker and
  microVM adapters as upgrades -- deny-by-default egress, workspace
  copy-on-write, inspectable in the Forge panel.
- **Routines**: a per-agent schedule (15m / 1h / 6h / 24h + prompt); results
  and failures land in the inbox.
- **Voice input**: dictation through the webview's SpeechRecognition, shown
  only where the API exists.
- **MCP pairing**: pair the app with a remote MCP endpoint from Settings;
  the catalog is written where the runtime already looks (owner-only file).

## Architecture

```
JEBAT Desktop (Tauri 2 shell + SolidJS UI)
├── sidecar:  jebat --mode rpc        JSON-RPC 2.0 over stdio
├── webui:    jebat webui window     FastAPI dashboard on 127.0.0.1:8787
├── sandbox:  bwrap (Linux) / Seatbelt (macOS) / AppContainer (Windows)
│             with Docker and microVM adapters as upgrades
├── store:    platform data dir + OS keyring for secrets
└── updater:  Tauri updater
```

The RPC side lives in `jebat_cli_new/rpc.py` (runtime) and
`src-tauri/src/rpc.rs` (client): `initialize`, `prompt` (with streaming
deltas, cancel, fallback), `tool`, `models`, `skills`, `tools`, `shutdown`,
plus server-initiated approval requests the shell forwards to the inbox.

## Workspace

```
jebat-desktop/
├── docs/          architecture, product brief, streaming plan, status
├── brand/         tokens, brand system
├── design/        UI/UX specs
├── src-tauri/     Rust shell (sidecar supervision, keyring, updater, WebUI window)
├── ui/            SolidJS frontend
├── sidecar/       packaging scripts for the Python runtime
├── sandbox/       sandbox adapter design and platform notes
├── assets/        avatar, icons
└── scripts/       dev.sh (vite + shell in one command)
```

## Run (dev)

```bash
scripts/dev.sh
```

Or manually: `cd ui && npm install && npm run dev` in one terminal, then
`cd src-tauri && cargo run` in another. A raw `cargo build` binary is a dev
build that loads `http://localhost:5173`, so vite must be running first.

## Status

See `docs/STATUS.md` -- what is verified, what is open, and what the next
milestones are.

## Related

- `~/nusabyte/jebatcore` -- the JEBAT runtime (Python, v9.0.0)
- `jebat.online` -- the public surface and deployment tiers
