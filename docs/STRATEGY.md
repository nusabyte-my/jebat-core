# JEBAT Strategy — Roadmap Session

**Date:** 2026-12-01 · **Status:** operator-facing roadmap, grounded in shipped surfaces
**Companion docs:** `WARKAH-GTM.md` (market thesis) · `HARNESS2-ADOPTION.md` (self-improvement plan)

---

## Ground truth (what is RUNNING today)

- **Mission runner**: pencak engine, 60s missions on NIM (`nemotron-3.5-super-vl`), Groq fallback, 6/6 gates clean
- **Two channels**: WhatsApp (phone-verified round-trip, LID+co-admins) + Telegram (code-verified, awaiting bot token)
- **Governance**: CEL policy at the 150-tool MCP plane, bot-box sandbox, hash-chained ledger with initiator stamps
- **26 agentix specialists** already exist — the pattern for agent-from-template
- **Harness² plan** written (`HARNESS2-ADOPTION.md`) — self-improvement, phased

## The one-line strategy

**JEBAT = a mission runner your business agents *message* (WA/TG), that *proves* every action (ledger), and *improves itself* (Harness²) — on your own infrastructure.**

Three moats stack: receipts (nobody ships a hash-chained evidence ledger), sovereignty (nobody else's cloud), self-improvement (after Phases 2-3).

## 1. Quick wins (this week)

| Win | Impact | Effort | Unblocks |
|---|---|---|---|
| Freeform-advisory verdict (Harness² Phase 1) | kills FAIL-spam for every bot visitor | ~1 hr | landing demo |
| Mission token budgets (same commit) | NIM money discipline | incl. | cost story on landing |
| `jebat warkah status` one-screen | operator dashboard | ~30 min | daily use |
| Telegram live (BotFather token) | second channel proof | 5 min + user | multi-channel claim |
| Pairing cleanup: test states, keys-rotation note | hygiene | 15 min | production posture |

## 2. Ideation as a system — "dream queue"

Don't brainstorm in meetings; make the system propose:
- Nightly Mimpi pass over the day's ledger → harness-improvement *proposals* filed to `memory/L2/harnesses/proposals/` with expected-value scores.
- `jebat warkah proposals` — accept/reject from the terminal or from WhatsApp.
- Accepted proposals auto-apply (Phase 2's Penyerang machinery, pointed at the harness instead of the task).
- **Ideation becomes a workflow**: generate → score → approve → apply → measure. Every idea lands in the ledger with a receipt.

## 3. AGI in context — the honest pitch

Not AGI. The scaffolding AGI needs, running today:

identity (MEMORY/Mimpi, persistent) + self-improvement (Harness²) + evidence (ledger) + governance (policy+bot-box) + channels (WA/TG) + hands (browser/compute).

**Positioning sentence**: "Agents that remember, prove, improve, and answer to you — on your own infrastructure." The comparison table column nobody else can fill: evidence ledger + self-editing harness.

## 4. Business automation — the revenue wedge

The QPOS/ALAND/Erawan pattern you already sell, productized:

- **Routines** (cron-shaped missions): "8am: pull yesterday's sales → write report → WhatsApp the boss." The single most sellable automation in the Malaysian SME market. Effort: ~3 days (cron trigger + mission class + channel fold).
- **Vertical agent templates**: `jebat agent create --template daily-report` — mission class = criteria + gates + tool subset + report shape + channel binding. Erawan reporting agent, ALAND feasibility digest, CetakTshirt lead triage become *templates*; new client = one command. Effort: ~1 week for the first 3.
- **Approval cards in chat**: confirm-tier actions surface as WA/TG interactive buttons instead of silent auto-refuse — turns governance into a felt feature. Effort: ~2 days.

## 5. Automatic agent creation

- **L1 — template spawn** (buildable now): templates are data; agentix specialists (26 already) prove the packaging. `jebat agent create` stamps a template into a workspace, binds a channel, pairs the admin. New client onboarding: minutes.
- **L2 — composer-authored agents** (after Harness² Phases 2-3): "watch my competitor's prices" → the composer assembles roles+gates+tools from the L2 library, *proposes* the agent, the operator approves. Agents that build agents — with the human as the approval gate. This is the Harness² composer pointed at a new task, and the eventual headline demo.

## 6. GTM 90-day — rescheduled around reality

| Weeks | Move | Depends on |
|---|---|---|
| W1-2 | Landing + comparison table (live numbers: 150 tools, 2 channels, 60s missions, ledger chain) + Phase-1 polish | tonight |
| W3-4 | Routines + template spawn L1 — **first sellable product** | compute+channels (done) |
| W5-8 | Penyerang + L2 library (Harness² Phases 2-3) + first 3 vertical templates | adoption plan |
| W9-12 | Launch: HN "Show HN: sovereign agent workstation that improves its own harness"; cross-harness eval demo; MCP tool-subset efficiency (Phase 4) | the story writes itself |

**Revenue model stays** (self-host free, managed ASEAN home + per-VPS license), but the wedge sharpens: sell *routines + templates* first (immediate SME value), the sovereignty stack as the reason to stay.

## Sequencing (single thread)

Phase 1 now → landing with real numbers → routines+templates (first revenue) → self-improvement (the moat) → launch.

Every item above is an independent commit; each shippable alone; all measured in the ledger when they run.
