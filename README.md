# JEBAT Desktop

Sovereign Agent OS as a local app for Linux, macOS and Windows.

## What this is

A desktop client for the JEBAT agent runtime (`jebat` CLI, v8.5.2) with:

- **Balai** workspace: multiple agents, each with name, avatar, workspace,
  provider roles and memory.
- **BYOK + OAuth** inference: API keys, OAuth device flow, CLI login reuse,
  local models (Ollama / LM Studio / llama.cpp), custom OpenAI-compatible
  endpoints. Keys live in the OS keyring, never in config files.
- **Channels**: Telegram, WhatsApp, Discord, Email. Each binds to an agent
  with its own autonomy policy.
- **Agentix autonomy dial**: L0 ask / L1 suggest / L2 approve / L3 mission /
  L4 fleet, with hard budgets (tokens, minutes, dollars), kill switch and
  hash-chained ledger.
- **TukangBesi sandbox (the Forge)**: every tool call isolated per platform,
  one box per mission, deny-by-default egress, workspace copy-on-write,
  inspectable in the Forge panel.

## Architecture

```
JEBAT Desktop (Tauri 2 shell + SolidJS UI)
├── sidecar A: jebat --mode rpc        JSON-RPC 2.0 over stdio
├── sidecar B: jebat webui (optional)  FastAPI dashboards
├── sandbox:  bwrap (Linux) / Seatbelt (macOS) / AppContainer (Windows)
│             with Docker and microVM adapters as upgrades
├── store:    platform data dir + OS keyring for secrets
└── updater:  Tauri updater
```

The RPC protocol already exists in `jebat_cli_new/rpc.py`:
`initialize`, `prompt`, `tool`, `models`, `skills`, `tools`, `shutdown`.

## Workspace

```
jebat-desktop/
├── docs/          brand, product brief, sandbox design, GTM, status
├── brand/         tokens, assets references
├── design/        UI/UX specs
├── src-tauri/     Rust shell (sidecar supervision, keyring, updater)
├── ui/            SolidJS frontend
├── sidecar/       packaging scripts for the Python runtime
├── sandbox/       sandbox adapter design and platform notes
├── assets/        avatar, icons
└── scripts/       dev.sh (vite + shell in one command)
```

## Run (dev)

```
scripts/dev.sh
```

## Status

See `docs/STATUS.md`. The UI talks to the real runtime over JSON-RPC; the app
window renders with live provider data.

## Related

- `~/nusabyte/jebatcore` - the JEBAT runtime (Python, v8.5.2)
- `~/Desktop/openbot-clone` - Electron/SolidJS desktop reference skeleton
- `jebat.online` - the public surface and deployment tiers
