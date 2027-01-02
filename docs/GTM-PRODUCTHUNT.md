# Product Hunt listing: JEBAT v9.4

**Name:** JEBAT

**Tagline:** Self-hosted agent runtime with approval gate & hash-chained ledger

**URL:** https://jebat.online

**Topics:** AI Agents, Developer Tools, Security, Open Source

**Description:**

JEBAT is a self-hosted agent workstation where every tool call is classified before it runs — auto / confirm / dangerous. Risky calls wait for human approval; unattended, they're refused. Every harness run is recorded in a SHA-256 hash-chained ledger you can verify.

Key features:
- Content-based tool-call gating (shell commands classified by content patterns, not tool name)
- Hash-chained audit ledger for harness runs — verify integrity anytime
- MCP server + client with 169 built-in tools
- Allowlist + approval_required for confirm/dangerous tools over MCP
- 7 least-privilege roles (governed autonomy loop / Pencak harness)
- Installable via `npx @nusabyte/jebat` or `pip install jebat-core`
- MIT licence

**Links:**
- Site: https://jebat.online
- GitHub: https://github.com/nusabyte-my/jebat-core
- npm: https://www.npmjs.com/package/@nusabyte/jebat
- MCP server.json: https://github.com/nusabyte-my/jebat-core/blob/main/jebat-npm/server.json

**First comment (launch comment):**

Self-hosted agent runtime with human-in-the-loop by default. Every tool call classified before execution — risky calls wait for a person, unattended they're refused. SHA-256 hash-chained ledger verifies every run.

v9.4 adds 7 Compare & Learn pages: vs Claude Code / Codex CLI / Aider, MCP approval gate, hash-chained audit log, agent approval gate, pentest approval queue.

Try it: `npx @nusabyte/jebat`
