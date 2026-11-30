# JEBAT PENCAK — Pair Guide

One front door for skills and the jebat.online MCP across every CLI on this box.

## The problem it solves

Skills were scattered: 153 in jebat, 142 in opencode (via a symlink to omp),
59 in hermes, plus codex/kilocode dirs. No single search, no single invoke path,
no visibility into the live MCP catalog. `pair` fixes all three.

## Commands

```
pair status                  # all skill dirs, active CLI, MCP key state
pair skills [query]          # search 354 skills across every CLI
pair call <name> "<prompt>"  # invoke a skill in the active CLI
pair cli <name>              # jebat|hermes|omp|opencode|kilocode|codex
pair mcp                     # test jebat.online MCP, save tool catalog
```

## Pairing a skill into any CLI

```
pair cli opencode            # switch the active CLI
pair skills pentest          # find a skill by name
pair call pentest "test ..." # run it there
```

Set it back with `pair cli jebat`.

## Local model pairing

```
PENCAK_PROVIDER=local pair call cybersecurity "..."
```

This pins the call to Inkling 2 Mini 26B on `127.0.0.1:8082` (the provider
registered in jebat/omp/hermes/opencode). Without the env var, the active
CLI's default provider is used. `PENCAK_MODEL` overrides the model id.

## jebat.online MCP bridge

`pair mcp` calls `tools/list` at `https://mcp.jebat.online/mcp` with
`JEBAT_API_KEY` and writes the catalog to `~/.jebat/pencak/mcp-tools.json`.

Live result: **141 tools** — tiers: 106 default, 31 confirm, 4 dangerous.
Includes the full pentest suite (`pentest_scan`, `pentest_port_scan`,
`pentest_subdomain_enum`, `pentest_dns_recon`, `pentest_header_check`,
`pentest_ssl_check`, `pentest_cve_search`), wiki/memory/learning, browser,
terminal, cron, ghost, agentix, fleet, design, and marketing tools.

Already registered in:
- `~/.jebat/config.yaml` → `mcp.jebat.online`
- `~/.hermes/config.yaml` → `jebat-remote`

| CLI | one-shot invocation used by `pair call` |
|---|---|
| jebat | `jebat -p --quiet --banner none` |
| hermes | `hermes -z` |
| omp | `omp -p` |
| opencode | `opencode run --prompt` |
| kilocode | `kilocode run` |
| codex | `codex exec` |

## Notes

- Skill bodies are embedded in the prompt (first 6 KB) so models without tool
  access can still follow the skill — verified with local Inkling.
- The opencode skill dir is a symlink to `~/.omp/agent/skills`; `pair` follows
  it with `find -L` and dedupes.
- `.system` internal skills are excluded.
- Active CLI is stored at `~/.jebat/pencak/cli`.
