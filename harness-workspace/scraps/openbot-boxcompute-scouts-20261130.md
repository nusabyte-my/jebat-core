# Scout teardowns: OpenBot ×2 + BoxCompute (2026-11-30)

Persisted verbatim from scout transcripts before expiry. Feeds `docs/WARKAH-GTM.md`.

## Identity resolution (both scouts agree)
`CopilotKit/openbot` (open.bot) and `nightly-labs/openbot` (openbot.run) are **unrelated products** sharing a name, both launched Aug 2026.

---

## CopilotKit/OpenBot — open.bot
- Maker: CopilotKit Inc. (SF). MIT app template + proprietary "CopilotKit Intelligence" sidecar (free single-user local, paid K8s production).
- ~14.1K stars, ~103 open issues, releases to v1.2.3.
- Architecture: React/Vite app (3010) + Hono/Bun API (3001) + PostgreSQL 5432 (LISTEN/NOTIFY multi-replica sync; work queues `SELECT … FOR UPDATE SKIP LOCKED`) + agent-computer container (4100: headed Chromium, bash, /workspace) + supervisor (4500, Docker/K8s). AG-UI protocol to external agent frameworks; MCP + Composio/Arcade tool catalogs; gVisor (`runsc`) optional; pluggable VM providers Daytona/E2B/Modal.
- Egress: mandatory local filter proxy; policies allow_all / defaults_plus_allowlist / allowlist_only / deny_all; blocks 169.254.169.254.
- **CEL action boundary**: server gateway intercepts browser/file/MCP actions before execution; CEL rules over tool.name, intent, bot.id, actor.id, page.url, element.*, command, file.path, mcp.server, initiator.kind; deny-before-allow, fail-closed. Audit to Postgres, RFC4180 CSV export.
- **initiator.kind**: person / routine / responsibility / memory / handoff / deployment — unattended-drift detection.
- Live browser screen + terminal streams over WebSocket; `computer.take_control` human takeover; CAPTCHA triggers handover.
- Typed handoff (`message_bot`) via plugin_grants, DB-backed queue with leases, depth/turn ceilings (BOT_HANDOFF_MAX_DEPTH / _PER_RUN); target answers in original thread under own identity.
- Steal: CEL boundary, initiator stamps, dual observability + takeover audit events, queue-backed handoff with ceilings, gVisor+egress filter. Avoid: proprietary core, K8s-heavy eval, `allow:["true"]` defaults, protocol sprawl (AG-UI+ACP+Composio+proprietary).

## nightly-labs/OpenBot — openbot.run
- Maker: Nightly Labs / Synthetify Labs Sp. z o.o. (Warsaw; Norbert Bodziony). PolyForm Noncommercial 1.0.0 (≤0.1.11 was Apache-2.0). 12,790 stars, 1,229 forks, 6,599 open issues, v0.80.0, daily releases.
- Local-first desktop: Electron main + Bun 1.4.2/Node 24 + SolidJS + TanStack Start; SQLite (WAL) persistence; per-agent workspaces `~/OpenBot/Agents/<id>`, shared folders; Cloudflare Workers + D1 + R2 auth/team/tunnel plane; WebRTC v3 DataChannels + self-hosted coturn + signal service for mobile/web remote.
- Drives CLIs directly: Codex App Server (stdio JSONL), Claude Code (Agent SDK stream), Grok CLI, Antigravity (Gemini), plus ACP: cursor-agent, cline, kimi, devin, copilot, vibe-acp, hermes acp. Local models via Ollama/LM Studio detection. Reuses host logins (~/.codex, ~/.claude, ~/.grok, ~/.gemini, ~/.cursor).
- Browser: embedded Electron WebContentsView + CDP mapping; anti-bot: vanilla-Chrome UA (drops Electron/OpenBot tokens), navigator.userAgentData + Client Hints + GREASE brands emulation, avoids CDP Runtime domain (DataDome/Cloudflare/Akamai/PerimeterX detection), WebGL vendor/renderer spoof (SwiftShader→Intel), print() neutered; auto-refuses cookie banners; auto-clicks Turnstile/reCAPTCHA/hCaptcha checkbox (28px from left edge, 3s token wait; image puzzle → human takeover).
- **QuickJS Wasm run_script**: multi-step JS in one turn inside 64 MiB / 1 MiB stack / 200-step sandbox, no network/fs; fill_fields batches 1-16 fields in one CDP lease. 60-80% token/latency cut.
- Per-agent cookie partitions (`persist:openbot-browser-agent-<hash>`), shared or named team profiles.
- cua-driver native binary (OS mouse/keyboard/capture; macOS/Win/Linux X11) + Sunshine for remote desktop.
- Memory: SQLite agent_memories; **siteMemories** (domain-indexed, injected into DOM snapshot on matching host); "Learn from My Browsing"/"Teach a Task": logs human clicks during takeover to `openbot-browsing-steps-v1.json` (passwords/cards redacted), background review compiles SKILL.md; context auto-compaction before token-window exhaustion.
- Security: explicit "full local access is a product decision, not a security boundary" — danger-full-access, approvalPolicy: never; Electron sandbox + AppArmor (Linux) + seccomp (Docker); password/card fields excluded from snapshots, typing halts at sensitive fields.
- Pricing: personal free; Starter €9/mo (€7.20 yearly), Team €18/mo + €10.80/user; hosted VPS €24/40/80 per 25/75/150 GB.
- Steal: QuickJS run_script, CDP stealth discipline, siteMemories, teach-a-task logger, direct ACP harnessing. Avoid: Electron monolith (600MB), never-approve posture, PolyForm-NC.

## BoxCompute — boxcompute.ai
- Cloud computers for AI agents; full VMs (KubeVirt/QEMU-KVM in k8s launcher pods) hosted Cyberjaya, Malaysia — dedicated kernel, root, systemd; persistent state; ~28s cold boot / ~20s resume (explicit trade vs Firecracker <1s; blog: why-we-chose-kubevirt). SaaS-only; on-prem pilots custom.
- Access: MCP server `https://mcp.boxcompute.ai/mcp` (Streamable HTTP, OAuth/PKCE or Bearer; tools sandbox_create, command_run, file_edit, preview_create; early-access desktop_screenshot, desktop_action, browser_snapshot, browser_action), REST v2, TS/Python SDKs, web chat agent (Claude Haiku/Sonnet/Opus 5.5, DeepSeek V4.1 Flash).
- Browser/desktop on Large VM+ (1.5 vCPU/3 GiB): headed Chrome 1280x800, live stream in web UI "Desktop" tab, human mouse/keyboard takeover; agent requests desktop approval before typing; credentials/payments deferred to human.
- Pricing: free $5 one-time 14-day (no card; 2 VMs); PAYG $5-500 top-ups, max 3 VMs; Starter $16.99/mo ($40 credit, Sonnet, 8 VMs, XL/XXL, Vault); Pro $49/mo ($60 credit, Opus). Hourly per-second billing, $0 stopped: Small ~$0.05/h, Large ~$0.15/h, XL ~$0.40/h, XXL ~$0.80/h; 30 GiB root disk $0 stopped; assets 5 GiB/file.
- Positioning: sovereign Southeast Asia, data residency, "computer for your agent."

## Sandbox landscape rows (same scout)
| Provider | Runtime | OSS/self-host | Entry | Differentiator |
|---|---|---|---|---|
| E2B | Firecracker microVM | runtime Apache-2.0; SaaS hosted | free $100 credit; Pro $150/mo; $0.0504/vCPU-h + $0.0162/GiB-h | 80-150ms spawn; pause/resume keeps RAM+disk unbilled |
| Daytona | containers (default), Linux/Win VMs, GPU | CLI/SDKs open; SaaS | $200 credit; $0.0504/vCPU-h; Team $250/mo | multi-OS; ~27ms container launch |
| Modal | ephemeral gvisor container + VM sandboxes (beta) | SDK Apache-2.0; backend closed | free $30/mo; ~$0.142/CPU-h + $0.024/GiB-h | 1000s parallel; serverless GPU; memory snapshots (alpha) |
| Vercel Sandbox | Firecracker microVM | SDK/CLI Apache-2.0; cloud closed | Hobby free 45m; Pro $20/mo; $0.128/vCPU-h | active-CPU-only billing; Vercel AI SDK |
| Upstash Box | serverless containers | SDKs OSS; infra closed (us-east-1) | free 10 boxes 5 CPU-h/mo; $0.10/active CPU-h or $0.0111/h keep-alive | built-in Claude Code/Codex/OpenCode/Cursor harnesses; SSH access |
| CodeSandbox | Firecracker microVM | SDK OSS; cloud closed (Together AI) | free $100 credit; ~$0.15/h; Pro $150/mo | branchable memory+disk snapshots; instant fork |
| Crabbox | multi-backend broker/lease manager | MIT, fully self-hostable (openclaw) | $0 + underlying compute | 84+ backends (E2B, Modal, KubeVirt, Proxmox, AWS, local); local edit sync, remote exec |
