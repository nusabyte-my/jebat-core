# dev.to article: Self-hosted AI agent with approval gate

**Title:** Self-hosted AI agent with approval gate — vs Claude Code, Codex CLI, Aider

**Tags:** ai, agents, mcp, selfhosted, security, open-source

**Canonical URL:** https://jebat.online/learn/agent-approval-gate.html

---

JEBAT is a self-hosted agent runtime where every tool call is classified before it runs — **auto**, **confirm**, or **dangerous**. Risky calls wait for human approval; unattended, they're refused. Every harness run is recorded in a SHA-256 hash-chained ledger you can verify.

## What's new in v9.4

Seven Compare & Learn pages targeting long-tail queries where JEBAT wins:

| Page | Target |
|------|--------|
| vs Claude Code | Self-hosted agent alternative with approval gate |
| vs Codex CLI | Your provider, content-based gate, swarm |
| vs Aider | Tool-call gate, evidence ledger, MCP server mode |
| MCP approval gate | How the gate classifies & stops risky calls |
| Hash-chained audit log | Verify, don't trust |
| Agent approval gate | Human-in-the-loop by default |
| Pentest approval queue | Dual-use tools gated by confirm |

## Tech

- MCP server + client (169 tools)
- Allowlist + `approval_required` over MCP
- 7 least-privilege roles (Pencak harness)
- `npx @nusabyte/jebat` or `pip install jebat-core`
- MIT licence

[Read the full agent approval gate page](https://jebat.online/learn/agent-approval-gate.html)

[Visit jebat.online](https://jebat.online)
