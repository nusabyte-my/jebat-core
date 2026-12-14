# Product Marketing Context

**Document version:** v1
**Last updated:** 2026-12-06

## Product Overview
**One-liner:** JEBAT is the self-hosted workstation for running AI agents on your own machines -- your code, your keys, your rules.
**What it does:** A sovereign agent OS and workstation: a CLI/REPL, an MCP server and client, a WebUI dashboard, persistent memory, and multi-agent orchestration. You run the labs' real agent CLIs (Claude Code, Codex, and others) side by side on hardware you own, across every machine you link, under your own logins.
**Product category:** AI agent workstation / developer tooling (the shelf: "AI coding agents", "MCP", "self-hosted AI").
**Product type:** Open-source self-hosted platform (MIT), distributed as a Python core with an npm launcher.
**Business model:** Open source (MIT), free to self-host; commercial value is in deployment, support and hosted/enterprise services around the core. Pricing details are an open decision (see Goals).

## Target Audience
**Target companies:** Developers and small technical teams already using coding agents; second ring: regulated teams needing air-gap or on-prem AI.
**Decision-makers:** The developer who runs agents daily (user + champion); tech lead / platform engineer (technical influencer); security or compliance lead in regulated contexts (financial buyer).
**Primary use case:** Running coding agents and MCP tooling on your own infrastructure, without code or prompts leaving your network.
**Jobs to be done:**
- "Run a coding agent on my own machine, on my own code, without it leaving my network."
- "Give my IDE an MCP server that actually knows this workspace."
- "Keep one set of agents and memories across all my machines."
**Use cases:** local agent workstation; air-gapped deployment; IDE integration via MCP; multi-agent orchestration; persistent memory across sessions; multi-channel bots (Telegram, Discord, Slack) for teams that want them.

## Personas
| Persona | Cares about | Challenge | Value we promise |
|---------|-------------|-----------|------------------|
| Developer running agents daily | speed, tool fidelity, no lock-in | agents scattered across clouds and windows | one workstation, your tools, your machine |
| Tech lead / platform engineer | reliability, ops, team adoption | no standard way to run agents on-prem | one daemon, every machine, deployable anywhere |
| Security / compliance lead | data residency, auditability, RBAC | cloud agents leak code and prompts | air-gap deploy, E2EE gateway, local storage |

## Problems & Pain Points
**Core problem:** Coding agents are powerful but rent-seeking: your code, prompts, keys and workflow live in someone else's cloud, split across windows and subscriptions.
**Why alternatives fall short:**
- Stitched CLIs + scripts: fragile, no shared memory, no cross-machine story.
- Generic chat UI + API key: no tools, no workspace, no persistence.
- Cloud agent products: code leaves your network; no air-gap option; lock-in.
**What it costs them:** leaked code and prompts, subscription sprawl, lost context between sessions, no way to meet on-prem requirements.
**Emotional tension:** wanting the agents without the dependency; distrust of where the code goes; fatigue with re-explaining context.

## Competitive Landscape
**Direct:** Claude Code, Codex CLI, Cursor -- single-vendor agents; they fall short on multi-vendor, multi-machine, self-hosted operation.
**Secondary:** cloud agent platforms and generic chat UIs pointed at APIs -- they fall short on tools, memory, and data residency.
**Indirect:** doing it by hand with a terminal and a notebook -- falls short on memory, orchestration and repeatability.

## Differentiation
**Key differentiators:**
- Runs the labs' real CLIs, never wraps them.
- One daemon across linked machines; agents live outside it, so restarts never drop work.
- MCP in both directions (server and client).
- Air-gappable, local models, E2EE gateway that holds the keys.
- Persistent memory and sessions in your own SQLite.
**How we do it differently:** we're the workstation, not another agent -- a supervisor and a shell around the tools people already use.
**Why that's better:** you keep every tool, gain cross-machine continuity, and keep your data.
**Why customers choose us:** sovereignty plus no compromise on the tools they already trust.

## Objections
| Objection | Response |
|-----------|----------|
| "I already use Claude Code / Codex." | Keep them -- JEBAT runs them side by side and adds memory, machines and MCP. |
| "Self-hosting is a hassle." | One install command; the daemon manages itself; deploy local, docker, VPS or air-gap. |
| "Why not just a cloud agent?" | Your code and keys stay yours; air-gap is impossible in the cloud. |

**Anti-persona:** teams that want a fully hosted, zero-setup SaaS and never care where their code goes; non-technical users.

## Switching Dynamics
**Push:** subscription sprawl, lost context, unease about code leaving the network.
**Pull:** one workstation, every tool kept, data stays home.
**Habit:** existing agent CLIs and editor muscle memory.
**Anxiety:** "will my tools still work?" -- answered by running the real CLIs unchanged.

## Customer Language
**How they describe the problem:**
- "my agents are scattered everywhere"
- "I don't want my repo going to someone's cloud"
- "I keep re-explaining the same context"
**How they describe us:**
- "it's like a cockpit for agents"
- "self-hosted, but it actually runs Claude Code"
**Words to use:** sovereign, self-hosted, workstation, own your stack, air-gapped, MCP-native.
**Words to avoid:** "AI platform" alone (too vague), "revolutionary", "game-changing", agent-hype vocabulary shared with everyone else.
**Glossary:**
| Term | Meaning |
|------|---------|
| Harness | One running agent session |
| DSH | A domain-specific harness package installed from the Store |
| Gate / sumpah | Approval checkpoint in the harness loop |
| MCP | Model Context Protocol -- the tool/context bus |

## Brand Voice
**Tone:** precise, sovereign, quietly warm.
**Style:** direct, technical, no hype; short declarative sentences; name tradeoffs.
**Personality:** deliberate, loyal, sharp.

## Proof Points
**Metrics:** 847 tests passing, 6 skipped, in the repo suite (run 2026-12-14); MCP protocol revision 2026-07-28 supported back to 2024-11-05.
**Customers:** none public yet.
**Testimonials:** none yet -- do not invent them.
**Value themes:**
| Theme | Proof |
|-------|-------|
| Works with your tools | runs the labs' real CLIs |
| Your data stays yours | air-gap deploy, local storage, E2EE gateway |
| One workstation | single daemon, multi-machine, MCP both directions |

## Goals
**Business goal:** establish JEBAT as the default self-hosted agent workstation for technical teams.
**Conversion action:** install and run it (`jebat repl` or `jebat-mcp`).
**Current metrics:** not yet instrumented -- the funnel (install clicks -> command copied -> first successful run) is an open decision.

## Changelog
*Newest first. One line per revision: what changed and why.*
- v1 (2026-12-06) -- Initial context, drafted from the repo and the approved one-page position.
