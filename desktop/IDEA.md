# IDEA

## What it is
A sovereign, local-first agent OS desktop app: JEBAT runtime on the user's
own machine, with agents, channels, autonomy and a governed sandbox.

## Name
**JEBAT** - Sovereign Agent OS.
One line: *JEBAT is a warrior with a ledger, a forge, and a memory.*

## Core ideas
1. Local-first. Data and keys stay on the machine; cloud is optional.
2. BYOK + OAuth. Any model, any provider, one app.
3. Channels as inboxes. Telegram, WhatsApp, Discord, Email bound to agents.
4. Governed autonomy. L0-L4 dial with budgets, gates and a hash-chained ledger.
5. Sandboxed by default. One box per mission, deny-by-default egress.
6. Inspectable. Memory, tools, sandbox and ledger all visible in the UI.

## Inspirations (real repos on this machine where available)
- openbot-clone (Electron/SolidJS skeleton, agent workspace model)
- openmausbot, openclaw, muse-agent, openmanus (digests in jebatcore/harness-workspace)
- JEBAT webui + CLI (the runtime itself)

## Not yet decided
- [ ] Final shell decision confirmed after spike (Tauri vs Electron)
- [ ] Whether to keep openbot's cloud/multiplayer or gateway-only
- [ ] Local inference: Ollama detection only vs bundling llama.cpp
- [ ] Pricing validation

## Next steps
1. Spike: `jebat --mode rpc` prompt round-trip.
2. Scaffold Tauri 2 + SolidJS in `ui/` and `src-tauri/`.
3. Build the brand kit (avatar SVG, tokens CSS).
4. Forge panel prototype against `Forge.create()` API sketch.
