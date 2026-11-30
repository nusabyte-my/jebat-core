# Warkah — Sovereign Agent Workstation
## GTM Blueprint: reverse-engineering ruflo, OpenBot ×2, OpenMausBot, BoxCompute → one product

**Date:** 2026-11-30 · **Status:** v1 draft for operator review
**Repo:** jebat-core `main` (sovereign Agent OS: 5 products, MCP bus, 3-tier RBAC, Ghost DB, Mimpi, harness)
**Goal:** ship a sixth product surface — a governed, sovereign "agent with hands" that combines the best of five teardowns — and take it to market via jebat.online.

---

## 1. What each target actually is (teardown synthesis)

| Project | What it is | The one thing it does better than everyone |
|---|---|---|
| **ruflo** (ruvnet, MIT) | Meta-harness for Claude Code/Codex: 98 agents, swarms, hooks, MCP server, TUI Mission Control | **Governance plane**: registered/configured/reachable/healthy/authorized as separate facts; worktree leases; no self-promotion of tools/network/secrets/spend. Loop discipline: recall→inspect→route→plan→execute→test→validate→receipt→handoff |
| **CopilotKit/OpenBot** (open.bot, MIT app + proprietary Intelligence) | Enterprise multi-agent workspace: channels, containerized computers (Chromium+terminal), CEL policy boundary, AG-UI | **CEL action boundary** intercepting every browser/file/MCP action, fail-closed; **initiator.kind** audit stamps (person/routine/responsibility/handoff) to expose unattended drift |
| **nightly-labs/OpenBot** (openbot.run, PolyForm-NC) | Local desktop for coding-agent CLIs over ACP; CDP browser with anti-bot stealth | **Browser engineering**: QuickJS-Wasm `run_script` (multi-step JS in one turn, 60-80% token cut), CDP stealth (no `Runtime` domain, GREASE/Client-Hint spoofing), site-indexed memories, "teach a task" DOM logger |
| **OpenMausBot** (milind-soni, Apache-2.0 core + enterprise/ carve-out; consumer face **mausbot.com**, docs at openmausbot.com) | Open Grok Bot: chat-app roster of real agents, BYO CLI, bot-box bubblewrap sandbox, Composio apps, proactive routines | **Two-process topology** (local harness server owns every agent process, one SSE fold, unknown driver degrades to "unavailable") + **bot-box** (bubblewrap, per-turn mount masking, egress proxy loopback-only, sign-in relay) + **UX shape**: agents as contacts |
| **BoxCompute** (SaaS, Cyberjaya MY) | KubeVirt full-VM cloud computers for agents; MCP/REST/SDK; live desktop + human takeover | **Persistent full VM** (systemd, days-long state, $0 stopped) + **ASEAN data-residency positioning** + clean MCP sandbox tools (`sandbox_create`, `command_run`, `file_edit`, `preview_create`). Note: MausBot *partners out* this layer (boat.dev as featured cloud-compute partner) rather than owning a sandbox plane — confirming compute is a wedge, not a commodity |

### Sandbox landscape (compute under the agent)
- E2B: Firecracker microVM, sub-second spawn, open runtime — the speed/standard reference
- Daytona / Vercel Sandbox / Modal / Upstash Box / CodeSandbox: containers/microVMs, SaaS-first, active-CPU billing
- **Crabbox (openclaw, MIT)**: meta-broker over 84 backends, lease manager, self-hostable — proves the "any backend" model works
- **Nobody self-hosts the whole stack end-to-end. BoxCompute is the only ASEAN player and it's SaaS-only.**

## 2. Whitespace — where every one of them is weak

1. **Sovereignty gap**: all "open" leaders compromise it — CopilotKit hides memory in a proprietary Intelligence sidecar; OpenBot(.run) is PolyForm noncommercial; MausBot Cloud runs on Fly.io; BoxCompute is closed SaaS. **A full open-source sovereign stack (agent + harness + memory + compute + channels) does not exist.**
2. **Governance gap**: nightly runs `danger-full-access`/`approvalPolicy: never`; CopilotKit ships `allow:["true"]` defaults. JEBAT's governed loop (gates, ledger, circuit breaker, confirm tiers) is *already built* — none of them have it.
3. **Compute gap in ASEAN**: BoxCompute alone has residency positioning; nobody offers **BYO-VPS/KVM self-hosted compute plane** (MausBot's BYO-VPS is the only seed of it, per-bot only).
4. **Channel gap**: OpenBot/MausBot are desktop-first; JEBAT already speaks WhatsApp (wa-router, warkah). A governed agent with hands, reachable **from WhatsApp**, is uncontested.
5. **Audit gap**: Ruflo federates trust; CopilotKit stamps initiators; **nobody ships a hash-chained evidence ledger as the product's spine**. JEBAT has it.

**The synthesis nobody can copy without becoming us:** sovereign agent OS + governed execution + ledgered evidence + BYO-compute + WhatsApp-first reach.

## 3. The product: **Warkah** — "the letter" (send work, receive proof)

> **One-liner:** A governed agent workstation that runs on your infrastructure, works like a team of contacts you message from WhatsApp or the web, does real work with real computers (browser, shell, code), and proves every action with a verifiable evidence ledger.

- **Not** an Electron monolith (reject nightly), **not** a K8s cluster to evaluate (reject CopilotKit), **not** Fly-hosted SaaS (reject MausBot Cloud), **not** a closed VM meter (reject BoxCompute).
- **Shape:** one binary/daemon (JEBAT harness server), Postgres+SQLite state, MCP tool plane (150 tools, tiers: 33 confirm / 113 default / 4 dangerous — live, verified via `jebat harness mcp` 2026-11-30), headless-first with web + WhatsApp clients. Degrade, never crash (MausBot discipline).

### Architecture (what we take from whom)

```mermaid
flowchart TD
  subgraph Clients["Clients (thin, no transports)"]
    WA[WhatsApp warkah]
    WEB[Web studio]
    CLI[jebat CLI / REPL]
  end
  subgraph Core["JEBAT harness server (one process, tier-gated)"]
    BUS[canonical event bus · NDJSON/SSE fold]
    GOV[governance plane — ruflo: registered/configured/reachable/healthy/authorized + leases]
    CEL[CEL action boundary — CopilotKit: fail-closed, initiator stamps]
    LEDGER[hash-chained evidence ledger — ours]
    ROUTES[7 reasoning modes · 17 providers · local llama.cpp fallback]
  end
  subgraph Hands["Agent hands (least privilege)"]
    BROWSER[stealth CDP browser — nightly: QuickJS run_script, site memories]
    BOX[bot-box sandbox — MausBot: bubblewrap, egress gate, sign-in masking]
    COMPUTE[compute plane]
  end
  COMPUTE -->|local box| BOX
  COMPUTE -->|BYO VPS/KVM| CVM[full Linux VM — BoxCompute persistence model]
  COMPUTE -->|microVM| E2B[E2B/Daytona/Crabbox — pluggable backends]
  WA --> BUS
  WEB --> BUS
  CLI --> BUS
  BUS --> GOV --> CEL --> BROWSER & BOX & CVM & E2B
  BROWSER & BOX & CVM & E2B --> LEDGER
  LEDGER --> GOV
```

### Roles (JEBAT jurus, extended)
Panglima (plan-only) → Pawang (read-only recon) → Hulubalang (sandboxed act) → Hakim (gates) → Bendahara (ledger) → Jurutulis (reports) → Mimpi (dream consolidation). Approvals surface as inline cards in WhatsApp/web (MausBot UX). **Initiator stamps** on every action (CopilotKit). **Approval tiers map to existing MCP tiers** (auto / confirm).

### Compute plane (the BoxCompute answer, sovereign edition)
- **Local** (default): bubblewrap bot-box on the host.
- **BYO compute**: operator's VPS/KVM/host — full persistent VM with systemd, days-long tasks, `$0 when stopped` (BoxCompute's persistence economics, on *your* hardware; MausBot's BYO-VPS hardening: SSH-only, never open ports, no stored keys).
- **Burst**: pluggable E2B/Daytona/Crabbox adapters for sub-second microVMs when a mission needs scale.
- MCP surface mirrors BoxCompute's clean four (`sandbox_create` / `command_run` / `file_edit` / `preview_create`) + `desktop_screenshot`/`desktop_action` for human-in-the-loop takeover.

### Security non-negotiables (ARTEX lesson baked in)
No unauthenticated UI on public interfaces; UI binds 127.0.0.1 / behind auth gateway; egress allowlists; capability grants time-boxed via leases, never permanent; secrets write-only; fail-closed CEL; kill-switch + circuit breaker (already in harness).

## 4. Brand & reposition

- **Name:** **Warkah** ("letter/message" in Malay — heritage-consistent with Hang Jebat lore, matches the WhatsApp send-work/get-proof shape, and reuses the existing `warkah-*` landing assets).
- **Category claim:** *Sovereign Agent Workstation* — a NEW category, not "another OpenBot."
- **Positioning statement:** *"OpenBot for enterprises that must own the stack. jebat.online runs on your VPS, your models, your WhatsApp number — and hands you a signed evidence ledger for everything your agents did."*
- **Voice:** sovereign, governed, evidence-first. No hype badges, no download-count theater (explicitly reject ruflo's inflated npm badges — the "honest copy" hallmark fix we already shipped).

### Proof narrative (GTM wedge)
JEBAT's existing repo is the moat story: MCP bus (150 tools, tier-gated), RBAC, Ghost DB, Mimpi, governed harness with hash-chained ledger, WhatsApp channel, local-model fallback. Each teardown competitor lacks ≥2 of those. Say it as a comparison table, not adjectives. (PITCH.md's "47 tools" is stale; cite the live count.)

## 5. GTM plan (AARRR, 90-day, developer-tool motion)

**ICP:** (a) dev shops/agencies in ASEAN building client automations (WhatsApp-native ops, data-residency sensitive); (b) sovereign/regulated teams (finance, gov-adjacent) burned by SaaS agent platforms; (c) agent builders wanting governed hands without building NemoClaw themselves.

**Stage & budget assumptions (open decisions if wrong):** bootstrapped, $0–2K/mo, organic-first, founder-led DevRel. No paid until signal.

| Stage | 90-day moves |
|---|---|
| **Acquisition** | (1) Land the Warkah page on jebat.online with the teardown-based comparison table (our repo vs OpenBot×2 vs MausBot vs BoxCompute on: license, self-host, governance, channels, compute, evidence). (2) Ship 2-3 technical deep-dives (CEL boundary; QuickJS browser scripts; bot-box anatomy) — documentation-as-SEO. (3) Launch post on r/OpenSourceAI + HN "Show HN: sovereign agent workstation, governed by an evidence ledger" — the differentiator is *governance + sovereignty*, not features. (4) `pair` cross-CLI skill distribution (already proven: hermes one-shot live). |
| **Activation** | `curl -fsSL jebat.online/install | sh` → daemon up → `jebat warkah setup` → **WhatsApp QR pairing in <10 min**; first mission from WhatsApp with one governed task (e.g. "watch this repo, open PRs") → ledger link in chat = the aha. Success metric: first mission with PASS verdict within 24h. |
| **Retention** | Routines (MausBot's "keep an eye on my day" pattern, enterprise-tuned: inbox watch, repo patrol, recon sweeps); Mimpi digests as weekly "what your agents learned" message; ledger verify as trust ritual. |
| **Referral** | Evidence ledger = shareable receipts: every mission report is a public-proof artifact (hash-chained, verifiable) — agents' work markets itself. Operator badge: "governed by JEBAT." |
| **Revenue** | Open core (MIT, matching the repo's declared license) + paid: (1) **Warkah Cloud** (managed home, ASEAN region — direct BoxCompute counter, but agent-first); (2) **Warkah VPS license** (€9–25/mo per host, nightly's price ladder but permissive-licensed); (3) enterprise orchestration/audit (support, SLA, RBAC federation à la ruflo's trust tiers). |

**North-star metric:** missions run end-to-end with a PASS verdict from WhatsApp, per week. Leading: pairings/week, ledger verifies/week.

**Pricing sanity vs landscape:** BoxCompute $16.99/49; nightly €9/18/24-80; E2B free-$150; Upstash free-$0.10/CPU-h. Our wedge: **self-host free forever, paid = managed ASEAN home + per-VPS license**. No compute markup on BYO (transparent pass-through; Crabbox precedent).

**90-day roadmap:** W1-2 unblock (WhatsApp pairing UX, install script, landing + comparison table); W3-4 foundation (CEL boundary v1, bot-box on Linux, ledger report links); W5-8 velocity (QuickJS browser scripts, routines, BYO-VPS compute, docs SEO); W9-12 compound (launch post, cross-harness eval demo — same mission across ruflo/OpenBot/JEBAT —, first paying conversions, Mimpi weekly digest).

**What we explicitly skip (and why):** Electron desktop (monolith, MAUs follow web/WA first); anti-bot stealth arms race beyond vanilla-CDP (compliance risk + maintenance treadmill; revisit only if recon missions demand it); K8s multi-tenant (CopilotKit's eval overhead; single-daemon + RBAC covers our ICP); federation mesh (ruflo's is impressive but pre-revenue for us).

## 6. Engineering build order (maps to repo modules)
1. **warkah daemon**: two-process split onto jebat harness server (bus.py, engine.py — pencak lineage), typed HTTP + SSE, 127.0.0.1 bind.
2. **bot-box port**: bubblewrap + egress gate + sign-in masking (MausBot `server/bot-box/` as blueprint, MIT-compatible Apache study; reimplement, don't copy — check NOTICE/licensing per file).
3. **CEL boundary**: policy engine at the MCP tool gateway; initiator stamps into the ledger schema (ledger.py extension).
4. **Browser plane**: CDP + QuickJS `run_script` + site memories (memory.py integration).
5. **Compute plane**: box (local) → BYO-VPS (SSH/Docker, MausBot hardening) → E2B/Daytona adapters (optional, post-launch).
6. **WhatsApp client**: wa-router → warkah thread mapping, approval cards as WA interactive messages.

## 7. Honest risks
- **License hygiene**: OpenMausBot is Apache-2.0 (fine to study), nightly is PolyForm-NC (study architecture, never copy code), ruflo MIT, CopilotKit mixed (app MIT, Intelligence proprietary). Clean-room what we borrow; credit inspiration in docs, not code.
- **Two OpenBots** in market + naming confusion is *good* for us: "OpenBot" is becoming a generic term; Warkah sidesteps the name entirely.
- **WhatsApp ToS** risk for automation — mitigate: user-operated number, opt-in threads, approval-first UX (already the product's shape).
- **Scope discipline**: this blueprint is a 2-quarter surface; the 90-day plan deliberately ships the governed WhatsApp agent first, compute plane second.

---

*Sources: local clones `harness-workspace/repos/{ruflo,openmausbot}` + prior REA (JEBAT-ULTRA-HARNESS-RESEARCH.md); web research via scouts (open.bot, openbot.run, boxcompute.ai, competitor pricing pages) 2026-11-30. [INFERENCE] where scouting could not verify: BoxCompute traction numbers, CopilotKit Intelligence pricing tiers.*
