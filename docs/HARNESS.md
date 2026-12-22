# JEBAT HARNESS — the ultra-harness (Pencak)

**The form behind every agent.**

A governed, evidence-led autonomy loop merged into jebat-core. It runs the seven
jurus roles through one loop, talks to the jebat.online MCP tool plane, and
works entirely offline with a local OpenAI-compatible endpoint (Inkling 26B by
default).

Two-process split:
- **Harness** owns agents, evidence, memory, gates. The UI/CLI holds no transports.
- **One event stream** carries everything. Any new event type is a new consumer case.
- **jebat.online MCP** is the tool plane — tier-gated via the bridge (`mcp.py`).
- **Local LLM** is the inference plane — no cloud required.

## Layout

```
jebat/harness/
  __init__.py    version + package contract
  config.py      paths, model, MCP URL (JEBAT_HARNESS_* env, PENCAK_* legacy)
  ledger.py      append-only SHA-256 hash-chained evidence ledger
  bus.py         fan-in event bus -> one SSE stream
  memory.py      L1 pointer index / L2 topics / L3 append log
  llm.py         OpenAI-compatible client with endpoint fallback chain
  mcp.py         jebat.online MCP bridge, safety-tier aware
  roles.py       seven jurus — least-privilege role definitions
  evaluate.py    deterministic + LLM gate evaluation
  engine.py      the loop: plan -> dispatch -> execute -> gate -> record -> iterate
  server.py      local HTTP control surface (127.0.0.1 default) + WebUI
  web/           WebUI assets
  __main__.py    CLI entrypoint (python -m jebat.harness == legacy pencak)
jebat/tools/harness_tools.py   TOOL_REGISTRY tools (MCP + CLI + REPL)
jebat_cli_new/harness_command.py  `jebat harness` subcommand
solutions/harness-mission/        Agentix solution wrapper
```

## The seven jurus

| Jurus | Role | Job | Writes |
|---|---|---|---|
| Panglima | commander | plan → dispatch → decide | no |
| Pawang | scout | recon, read-only | no |
| Hulubalang | executor | act in sandbox | yes |
| Hakim | judge | evaluate gates | no |
| Bendahara | treasurer | evidence ledger | ledger only |
| Jurutulis | scribe | final report | report dir |
| Mimpi | dreamer | idle consolidation | L2 memory |

Roles carry least-privilege tool allowlists in `roles.py`. The commander never
executes. Recon never writes. The judge never acts.

## The loop

```
mission.md + eval_criteria.json
        |
   1. PLAN       Panglima decomposes into numbered tasks (never executes)
        |
   2. EXECUTE    Pawang (recon) then Hulubalang (act), mission travels with plan
        |
   3. GATE       Hakim evaluates every gate deterministically (contains / regex /
                not_contains / llm judge)
        |
   4. RECORD     Bendahara writes evidence records with input/output hashes
        |
   5. PROMOTE    memory to L2/L1 ONLY after gates pass
        |
   6. ITERATE    failure increments circuit; N failures opens breaker
        |
   7. REPORT     Jurutulis writes reports/<run-id>.md
        |
   8. DREAM      Mimpi consolidates lessons on success
```

Every tool call flows through the MCP bridge with its safety tier checked.

## Surfaces (one registry, everywhere)

The harness tools register in the shared `TOOL_REGISTRY`
(`jebat/tools/harness_tools.py`), so every consumer gets the same surface:

| Surface | How |
|---|---|
| MCP server | `jebat mcp serve` / `python ./jebat-mcp` → `harness_run` (confirm-gated), `harness_status`, `harness_verify`, `harness_trace`, `harness_mcp` |
| CLI | `jebat harness <status|run|verify|trace|mcp|init|stream|serve>` |
| REPL | `/harness status` (alias `/pencak`) |
| Python | `python -m jebat.harness <command>` |
| Agentix | `solutions/harness-mission` |
| Web | `jebat.harness serve` → `127.0.0.1:8765` (SSE + control endpoints) |

## Quick start

```bash
jebat harness init                      # workspace + mission + criteria
jebat harness mcp                       # probe jebat.online MCP (tools + tiers)
jebat harness run --task "..." --iterations 2
jebat harness verify                    # walk the hash chain
jebat harness trace --id <run-id>       # evidence lineage
jebat harness serve                     # local HTTP + SSE control surface
```

## Configuration

Workspace default: `~/nusabyte/pencak-workspace/` (one mission per workspace).

`eval_criteria.json`:
```json
{
  "gates": [
    {"name": "has_ball",  "type": "contains",     "value": "ball"},
    {"name": "has_answer","type": "regex",        "pattern": "0\\.05|five cents"},
    {"name": "no_caveat", "type": "not_contains", "value": "I cannot"},
    {"name": "quality",   "type": "llm",          "description": "Is the answer justified?"}
  ],
  "max_retries": 2,
  "circuit_breaker": 3
}
```

Structured gates judge evidence instead of prose. They need findings, either
inline as a list or fetched once per run from a pentest tool via
`findings_source`:

```json
{
  "findings_source": {"tool": "pentest_git_secrets", "args": {"path": "."}},
  "gates": [
    {"name": "no_high",    "type": "findings_max_severity", "severity": "high"},
    {"name": "no_shell",   "type": "findings_absent", "field": "rule", "pattern": "B6*"},
    {"name": "scanned",    "type": "findings_min_count", "count": 1}
  ]
}
```

A structured gate with no findings supplied **fails**: absence of evidence is
never a pass. A failed fetch (missing scope, crash, tool error) is recorded as
a `findings.load` ledger row and reported in the gate reason, so a green run
is always backed by evidence that was actually read.

Environment:
```
JEBAT_HARNESS_WORKSPACE   workspace root      (legacy: PENCAK_WORKSPACE)
JEBAT_HARNESS_MODEL       model id            (legacy: PENCAK_MODEL)
JEBAT_HARNESS_LLM_BASE    OpenAI-compatible endpoint (default http://127.0.0.1:11434/v1)
JEBAT_MCP_URL             jebat.online MCP    (default https://mcp.jebat.online/mcp)
JEBAT_API_KEY             jebat.online MCP key
PENCAK_API_KEY            local LLM server key
```

## Governance model

Learned from Ruflo + NemoClaw and enforced in code:

- `registered / configured / reachable / healthy / authorized` stay separate facts.
- Tools declare `default / confirm / dangerous`; the bridge enforces the tier.
- No agent self-promotes permissions, network, secrets, spend, or release.
- Gates are machine-verifiable; memory promotes **only** after gates pass.
- Evidence ledger is append-only and hash-chained; `harness_verify` walks it.
- Circuit breaker opens after N consecutive gate failures (per-run state).

## Known constraints

- Cloudflare protects `mcp.jebat.online` and rejects the default Python UA;
  the bridge sends a browser UA (`mcp.py`). Keep it.
- Local Inkling is ~10 tok/s; a full 7-role run takes ~2–3 minutes. Use a
  fast small model for drafting when latency matters.
- The LLM gate judge needs parseable JSON; prefer deterministic gate types
  for hard checks.
- Sub-agent context is bounded to 2500 chars (`engine._role`). Raise for long tasks.
- `server.py` binds 127.0.0.1 only. Never expose it unauthenticated on a public
  interface (ARTEX lesson: this exact architecture is dual-use).
