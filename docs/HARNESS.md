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

## Pentest safety primitives

The pentest tools (`jebat/features/pentest/pentest_tools.py`) are gated by a
signed scope before they touch the network, and every active action records
what it did. The pieces:

| Primitive | Where | What it does |
|---|---|---|
| Signed scope | `jebat/features/security/scope.py` | `require_scope(target, method)` is the one gate every active tool calls. Deny by default; a target without a scope is refused, never scanned. |
| Safety tiers | `jebat/tools/__init__.py` | `auto` / `confirm` / `dangerous` on each tool. |
| Sandbox per task | `jebat/features/pentest/sandbox.py`, `container.py` | bubblewrap wrapper (read-only system dirs, tmpfs `/tmp`, writable cwd, `$HOME` hidden, network only when allowed) or, with `JEBAT_PENTEST_SANDBOX=container`, a disposable container (`podman`/`docker`): read-only root, all caps dropped, no-new-privileges, pid/memory/cpu limits, workspace mounted writable, network `none` unless the task needs egress (then the proxy env is injected; `JEBAT_PENTEST_IMAGE` picks the image). `_run_tool` applies it by tool class (`_SANDBOXED_TOOLS` for local file analyzers, never for network scanners); probe subprocesses from `cybersec` go through `sandbox.probe_command` (`JEBAT_PENTEST_SANDBOX` unset/`off` = unchanged, `on` = bwrap when available, `required` = fail closed when bwrap is missing, `container` = container). |
| Traffic recording | `jebat/features/pentest/traffic_record.py`, `mitm.py` | `RecordingProxy` (plain HTTP forward proxy → JSONL), `record_requests` (direct), and `MitmProxy`: CONNECT + on-the-fly TLS interception with a local CA (`~/.jebat/pentest/ca/ca.pem`, key 0600, per-host certs cached), optional CONNECT allowlist, same JSONL shape. `pentest_traffic_proxy` starts/stops it for browser capture (trust the CA, set the browser or `http(s)_proxy`). `Authorization`/`Cookie`/API-key headers are redacted before they hit disk. `pentest_scan` / `pentest_web_probe` take `record_traffic=True` to store one replayable exchange per run. |
| Replay retest | `pentest_retest(..., traffic_log=...)` | Replays recorded requests instead of re-scanning: identical response → `still_open`, different response → `fixed` with evidence, no recording → `unverified` (never "fixed"). Full re-scan mode is unchanged when `traffic_log` is omitted. |
| Coverage graph | `jebat/features/pentest/coverage.py`, `pentest_coverage` | SQLite graph per target: assets, layers tested per asset (`dns/port/web/tls`), findings per asset, untested layers per asset, `resolved_at` lifecycle. `pentest_retest(..., db=...)` resolves fixed findings and re-sees still-open ones (re-seeing reopens a resolved finding). |
| Evidence ledger | `jebat/features/pentest/evidence.py`, `pentest_runs(action="verify")` | Pentest findings, retest verdicts and autonomous intent outcomes are bound into the harness's append-only SHA-256 hash-chained ledger (`<root>/state/ledger.ndjson`, root = `JEBAT_EVIDENCE_DIR` or `<data>/pentest/evidence`). Each entry carries the finding fingerprint and hashed input/output; verify walks the chain and reports where it broke. |
| Coverage gates | `jebat/harness/evaluate.py` | `coverage_min_assets`, `coverage_untested_layers` gate kinds. They read the target's graph and fail when nothing is recorded (absence of evidence never passes). |
| Approval queue | `jebat/features/pentest/approvals.py`, `pentest_approvals`, HTTP `/api/pentest/approvals` | JSONL queue of held actions: request, list pending, approve/deny by id. The MCP bridge enqueues confirm-tier `pentest_*` calls (deduped, `approval_id` in the response). Visible in the web UI ("Approvals" panel). |

Default locations: coverage DB `~/.jebat/coverage/<target>.sqlite`, traffic log
`~/.jebat/traffic/<target>.jsonl`, approval queue `~/.jebat/pentest-approvals.jsonl`
(or `<workspace>/state/pentest-approvals.jsonl` in the harness). Overridable via
`JEBAT_DATA_DIR`, `JEBAT_PENTEST_APPROVALS`.

## Autonomous pentest loop

`pentest_autonomous` (tool) / `jebat.features.pentest.autonomy.run_autonomous` runs the
closed loop `plan → policy → execute → write back → repeat`:

| Piece | File | What it does |
|---|---|---|
| Run state | `jebat/features/pentest/run_state.py` | One JSON per run under `~/.jebat/pentest/runs/<id>.json` (or `JEBAT_PENTEST_RUNS`): budgets, counters, held approvals, intent history. `pentest_runs` lists/shows runs. |
| Planner | `autonomy.PentestPlanner` | Reads the coverage graph: untested target layers (`dns`, `port`, `web`, `tls`) first, then untested layers per discovered asset (assets with findings first, capped at 10 assets), then open findings worst-severity first. Drops a key after `repeat_limit` attempts. |
| Worker | `autonomy.IntentWorker` | Layer probes through `jebat.features.cybersec` (`dns_recon`, `nmap_scan`, `http_header_audit`, `ssl_check`), normalized into findings and written to the coverage graph; web probes also record traffic when a traffic log is set. Retest intents replay the recorded request and resolve (changed response) or re-see (same response) the finding. |
| Policy | `jebat/features/pentest/policy.py` | Deterministic rules: deny → allow → confirm, first match wins; optional LLM judge (`judge=True`) only when no rule matches; `turbo=True` turns confirm into allow inside the signed scope while deny rules still win. Every decision names `decided_by` (`rule`, `model`, `system`, `turbo`, `human`). |
| Approvals | `approvals.py` | A confirm decision is queued (deduped) and the loop stops as `waiting_approval`. Once a person approves in the queue (tool, HTTP API, or web UI), calling `pentest_autonomous(run_id=...)` continues, executing the approved intent with `decided_by: human`. |
| Budgets / anti-loop | `run_state.PentestRun` | `max_rounds`, `max_intents`, `token_budget`, `deadline_seconds`, `repeat_limit`; a run stops as `done` (nothing left), `budget`, `stalled` (no new evidence for `repeat_limit` rounds), or `waiting_approval`. Executed intents are also bound into the evidence ledger when `evidence_dir` is set. |
| Resume | `run_autonomous(run_id=...)` | Each call grants one more `max_rounds` / `max_intents` / `token_budget` on the stored run; `dry_run=True` shows the next planned intents without touching the target. |
| Periodic runs | `jebat/features/pentest/scheduler.py`, `pentest_schedule`, `pentest_schedule_run` | A schedule is one JSON file under `~/.jebat/pentest/schedules` (`JEBAT_PENTEST_SCHEDULES`): target, interval (min 30s), per-tick budgets, turbo/judge, and the run it continues. `pentest_schedule` creates/lists/shows/pauses/resumes/deletes and stops background tasks; `pentest_schedule_run(action="tick")` runs one cycle now (cron-friendly, scope-gated), `action="start"` runs due schedules in-process (dies with the process). A tick that ends `done` clears the run id: the next tick starts fresh while the coverage graph keeps everything learned. |
| Web API + UI | `jebat/harness/server.py`, `jebat/harness/web/` | `GET /api/pentest/approvals`, `POST /api/pentest/approvals/decide`, `GET /api/pentest/runs[?id=]`, `GET /api/pentest/schedules`, `POST /api/pentest/schedules` (`pause` / `resume` / `delete`). The web UI "Approvals" panel answers held actions; the "Pentest" panel lists schedules (pause/resume/delete) and recent runs, refreshed every 30s while the tab is visible. |

Example:

```bash
# plan only
jebat tool call pentest_autonomous --args '{"target": "example.com", "dry_run": true}'
# run, holding confirm-tier intents for approval
jebat tool call pentest_autonomous --args '{"target": "example.com", "max_rounds": 3}'
# continue after approvals / with turbo inside the signed scope
jebat tool call pentest_autonomous --args '{"target": "example.com", "run_id": "<id>", "turbo": true}'
# inspect
jebat tool call pentest_runs --args '{"action": "list"}'
```

Periodic operation (durable form is cron calling one tick):

```bash
jebat tool call pentest_schedule --args '{"action": "create", "target": "example.com", "interval_seconds": 3600, "turbo": true}'
# then, every 15 minutes (or whenever), run whatever is due:
jebat tool call pentest_schedule_run --args '{"action": "tick", "id": "<schedule-id>"}'
# or keep it running inside a long-lived process:
jebat tool call pentest_schedule_run --args '{"action": "start", "id": "<schedule-id>", "poll_seconds": 30}'
jebat tool call pentest_schedule --args '{"action": "tasks"}'
jebat tool call pentest_schedule --args '{"action": "stop", "task_id": "<task-id>"}'
```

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
