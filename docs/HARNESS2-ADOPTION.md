# Harness² → JEBAT Adoption Plan

**Date:** 2026-12-01 · **Status:** brainstorm → phased plan (operator review)
**Source:** [google-research/harness2](https://github.com/google-research/harness2) (Apache-2.0, studied not copied — local clone `harness-workspace/repos/harness2/`), paper arXiv:2610.14224

---

## What Harness² is

A **harness** = everything around the model: prompts, guardrails, memory, tool guidance, subagents, skills, scripts, plugins. Harness² optimizes the harness itself with model weights fixed, via two recursions:

- **Task-level (Propose–Probe–Compose):** a harness-editor proposes component edits; candidate harnesses are probed on the SAME task; behavioral **contrast** (no ground truth) picks the winners; a composer merges them.
- **Harnessing-level:** a persistent *improvement harness* (experience library, per domain) carries adopted harness trees + `EXPERIENCE.md` lessons forward to guide future refinement.

Key implementation shapes worth stealing:
- **Component tree as artifact** (`core/tree.py`): c1..c8 components, read/validate/write/diff, *omitted-is-inherited* edit contract.
- **Budget ledger** (`core/ledger.py`): R=4k rollouts, P=3k improvement stages; budget identities are asserted, not hoped.
- **Experience library** (`core/library.py`): per-domain dirs, full harness trees (never summaries) + EXPERIENCE.md; retrieval by construction (domain-scoped).
- **Judge isolation** (`core/judge.py`): method never imports judge; judge failure = None (excluded from denominator), never zero.

## JEBAT's existing bones (idle)

| Harness² concept | JEBAT surface today | Gap |
|---|---|---|
| 8 editable components | `roles.py` (role prompts), `policy.py` (guardrails), `memory.py` L1–L3, `eval_criteria.json` (gates), skills tree, MCP tool plane | Components exist but are STATIC — never edited by the loop |
| Experience library | Mimpi dream step promotes lessons to L2 on PASS | Lessons never feed back into harness config |
| Behavioral contrast | Hash-chained ledger records every run's full trace | Ledger is write-only — no contrast reads |
| Budget ledger | Circuit breaker + iteration caps | No *improvement* budget; freeform chat burns full missions |
| Judge isolation | Hakim gates separate from roles | Already aligned |

**The core insight for us: the pencil loop (gates → FAIL → iterate) refines the OUTPUT, never the HARNESS.** Third identical FAIL = wasted iteration; Harness² says edit the harness instead.

## The adoption — "Mimpi²" (4 phases, incremental)

### Phase 1 — budget-aware dispatch + advisory freeform (~1 hr)
- Channel missions get a mission class: freeform chat text → **1 iteration, empty gates, advisory verdict** (no gate-shaped criteria burned on "hey hey" — today's known wart).
- Structured missions carry a token budget; the loop stops burning when the budget is spent, verdict honestly reports `BUDGET`.
- This is the Harness² budget-ledger pattern, minimal cut.

### Phase 2 — Penyerang harness-edit on repeated gate-fail (~1 day)
- New role: **Penyerang (the striker)** — editor, not executor.
- Trigger: same gate FAILs twice in one run. Instead of a third identical iteration, Penyerang proposes a diff to the failing component: gate criteria too strict? role prompt underspecified? tool guidance missing?
- Edit contract: **omitted-is-inherited** (their trick — a proposal emits only what it changes).
- Probe: one more iteration under the edited harness; **contrast-decides** — keep for the remainder of THIS run only; revert after. Zero persistence risk.
- Mechanism is pure `_role()` + a component-patch apply — no new infrastructure.

### Phase 3 — L2 harness library (harnessing-level recursion, ~1 day)
- On PASS-with-harness-edit: Mimpi's existing lesson step extends to write the adopted diff to `memory/L2/harnesses/<domain>/` + EXPERIENCE.md (their exact shape, minus ceremony).
- Next run: engine checks the library first, pre-applies matching refinements for the mission shape.
- Turns our write-only ledger into their R-library; retrieval by construction (domain dirs).

### Phase 4 — MCP efficiency from ledger correlation (~2 days)
- Today: 150 tools, roles guess. Harness²'s tool-guidance component + our ledger = a data answer.
- Log per-run tool-call counts + gate outcomes; correlate; Mimpi promotes "for X-shaped tasks, tools A/B/C decide" into L2.
- Engine then injects a **per-mission tool subset** into role context — the 150-tool context bloat becomes a 6-tool curated surface. Cold-start for MCP solved by measurement, not cataloging.

## Explicitly NOT adopting
- Benchmark sweep machinery (JobBench/LAB adapters) — we're a product, not a paper.
- Node executors / OpenCode-Codex substrate — the pencil engine is ours.
- The full 8-component plugin ceremony — our 6 surfaces cover the ground; add components only when a phase proves the need.

## Sequencing note
Phase 1 fixes a live wart (freeform FAILs on WA+TG today) and is the cheapest Harness² pattern. Phases 2–3 are the real recursion. Phase 4 is the MCP efficiency multiplier the operator asked for. All four are independent commits, each shippable alone.
