# JEBAT ULTRA-HARNESS WORKSPACE

> **Location note (2026-11-30):** the workspace root and the jebat-core repo
> merged — the repo root *is* the workspace parent now. `repos/jebat-core/`
> paths below are historical; the live code is `jebat/harness/` at the repo
> root. This file was reconstructed after a same-name collision during the
> consolidation.

This workspace holds the **research → merge pipeline** for the JEBAT
ultra-harness. The harness itself now lives **in jebat-core**
(`jebat/harness/` + `jebat/tools/harness_tools.py`).

## Layout

| Path | What |
|---|---|
| `../jebat/harness/` | **The live code** (merged into jebat-core). jebat.online IS this repo deployed. |
| `pencak/` | Original standalone harness (frozen source; the live code is `jebat/harness/` in jebat-core). Kept for provenance. |
| `JEBAT-ULTRA-HARNESS-RESEARCH.md` | REA teardown + synthesis of 15 harness repos (openclaw, ruflo, OpenMausBot, NemoClaw, PentAGI, dsh-purge, …) |
| `FULL-GUIDE.md` | Original pencak guide (folded into `docs/HARNESS.md`) |
| `PAIR-GUIDE.md` | Cross-CLI skill/MCP pairing (`pair` command) |
| `repos/` | 15 shallow research clones (openclaw, ruflo, openmausbot, pentagi, …) — local only, gitignored |
| `digests/`, `scraps/` | REA analysis digests + structural JSON inventories |
| `logs/`, `../memory/` | Workspace-local runtime logs + memory |

## After the merge — how to use the harness

```bash
jebat harness status                     # ledger, gates, workspace
jebat harness run --task "..."           # the governed loop
jebat harness verify                     # evidence hash chain
/harness status                          # inside jebat REPL
# MCP clients get: harness_run, harness_status, harness_verify,
#                   harness_trace, harness_mcp
```

## Cross-CLI wiring (hermes + opencode)

The harness is reachable from every CLI on this box:

| CLI | Path to the harness |
|---|---|
| jebat / omp | `jebat harness ...`, REPL `/harness`, MCP server tools |
| opencode | `jebat-remote` MCP (149 tools incl. 5 harness tools) + `jebat-harness` agent (`opencode run --agent jebat-harness ...`) |
| hermes | `jebat` + `jebat-local` + `jebat-remote` MCP servers; `jebat-harness` skill in `~/.hermes/skills/` |
| any MCP client | `https://mcp.jebat.online/mcp` (harness_run is confirm-gated) |

Skill `jebat-harness` lives in the omp skills root (`~/.omp/agent/skills/`,
symlinked into opencode) and `~/.hermes/skills/` — `pair skills harness`
finds it across CLIs. Verified live 2026-11-29: hermes one-shot
(`tool_search` → `harness_status` → "Ledger 105 entries, chain=OK").

Deploy: push jebat-core `main` → auto-deploy.sh on .65 updates the checkout,
propagates changed files to .206, restarts `jebat-api jebat-mcp jebat-webui`.

See `docs/HARNESS.md` at the repo root for the full guide.
