# JEBAT PENCAK — Full Guide
**The form behind every agent.**

A local, governed, evidence-led harness that runs JEBAT roles through one loop,
talks to the jebat.online MCP directly, and works entirely offline with Inkling 26B.

---

## 1. What was built

```
pencak/
  __init__.py    version + package
  config.py      paths, model, MCP URL
  ledger.py      append-only SHA-256 hash-chained evidence ledger
  bus.py         fan-in event bus -> one SSE stream
  memory.py      L1 pointer index / L2 topics / L3 append log
  llm.py         OpenAI-compatible client (local Inkling default)
  mcp.py         jebat.online MCP bridge, safety-tier aware
  roles.py       seven jurus — least-privilege role definitions
  evaluate.py    deterministic + LLM gate evaluation
  engine.py      the loop: plan -> dispatch -> execute -> gate -> record -> iterate
  __main__.py    CLI entrypoint
```

Wrapper: `~/.local/bin/pencak`

---

## 2. The plan (architecture)

Two-process split, learned from OpenMausBot:
- **Harness** owns agents, evidence, memory, gates. The UI/CLI holds no transports.
- **One event stream** carries everything. Any new event type is a new consumer case.
- **jebat.online MCP** is the tool plane — 141 live tools, tier-gated.
- **Local Inkling** is the inference plane — no cloud required.

Governance, learned from Ruflo + NemoClaw:
- `registered / configured / reachable / healthy / authorized` stay separate facts.
- Tools declare AUTO / CONFIRM / DANGEROUS. The bridge enforces the tier.
- No agent self-promotes permissions, network, secrets, spend, or release.

---

## 3. The framework (seven jurus)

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

---

## 4. The workflow (the loop)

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

---

## 5. The iteration model

- `max_iterations` — how many execute→gate cycles.
- `max_retries` — declared in criteria, consumed by the circuit.
- `circuit_breaker` — consecutive failures before the run halts.
- Gate failures are recorded to L3 and shown on the event bus.
- L1 pointers update **only** on a passing verdict. No false learning.

---

## 6. Quick start

```bash
# initialise workspace
pencak init

# check the jebat.online MCP bridge (141 tools)
pencak mcp

# run a mission
pencak run --task "A bat and a ball cost 1.10..." --iterations 2

# verify the hash chain
pencak verify

# inspect one evidence trace
pencak trace --id <evidence-id>

# watch the live event stream
pencak stream --task "..." --iterations 1
```

Workspace: `~/nusabyte/pencak-workspace/`

---

## 7. Configuration

`~/nusabyte/pencak-workspace/mission.md` — one mission per workspace.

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

Environment overrides:
```
PENCAK_WORKSPACE   workspace root
PENCAK_MODEL       model id (default inkling-2-mini)
PENCAK_LLM_BASE    OpenAI-compatible endpoint (default http://127.0.0.1:8082/v1)
PENCAK_API_KEY     local server key
JEBAT_API_KEY      jebat.online MCP key
```

---

## 8. Verified results

- `pencak mcp` → **141 tools**, tiers: default 106 / confirm 31 / dangerous 4.
- Full bat-and-ball mission → **PASS**, all 3 gates green in 1 iteration.
- Report correctly derived x = 0.05 with verification.
- L1 promoted `mission` and `lesson` pointers; L2 files written only on pass.
- Ledger chain: **OK**.
- Event stream emitted all phases: turn.started → agent.thinking → agent.done →
  iteration.started → gate.evaluated → memory.promoted / agent.failed → turn.finished.
- Circuit breaker confirmed firing on gate failure.

---

## 9. Bug fixes (reproduced and verified)

- **No-gate runs falsely FAILED** — `bool(verdicts) and all(...)`; now PASS with a
  `gate.warning` event marking the verdict advisory.
- **`max_iterations=0` crashed** with `UnboundLocalError` on `verdicts`; now clamped to 1.
- **Circuit leaked across runs** on a reused Engine; `self.circuit` now resets per run.
- **Iteration count double-counted** a passing run (`circuit + 1` → 2); now tracks
  `iterations_run` exactly.
- **Iterations contaminated each other** — `results` accumulated, so gates re-judged
  stale text; each iteration now uses `iteration_results`.
- **`trace` without `--id` silently matched nothing** — now errors clearly.
- **`stream` was not live** — drained after the run; now consumes events as they arrive.
- **`_dispatch` used run_id as evidence parent** — lineage broken; now takes a real id.
- **LLM errors had no context** — HTTP/shape errors now raise with endpoint + body.
- **MCP tool errors swallowed** — unknown tools and `tools/list` errors now surface.
- **`emit(type=...)` shadowed the builtin** — renamed to `event_type`.
- **Ledger writes not durable** — `flush()` + `fsync()` added.

## 10. Known constraints

- Cloudflare protects `mcp.jebat.online` and rejects the default Python UA;
  the bridge sends a browser UA (`mcp.py`). Keep it.
- Local Inkling is ~10 tok/s; a full 7-role run takes ~2–3 minutes. Use gemma4.c
  for fast drafting when latency matters.
- The LLM gate judge needs the model to emit parseable JSON. Deterministic gate
  types are preferred for hard checks.
- Sub-agent context is bounded to 2500 chars (`_role`). Raise for long tasks.
- No web UI yet. The event bus is ready — `bus.subscribe()` is the SSE source.

---

## 11. What to add next

1. **FastAPI server** exposing `GET /api/events` (SSE) + `POST /api/run` over the bus.
2. **React shell** — chat, approval queue, evidence ledger, mission contract.
3. **Approval UX** — CONFIRM/DANGER tools gated with a single-key prompt.
4. **Capability leases** — time-boxed tool grants instead of static allowlists.
5. **Engagement replay** — re-run a mission from its evidence against current code.
6. **Session DNA cards** — exportable, signed run summaries.
