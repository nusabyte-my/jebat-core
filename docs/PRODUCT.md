# JEBAT Desktop - Product Brief

## Positioning

*Your agent. Your keys. Your machine.*

The sovereign alternative to hosted agent SaaS: a local-first desktop app
that runs the JEBAT runtime on the user's own hardware, with every model,
channel and tool under their control - and a governed, inspectable sandbox
for everything the agent executes.

## Features

### 1. Balai workspace
- Multiple agents, each with name, avatar, instructions, workspace, provider
  roles and memory.
- Agent-to-agent handoff and shared channels.
- Sessions resume like the CLI (`jebat -c`, `-s <id>`).

### 2. BYOK + OAuth inference
| Auth type | Providers | UX |
|---|---|---|
| API key | OpenAI, Anthropic, Gemini, xAI, Groq, NVIDIA NIM, OpenRouter, AgentRouter | paste, test, stored in OS keyring |
| OAuth device flow | providers that support it (GitHub Copilot, Google, xAI) | sign in, code, browser |
| CLI login reuse | Codex, Claude Code, OpenCode | detect and import |
| Local | Ollama, LM Studio, llama.cpp | auto-detect on localhost |
| Custom | any OpenAI-compatible baseURL | url + key + model list |

Role mapping per agent: `smol`, `plan`, `vision`, `task`, `advisor`, `slow`.

### 3. Channels
| Channel | Transport | Pairing |
|---|---|---|
| Telegram | Bot API | bot token from @BotFather |
| WhatsApp | Baileys / wa-router | QR pair |
| Discord | bot token + gateway | invite URL |
| Email | IMAP / SMTP | host, user, app password |

Each channel binds to an agent and a policy: who may talk, autonomy
ceiling, approval mode, quiet hours. Inbound messages land in the same
conversation store as desktop chat. Gateway runs local or on the
self-hosted VPS.

### 4. Agentix autonomy dial
| Level | Behavior |
|---|---|
| L0 ask | chat only |
| L1 suggest | proposes, never runs |
| L2 approve | acts, risky calls gated |
| L3 mission | multi-step with budget caps |
| L4 fleet | spawns teams with declared members |

Plus kill switch, per-mission cost meter, ledger view, verdict badges.

### 5. TukangBesi sandbox
See `sandbox/SANDBOX.md`. One box per mission, deny-by-default egress,
Forge panel with kill switch.

### 6. Extras
- Embedded browser for previews and web research.
- Warkah evidence browser (hash-chained ledger).
- Mimpi memory inspector (recall, strength, consolidation).
- Command palette (Ctrl/Cmd+K).
- Tray icon with quick actions and global kill switch.

## UI layout

```
┌ top: workspace switcher · presence · token/cost meter ──────────┐
│ rail        │ conversation canvas            │ context panel  │
│ agents      │ messages, artifacts, tool      │ memory         │
│ channels    │ cards, diff views              │ approvals      │
│ missions    │                                │ sandbox lease  │
│             │ composer: / model · attach     │ ledger         │
└─────────────┴────────────────────────────────┴────────────────┘
```

Onboarding is a conversation, not a form: the avatar asks four questions
(name, what you do, which model, connect a channel) and writes the config.

## Tech stack

- Shell: Tauri 2 (Rust core, system webview)
- UI: SolidJS + TypeScript
- Runtime: Python sidecar over JSON-RPC stdio (`jebat --mode rpc`)
- Store: platform data dir; OS keyring for secrets
- Packaging: AppImage/deb/rpm, dmg (notarized), msi/nsis (signed)

## Pricing

| Tier | Price | Includes |
|---|---|---|
| Free | $0 | local app, BYOK, 1 agent |
| Pro | $19/mo | channels, autonomy L3, sync, unlimited agents |
| Team | $39/seat | shared gateway, multiplayer, roles |
| Enterprise | custom | managed VPS, custom MCP, hardening |

## GTM

- Audiences, in order: developers paying for multiple AI subs; security/ops
  teams; SEA SMBs where WhatsApp is the inbox; enterprises via VPS tier.
- Launch: waitlist on jebat.online -> private beta -> Product Hunt + Show HN
  -> Malaysian dev/security communities -> build-in-public.
- Distribution: Homebrew, winget, AppImage/deb/rpm, direct dmg/msi.
- North star: missions completed per week.
  Activation: first agent + first key + first successful tool call.

## Build phases

| Phase | Scope | Exit criteria |
|---|---|---|
| 0 spike | run `jebat rpc` by hand, prompt round-trip from clone UI | one prompt answered end-to-end |
| 1 shell | Tauri 2 scaffold, sidecar manager, RPC client, chat | chat works against real runtime |
| 2 parity | providers panel, approvals, sessions resume | openbot-clone features matched |
| 3 ecosystem | embedded webui window for learning/memory/agentix/warkah | dashboards visible in app |
| 4 sandbox | Forge panel, platform jails, ledger integration | tool calls boxed and inspectable |
| 5 distribution | CI matrix builds, updater, signing | installers on jebat.online |
