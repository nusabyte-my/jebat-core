# Hang Tuah — Architecture Rehaul Proposal

**Date:** 2026-12-01 · **Status:** PROPOSAL (no code changed)
**Basis:** everything proven across sessions 13–15 (commits `b450040`→`273d421`),
plus the inventory below. Nothing here invents tooling — every referenced
component exists in this repo today.

---

## 1. What exists now (honest map)

```
Telegram / WhatsApp
  │  poll (TG thread in-daemon, offset in memory — lost on restart)
  ▼
Daemon webhook (/api/tg/webhook, /api/wa/webhook)
  │  gate (pairing, admin, caps, commands)
  ▼
_classify: ≤8 words + no directive verb → freeform | else structured
  ├── freeform → ONE LLM call (persona + capabilities + L1) → text/voice reply
  └── structured → mission pipeline (global single lock):
        Panglima → Pawang → Hulubalang → Hakim → Bendahara → Jurutulis → Mimpi
        verdict text reply (+ ledger rows, hash-only)
```

**Tooling on board today:** 20+ modules in `jebat/tools/` (agentix create/deploy,
harness ops, mend, memory, seo, marketing, image-gen, comfyui, design,
copywriting, clarify, fleet, todo, session-search, automimpi, advisor…),
11 skills (`skills/`), MCP bridge with tiered policy + confirmations,
routines scheduler, compute plane, bot-box sandbox, NVIDIA NIM primary +
Groq fallback, Whisper STT, NIM vision, edge-tts + opus voice replies.

**Debts with evidence (this session's scars):**

| # | Debt | Evidence |
|---|---|---|
| 1 | Fast path is **stateless** — every message is a stranger | `llm.chat(history=…)` exists but fast path passes none; no follow-ups, no corrections ("speak Malay") |
| 2 | **Global single-mission lock** — one run at a time for ALL chats | `RuntimeError("a run is already active")`; a voice note during a mission → error text |
| 3 | Pipeline **leaks its guts** in chat (role names, Evidence blocks) | Screenshot 06:29 — Jurutulis Report with [Pawang]/[Hulubalang] dumps |
| 4 | Vision is **describe-then-chat** (2 hops, lossy) | Description prose fed as user text; nuance dies between hops |
| 5 | Receiver **coupled to daemon**, offset in memory | Restart mid-batch loses updates; proven twice (silent /starts) |
| 6 | Pair codes **never expire**; ledger is **hash-only** (no ops forensics) | `PAIR_TIMEOUT_S` unused; diagnosis required transcript archaeology |
| 7 | Fast-path persona has **zero tools** — pure improv | Can't search, can't recall L2, can't dispatch skills, can't escalate |

## 2. Target architecture (the rehaul)

```
Channels (TG/WA)
  │  standalone poller service, offset persisted to disk
  ▼  normalized turn: {chat, kind, text, media_ref, caption}
Daemon turn router (PER-CHAT session in SQLite: history, voice, pending)
  │
  ├─ chat (default, incl. ALL voice) ──► persona + history + TOOLS-LITE
  │      (one LLM call, bounded ≤3 tool iterations:
  │       memory-recall, web search/extract, skill-dispatch,
  │       mission-escalation) ──► reply in origin modality
  │
  └─ task (explicit directive verbs, typed text only)
         ──► mission pipeline (per-chat lock, global cap N)
              verdict stays text (records are records)
```

**What changes, slice by slice:**

- **S1 — Sessions + history (biggest UX win).** `tg_sessions` table:
  `chat_id, history JSON (last 12 turns), voice_pref, created/updated`.
  Fast path sends history → the admiral remembers. Follow-ups, corrections,
  pronouns, and "speak Malay" start working. Statelessness was never a
  design choice — just the part nobody built.
- **S2 — Tool-enabled chat.** The persona's single call gains a small,
  audited toolset: `memory_recall` (L1/L2), `web_search`/`web_extract`
  (Pawang's existing tools, read-only), `skill_run` (dispatch to the 11
  skills by name), `escalate_to_mission` ("let me work on that properly" →
  structured run with receipt). Bounded loop (3), every call ledgered.
  This is what "all the jebat.online skill" actually means in practice —
  not a longer prompt, but hands.
- **S3 — Decouple + concurrency.** Poller becomes its own supervised unit
  with offset on disk; per-chat active-run map replaces the global lock
  (global cap stays as backpressure). Two users stop blocking each other;
  restarts stop eating messages.
- **S4 — Alam Melayu corpus (data, not weights).** A bundled, quotable
  canon under `personas/` (Hikayat excerpts, pantun, scholar quotes the
  keeper approves) retrievable by the chat tools — so quotes are citations,
  not improvisation. Needs the keeper's source approval; cendekiawan list
  still DEFAULT.
- **S5 — Ops visibility.** One structured row per turn
  (kind, route, tools used, latency, tokens, fallback cause) alongside the
  hash-chained evidence rows. Ends transcript-archaeology debugging.

**What does NOT change:** the 8-role engine, gates, ledger chaining,
pairing posture, bearer auth, NIM-primary/Groq-fallback order. Proven —
hands off.

## 3. Cost shape

S1 ≈ S2 < S3 < S5 < S4-in-effort terms of risk; S1+S2 transform daily feel
the most. Each slice ships independently behind the existing routes; no
flag day, no service rename, rollback = previous commit + restart.
