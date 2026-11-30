# JEBAT ULTRA-HARNESS — Research, REA Teardown & Ideation
Generated on this workstation. Sources: 15 shallow-cloned repos in
`~/nusabyte/Jebat-harness/repos/`, REA 6.1.0 static analysis, web research.
Scrap inventories: `~/nusabyte/Jebat-harness/scraps/*.json`
REA digests: `~/nusabyte/Jebat-harness/digests/*.md`

## 1. REA TEARDOWN — what was actually analyzed

REA `analyze_javascript_application` parsed OpenMausBot:
- 8,573 relevant files, 107.9 MB text, 8,395 JS files parsed
- 12,571,976 AST nodes visited, 177,483 findings, 159 modules, 4 parse failures
- 21 browser windows, 67 explicit web preferences, 4 preload entrypoints
- IPC: 580 operations, 322 literal channels, 288 renderer transmissions,
  258 main handlers, 194 paired renderer transmissions, 64 sender-validation observations
- Coverage complete, not truncated. This is the reference implementation for
  "harness owns agents, UI holds no transports."

REA `decompile`/`inspect` is native-binary oriented; raw .ts files are not a
supported open_binary target. The JS application analyzer is the correct REA
tool for these repos; its full graph is large (8-10 MB filtered digest, ~890 MB
with retained sources) so digests were filtered to statistics/summary/fingerprints.

Structural scrap inventory per repo (files, bytes, key files, manifests) was
written for all 15 targets; see scraps/*.json. Highlights:
- openclaw: 61,696 files / 548 MB / 53,258 .ts — the largest
- deepseek-harness: 21,000 files / 135 MB / 6,881 .ts
- ruflo: 8,283 files / 82 MB / 4,426 code files
- openmausbot: 8,834 files / 106 MB / 6,837 .ts
- nemoclaw: 6,181 files / 70 MB
- pentest-harness: 5,040 files / 35 MB / 2,448 .ts
- decepticon: 2,456 files / 16 MB / 943 .py
- pentagi: 1,527 files / 19 MB / 761 .go
- openmanus: 130 files / 0.8 MB / 90 .py
- pentestagent: 137 files / 1 MB / 114 .py
- pentestgpt: 145 files / 0.8 MB / 82 .py
- openharness: 24 files / 0.2 MB / 10 .py (dense, high-leverage)
- dsh-purge: 91 files / 2.6 MB / redteam skill pack

## 2. WHAT EACH PROJECT ACTUALLY IS

### Harness / orchestration layer
- **OpenMausBot** (milind-soni): open Grok Bot alternative. Two processes:
  React app on 5199 + harness server on 127.0.0.1:8799. App sends typed HTTP
  commands, folds ONE SSE event stream. Harness owns every agent process,
  normalizes Claude/Codex/Grok CLI protocols into one canonical event stream
  (NDJSON per thread). Drivers in server/drivers/, registry+event bus in
  server/harness/, permission broker, voice (ElevenLabs/Fish/Grok/local
  Chatterbox), Electron desktop shells. UNKNOWN drivers degrade to
  "unavailable", never crash the fleet. THE reference for our topology.
- **Ruflo** (ruvnet): "agent meta-harness for Claude Code and Codex." 98 agents,
  60+ commands, 30 skills, MCP server, hooks, daemon, TUI console. Key packages:
  @claude-flow/cli (26 cmds), /codex (dual-mode), /guidance (governance control
  plane), /hooks (17 hooks + 12 workers), /memory (AgentDB + HNSW search),
  /security (input validation, CVE remediation). Loop: recall → inspect → route
  → plan → execute → test → validate → benchmark → optimize → receipt →
  handoff → authorized publish. HARD RULE from its CLAUDE.md: never two writers
  in one worktree; isolated worktrees + explicit file ownership; lease = claim,
  not authority; Darwin/Flywheel/MetaHarness/neural systems may propose but
  cannot self-promote tools/network/secrets/spend/concurrency/release. This is
  exactly the governance model an ultra-harness needs.
- **OpenClaw** (openclaw/openclaw): 395k+ stars. One Gateway, any OS, 20+ chat
  channels, native mobile apps, models and harnesses are SWAPPABLE PLUGINS,
  state/credentials on your hardware. Skills system, worktree profiles,
  extensions. The distribution/UX reference.
- **NemoClaw** (NVIDIA): security SHELL around OpenClaw/Hermes/Deep Agents.
  OpenShell sandbox, managed inference, network policy with operator approval,
  egress control, capability drops, process limits, state persistence.
  nemoclaw-stack adds a syscall-policy mediator daemon with TAINT ANALYSIS:
  detects the lethal trifecta (private data + untrusted content + external
  comms) and 8 scrubber types break taint chains on IPC. THE security reference.
- **OpenHarness** (thu-nmrc): 24/7 autonomy for OpenClaw. 10 components:
  machine-verifiable contracts (mission.md, eval_criteria.md), knowledge as
  system of record (playbook.md), senses/effectors via harness_boot.py,
  three-layer self-healing memory (L1 heartbeat.md <2KB pointer index always in
  context, L2 knowledge/*.md on demand, L3 append-only execution_stream.log
  grep-only), EXTERNAL validation loop harness_eval.py (only update L1 pointers
  after eval confirms success), entropy control harness_cleanup.py, circuit
  breaker after N failures, KAIROS dream-mode consolidation during idle,
  multi-agent coordination via filesystem IPC. THE autonomy/reliability reference.
- **hermes** (this system): tool-using agent with terminal/browser/delegation/
  cron/MCP/skills, personality system, gateway, memory. Already the substrate.

### Model-provider / bot frontends
- **Muse / Muse Spark** (Meta): computer-use model; official cookbook builds an
  autonomous GitHub bot on Meta Model API + OpenCode. Declarative agents in
  `.opencode/agent/<name>.md` with YAML frontmatter (model, tools, permissions),
  body = system prompt. Roles: triage (read-only), qa (subagent, no writes),
  review (read-only git/gh), rfc (subagent), bugfix (writes, pytest, gh pr
  create — NOT merge), stale (weekly), repo-agent (primary, delegates only).
  Runs in GitHub Actions against your own repo, no third-party sees code.
  Mini-Muse: ~1,600 lines plain Python, no LangChain, explicit human approval
  enforced by code, MAX_STEPS=8.
- **muse-agent** (raghavkhandal72-coder): 15 engines — CuaAgent, ReaBinary
  (integrated REA toolchain), AndroidBridge (Termux + ADB), SwarmMesh (11
  topologies: CrewAI/LangGraph/AutoGen), LocalVault (AES-256-GCM), OllamaLocal,
  VoiceWake, ConnectHub (17 connectors), BrowserEye, MemoryCore (SQLite +
  embeddings), TunnelZero (ngrok/Cloudflare), CliRunner, VisionEye, DevCoder,
  DockerStack (Xvfb). Port 8765 companion bridge.
- **Grok Build** (x.ai): terminal coding agent, ACP support, headless -p mode,
  subagents in own worktrees, plugins/skills/MCP/AGENTS.md. Grok Bot proper:
  persistent per-bot desktop, shared filesystem, Temporal for durable harness,
  vision reads screen, DOM reads pages, human takeover when stuck. OpenMausBot
  is the open reconstruction of this.

### Pentest / cybersecurity harnesses
- **DeepSeek Harness** (`deepseek-ai/deepseek-harness`): "everything is a
  plugin." Built on Cordis microkernel; sessions, tools, LLM, sandbox, skills
  are independent capabilities composed like blocks. `dsh web` and desktop EXE.
- **dsh-purge** (mirror): red-team plugin. `presets/redteam/agent.cordis.yml`
  mounts a commander persona that ONLY plans, dispatches via native `subagent`
  tool, analyzes reports, decides next task — it never scans/exploits itself.
  Skills: fofa-recon, nuclei-scan, dir-bruteforce, credential-attack,
  lateral-movement, chisel-tunnel, frp-tunnel, fscan-intranet, browser-automation,
  asset-correlation. Isolated realms per preset; host owns registries, sandbox,
  approval stack, persistence, model route. Explicit guidance: run in a
  dedicated Kali VM, not the daily driver.
- **PentestAgent** (GH05TCREW): 114 .py. Modes: /assist single-shot, /agent
  autonomous single task, /crew multi-agent orchestrator+workers, /interact.
  Black-box, bug bounty, red-team.
- **PentestGPT** (GreyDGL, USENIX Security 2024): staged pipeline recon →
  exploit → walkthrough (CTF) or asset discovery → vuln ID → report (pentest).
  v1.0 drives Claude Code or Codex autonomously.
- **PentAGI** (VXControl, 35k stars): Go backend (761 .go), self-hosted. Team of
  specialized agents: planning, execution, memory, tools, reporting, monitoring.
  20+ tools (nmap, Metasploit, sqlmap) isolated in Docker — never on host.
  One-click model auto-discovery; provider configs for anthropic/bedrock/ollama.
- **Decepticon** (BitterSecurity): autonomous red-team agent. LangGraph + Deep
  Agents harness, LiteLLM routing, Playwright, Caddy/Fluent Bit blue sensor,
  REA/Ghidra optional analysis. XBOW benchmark: 102/104 (98.08%) pass —
  easy 45/45, medium 50/51, hard 7/8. Executes full chains: recon →
  exploitation → privesc → lateral → C2. service-harness.toml has machine-
  verifiable gates (static + behavior + regression with expected_exit).
- **Pentest Harness** (S1N6H): self-hosted dark-first harness for authorized
  pentests/bug bounty/CTF. Multi-provider with auto-discovery, sessions local.
- **ARTEX** (FBI FLASH, important cautionary data): open-source Go multi-agent
  pentest platform weaponized by threat actors; 1,600+ exposed consoles.
  Original repo removed by author Oct 2026 but forks proliferate. Demonstrates
  that this exact architecture is dual-use and that EXPOSURE CONTROL is not
  optional — never ship an unauthenticated web UI to a public interface.

## 3. SYNTHESIS — the ultra-harness design

### Non-negotiable architecture (learned from all of them)
1. **Two-process split** (OpenMausBot): local harness server owns every agent
   process and normalizes protocols; UI sends typed commands and folds ONE SSE
   stream. No client-side transports. Unknown driver = unavailable, not crash.
2. **JEBAT is the orchestrator, not the executor** (dsh-purge commander): plan →
   dispatch via subagent → analyze → decide. The commander never touches a
   raw shell for offensive actions; execution roles do, in isolated scopes.
3. **Governance plane** (Ruflo): separate `registered / configured / reachable /
   healthy / authorized` as facts. Worktree isolation + file ownership leases.
   No self-promotion of tools/network/secrets/spend/concurrency/release.
4. **Sandbox + egress policy** (NemoClaw): OpenShell-style container, capability
   drops, network policy with operator approval, taint analysis for the lethal
   trifecta, 8 scrubbers breaking taint chains on IPC.
5. **Machine-verifiable contracts** (OpenHarness + Decepticon): mission.md,
   eval_criteria.md, gates with expected_exit. External validation loop;
   memory pointers update only AFTER eval passes. Circuit breaker after N fails.
6. **Three-layer memory** (OpenHarness): L1 <2KB always in context, L2 on-demand
   topic files, L3 grep-only append log. KAIROS dream consolidation when idle.
7. **Declarative agents** (Muse cookbook): `.opencode/agent/<name>.md` with
   frontmatter model/tools/permissions, least-privilege bash allowlists,
   explicit "writes? no/yes" per role. bugfix may open PR, never merge.
8. **Local-first inference** (this workstation): llama.cpp ROCm gfx1153 with
   Inkling 2 Mini 26B IQ3_XXS on 127.0.0.1:8082/v1, plus gemma4.c for fast CPU
   small-model work. All CLIs (opencode/omp/hermes/jebat) already registered
   against the shared local endpoint.

### Proposed JEBAT ULTRA stack
- **Core**: jebat.online repo as the base (your code). Harness server in its
  own process, canonical event bus, NDJSON per engagement.
- **Drivers**: jebat CLI (local + remote), Claude/Codex/Grok CLIs, ollama,
  local llama.cpp — one adapter each, degrade cleanly.
- **Web UI**: React/Tailwind shell served locally; typed HTTP commands + SSE;
  no transports in the client. Mirror OpenMausBot's reducer pattern. Bind to
  127.0.0.1 only; put an auth gateway in front for any remote access (ARTEX lesson).
- **Roles** (least privilege): commander (plan/dispatch only), recon (read-only
  tools), exploit (sandboxed, scoped), analyst (evidence/correlation), reporter
  (writes report only), critic (validates gates), dreamer (idle consolidation).
- **Pentest adaptation**: import dsh-purge skill pack structure (redteam skills),
  PentAGI's Docker-isolated tool runners (nmap/msf/sqlmap), PentestGPT's staged
  pipeline, Decepticon's XBOW-style eval gates. Authorized-scope manifest is a
  hard precondition: target, owner, written authorization, window, rules of
  engagement. No target without it.
- **Autonomy loop**: recall → inspect → route → plan → execute → test →
  validate → benchmark → optimize → receipt → handoff. External eval after
  every stage. Circuit breaker on repeated failure. Human approval gate on:
  network egress to new hosts, credential use, exploit execution, any write
  outside the sandbox, publish/deploy.
- **Security**: OpenShell-style sandbox, capability drops, egress allowlist,
  secret vault with redaction, taint tracking on IPC, audit log signed/hashed.
  Web UI local-only by default.

### What is genuinely novel to add (ideation)
1. **Unified evidence ledger**: every tool result becomes an Evidence record with
   source hash and timestamps; REA already uses canonical Evidence — adopt that
   format so RE/Ghidra findings and pentest findings share one ledger.
2. **Cross-harness eval harness**: run the SAME mission across ruflo, OpenHarness,
   Decepticon-style loop, and JEBAT; compare via machine-verifiable gates.
3. **Capability marketplace with leases**: agents request capabilities at runtime;
   governance plane grants time-boxed leases, never permanent authority.
4. **Local-model fallback tier**: when cloud providers are down, drop to Inkling
   (26B) for planning and gemma4.c for fast drafting — already wired.
5. **Dream mode**: idle-time consolidation of engagement logs into L2 knowledge,
   with the strict L1 pointer discipline from OpenHarness.
6. **Kill-switch + circuit breaker**: global halt that terminates all agents and
   revokes leases; triggers on policy violation or N consecutive gate failures.

## 4. STATUS
- 15 repos cloned, 15 scrap JSON inventories written, REA digests generating.
- Web research captured for all named targets + ruflo.
- REA batch: most digests generated; openclaw (61,696 files) exceeded the
  analysis timeout and has a structural fallback digest instead.
- All source is now in `~/nusabyte/Jebat-harness/repos/`.
- No code changed in the jebat.online repo — this is research/ideation only.
